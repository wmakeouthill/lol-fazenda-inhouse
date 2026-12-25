"""
P26: três partidas ao mesmo tempo (E489, CA16). 30 clientes, servidor e banco de verdade.

`conferir` roda sobre tudo o que cada cliente recebeu: nada de outra partida, na ordem, sem
repetição. As etapas são seguras por portão (estado lido), com prazos de aceite e de jogada
longos só para nenhuma partida andar sozinha enquanto outra é conferida.
"""

from __future__ import annotations

import asyncio
import json
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from tests.integration.cliente_simulado import Cliente, esperar
from tests.integration.test_dez_clientes import (  # noqa: F401  # fixtures
    EVENTOS_DE_ESTADO,
    URL_DO_BANCO,
    Servidor,
    _nomes,
    aceitar_todos,
    acoes,
    banco,
    campeao_livre,
    conferir_versoes,
    consultar,
    entrar_na_fila,
    jogar,
    novos,
    partida_no_banco,
    postgres,
    tela,
)

import app.interfaces.grpc.server  # noqa: F401  # ajusta o sys.path dos pb2
from app.application.services.discord_link_service import save_link
from app.infrastructure.repositories import SQLAlchemyDiscordLolLinkRepository
from app.interfaces.grpc.generated.lol_fazenda.gateway.v1 import (
    draft_pb2,
    draft_pb2_grpc,
    match_pb2,
    match_pb2_grpc,
)

SEM_PARTIDA = {"connected", "queue_queue_update"}
FINS = ("match_cancelled", "draft_cancelled", "game_cancelled", "game_ended")
PRAZO_LONGO = "900"


@pytest.fixture
def ambiente() -> dict[str, str]:
    return {}


@pytest.fixture
async def servidor(banco: None, tmp_path: Path, ambiente: dict[str, str]):
    env = {"T_ACEITE": PRAZO_LONGO, "T_DRAFT": PRAZO_LONGO,
           "DRAFT_ACTION_TIMEOUT_SECONDS": PRAZO_LONGO,
           "DISCORD_GUILD_ID": "1", "DISCORD_FALSO": str(tmp_path / "discord.jsonl"), **ambiente}
    s = Servidor(tmp_path, **env)
    await s.iniciar()
    yield s
    s.parar()


# --- quem está em qual partida --------------------------------------------------------


class Sala:
    """Os clientes e o elenco de cada partida em que cada um esteve."""

    def __init__(self) -> None:
        self.elenco: dict[int, set[str]] = {}
        self.minhas: dict[str, set[int]] = defaultdict(set)
        self.universo: set[str] = set()

    def partida(self, match_id: int, grupo: list[Cliente]) -> None:
        self.elenco[match_id] = {c.nome for c in grupo}
        for c in grupo:
            self.minhas[c.nome].add(match_id)


def _pares(valor: Any):
    if isinstance(valor, dict):
        for chave, dentro in valor.items():
            yield chave, dentro
            yield from _pares(dentro)
    elif isinstance(valor, list):
        for dentro in valor:
            yield from _pares(dentro)


def _textos(valor: Any):
    if isinstance(valor, str):
        yield valor
    elif isinstance(valor, dict):
        for chave, dentro in valor.items():
            yield chave
            yield from _textos(dentro)
    elif isinstance(valor, list):
        for dentro in valor:
            yield from _textos(dentro)


def conferir_isolamento(cliente: Cliente, sala: Sala) -> None:
    """(a) Nenhum aviso com o id, ou com o nome, de gente de outra partida."""
    minhas = sala.minhas[cliente.nome]
    for tipo, corpo in cliente.eventos:
        ids = {int(v) for k, v in _pares(corpo) if k in ("matchId", "match_id") and v is not None}
        if tipo in SEM_PARTIDA:
            assert not ids, f"{cliente.nome}: {tipo} com partida {ids}"
            continue
        assert ids, f"{cliente.nome}: {tipo} sem id de partida: {str(corpo)[:200]}"
        assert ids <= minhas, (
            f"{cliente.nome}, das partidas {sorted(minhas)}, recebeu {tipo} da {sorted(ids - minhas)}"
        )
        elenco = set().union(*(sala.elenco[i] for i in ids))
        alheios = set(_textos(corpo)) & (sala.universo - elenco)
        assert not alheios, f"{cliente.nome}: {tipo} cita gente de outra partida: {sorted(alheios)}"


VOTOS = ("match_vote_update", "match_vote_progress")


def _de_relato(tipo: str, corpo: dict) -> bool:
    """Aviso de um relato do LoL (o do voto à mão não leva `status`)."""
    return tipo == "match_linked" or (tipo in VOTOS and corpo.get("status") == "voted")


def conferir_ordem(
    cliente: Cliente, match_id: int, elenco: set[str], *, sem_queda: bool = True, desde: int = 0
) -> None:
    """
    (b) Em ordem, sem buraco e sem repetição, do aceite ao fim da partida.

    `desde`: confere só o que chegou depois de uma reconexão, sem exigir o começo.
    """
    meus = [(t, p) for t, p in cliente.eventos[desde:] if p.get("matchId") == match_id]
    tipos = [t for t, _ in meus]
    quem = f"{cliente.nome}, partida {match_id}"
    inteiro_desde_o_comeco = sem_queda and not desde

    aceites = [p["acceptedCount"] for t, p in meus if t == "match_acceptance_progress"]
    assert aceites == sorted(aceites), f"{quem}: aceite andou para trás: {aceites}"
    if inteiro_desde_o_comeco and "draft_draft_started" in tipos:
        anunciados = {p.get("lastAccepted") for t, p in meus if t == "match_acceptance_progress"}
        assert elenco <= anunciados, f"{quem}: faltou o aviso do aceite de {sorted(elenco - anunciados)}"

    conferir_versoes(cliente, match_id)
    acao = -1
    for tipo, p in meus:
        if tipo in EVENTOS_DE_ESTADO:
            assert p["actionIndex"] >= acao, f"{quem}: {tipo} voltou da ação {acao} para {p['actionIndex']}"
            acao = p["actionIndex"]
        elif tipo == "draft_timer":
            assert p["actionIndex"] >= acao, f"{quem}: relógio da ação {p['actionIndex']} depois da {acao}"
    fim_do_draft = tipos.index("draft_draft_completed") if "draft_draft_completed" in tipos else None
    passos = [p["actionIndex"] for t, p in meus[:fim_do_draft] if t == "draft_draft_action"]
    if sem_queda and passos:
        primeiro = 1 if not desde else passos[0]  # o primeiro aviso de jogada leva a ação 1
        assert passos == list(range(primeiro, primeiro + len(passos))), f"{quem}: buraco: {passos}"
        if fim_do_draft is not None and not desde:
            assert len(passos) == 19, f"{quem}: {len(passos)} avisos de jogada"

    revisoes = [p["decisionVotes"]["revision"] for t, p in meus
                if t == "match_vote_progress" and not _de_relato(t, p)]
    assert revisoes == sorted(set(revisoes)), f"{quem}: placar fora de ordem ou repetido: {revisoes}"
    if sem_queda and revisoes:
        primeiro = 1 if not desde else revisoes[0]
        inteiro = list(range(primeiro, revisoes[-1] + 1))
        assert revisoes == inteiro, f"{quem}: buraco no placar: {revisoes}"

    relatos = [p["votedCount"] for t, p in meus if t in VOTOS and _de_relato(t, p)]
    assert relatos == sorted(relatos), f"{quem}: contagem de relatos voltou atrás: {relatos}"

    if sem_queda:
        for unico in ("match_found", "draft_draft_started", "draft_draft_completed", "game_started"):
            assert tipos.count(unico) <= 1, f"{quem}: {unico} {tipos.count(unico)} vezes"
    marcos = [t for t in ("match_found", "draft_draft_started", "draft_draft_completed",
                          "game_started") if t in tipos]
    posicoes = [tipos.index(t) for t in marcos]
    assert posicoes == sorted(posicoes), f"{quem}: etapas fora de ordem: {marcos} em {posicoes}"

    fins = [i for i, t in enumerate(tipos) if t in FINS]
    assert len(fins) <= 1, f"{quem}: {len(fins)} avisos de fim"
    if fins:
        # quando um relato fecha a partida, os avisos dele saem depois do fim (já era assim)
        depois = {t for t, p in meus[fins[0] + 1:] if t != "game_lp_update" and not _de_relato(t, p)}
        assert not depois, f"{quem}: depois do fim chegou {depois}"


def conferir(
    clientes: list[Cliente], sala: Sala, *, sem_queda: bool = True,
    desde: dict[str, int] | None = None,
) -> None:
    for c in clientes:
        conferir_isolamento(c, sala)
        for match_id in sala.minhas[c.nome]:
            conferir_ordem(c, match_id, sala.elenco[match_id], sem_queda=sem_queda,
                           desde=(desde or {}).get(c.nome, 0))


# --- passos ---------------------------------------------------------------------------


async def partidas_formadas(grupo: list[Cliente], sala: Sala, depois_de: int = 0) -> list[int]:
    """Espera o aviso em cada um do grupo e devolve os ids, separando por partida."""
    def nova(c: Cliente) -> int:
        return next((p["matchId"] for p in reversed(c.recebidos("match_found"))
                     if p["matchId"] > depois_de), 0)

    assert await esperar(lambda: all(nova(c) for c in grupo), 90), (
        f"match_found chegou a {sum(bool(nova(c)) for c in grupo)} de {len(grupo)}"
    )
    partidas: dict[int, list[Cliente]] = defaultdict(list)
    for c in grupo:
        partidas[nova(c)].append(c)
    assert [len(g) for g in partidas.values()] == [10] * (len(grupo) // 10)
    for match_id, dez in partidas.items():
        sala.partida(match_id, dez)
    return sorted(partidas)


async def _por_partida(clientes: list[Cliente]) -> dict[int, list[Cliente]]:
    partidas: dict[int, list[Cliente]] = defaultdict(list)
    for c in clientes:
        partidas[c.recebidos("match_found")[-1]["matchId"]].append(c)
    assert sorted(len(g) for g in partidas.values()) == [10] * (len(clientes) // 10)
    return partidas


def da_partida(clientes: list[Cliente], sala: Sala, match_id: int) -> list[Cliente]:
    return [c for c in clientes if c.nome in sala.elenco[match_id]]


async def draft(
    grupo: list[Cliente], match_id: int, inicio: int = 0, fim: int = 20, **como: bool
) -> None:
    assert await esperar(
        lambda: all(c.recebidos("draft_draft_started", match_id) for c in grupo), 30
    ), f"draft {match_id} não começou nos 10"
    await jogar(grupo, match_id, inicio=inicio, fim=fim, **como)


async def confirmar(grupo: list[Cliente], match_id: int) -> None:
    respostas = await asyncio.gather(*[c.confirmar(match_id) for c in grupo])
    assert [r.status_code for r in respostas] == [200] * 10, [r.text[:150] for r in respostas]
    assert await esperar(lambda: all(c.recebidos("game_started", match_id) for c in grupo), 30)
    assert (await partida_no_banco(match_id))[0] == "in_progress"


async def mesmo_draft_nos_10(grupo: list[Cliente], match_id: int) -> None:
    """(c) Os 10 terminam com picks e bans iguais entre si e iguais ao banco."""
    _, dados = await partida_no_banco(match_id)
    no_banco = acoes(dados)
    assert await esperar(
        lambda: all(c.recebidos("draft_draft_completed", match_id) and
                    acoes(tela(c, match_id)) == no_banco for c in grupo), 20
    ), f"partida {match_id}: a tela de alguém diverge do banco"


async def conferir_vagas(clientes: list[Cliente], sala: Sala, vivas: dict[int, str]) -> None:
    """(d) Cada um em uma partida viva só, na etapa esperada."""
    linhas = await consultar(
        "select id, status, team1_players_json, team2_players_json from custom_matches "
        "where status not in ('completed', 'cancelled')"
    )
    assert {linha["id"]: linha["status"] for linha in linhas} == vivas
    onde: dict[str, list[int]] = defaultdict(list)
    for linha in linhas:
        for nome in sala.universo:
            if nome in _textos([json.loads(linha["team1_players_json"]), json.loads(linha["team2_players_json"])]):
                onde[nome].append(linha["id"])
    esperado = {nome: [i] for i in vivas for nome in sala.elenco[i]}
    assert dict(onde) == esperado


async def retrato_do_banco() -> list[list[tuple]]:
    consultas = (
        "select id, status, pick_ban_data::text, actual_winner, lp_changes::text "
        "from custom_matches order by id",
        "select match_id, player_id, choice, choice_changes, lcu_game_id from match_votes "
        "order by match_id, player_id",
        "select summoner_name, custom_wins, custom_losses, custom_lp from players order by 1",
        "select summoner_name, is_active from queue_players order by 1",
    )
    return [[tuple(linha) for linha in await consultar(c)] for c in consultas]


def avisos_de_partida(clientes: list[Cliente]) -> list[tuple[str, str, str]]:
    ignorados = {"draft_timer", "match_acceptance_timer", "queue_queue_update"}
    return [(c.nome, t, json.dumps(p, sort_keys=True))
            for c in clientes for t, p in c.eventos if t not in ignorados]


RECUSAS: Counter = Counter()  # (etapa do alvo, pedido, código) -> vezes


async def _rpc(cliente: Cliente, stub: Any, metodo: str, pedido: Any) -> str:
    """'recusado' se o servidor disse não; senão, o que ele respondeu."""
    import grpc

    try:
        resposta = await getattr(stub(cliente._canal), metodo)(
            pedido, metadata=cliente._metadados, timeout=30
        )
    except grpc.aio.AioRpcError as erro:
        return "recusado" if erro.code() != grpc.StatusCode.INTERNAL else f"ERRO {erro.details()}"
    return "recusado" if not resposta.success else "ACEITOU"


async def intromissoes(intruso: Cliente, alvo: int, vitima: str) -> dict[str, str]:
    """
    (e) Tudo o que um cliente pode pedir numa partida, com o id da partida dos outros:
    com o próprio nome e com o nome de quem é de lá. Devolve o que não foi recusado.
    """
    nao_recusou: dict[str, str] = {}
    etapa = (await partida_no_banco(alvo))[0]

    async def rest(rotulo: str, pedido) -> None:
        r = await pedido
        RECUSAS[(etapa, rotulo, r.status_code)] += 1
        # 405 e 422 seriam pedido mal montado, não recusa: não provam nada
        if not 400 <= r.status_code < 500 or r.status_code in (405, 422):
            nao_recusou[rotulo] = f"{r.status_code} {r.text[:120]}"

    async def rpc(rotulo: str, *partes) -> None:
        if (achado := await _rpc(intruso, *partes)) != "recusado":
            nao_recusou[rotulo] = achado

    for nome in (intruso.nome, vitima):
        de = "o próprio nome" if nome == intruso.nome else "o nome de quem é de lá"
        aceite = {"matchId": alvo, "summonerName": nome}
        await rest(f"aceitar, {de}", intruso.post("match/accept", aceite))
        await rest(f"recusar, {de}", intruso.post("match/decline", aceite))
        for tipo in ("ban", "pick"):
            _, dados = await partida_no_banco(alvo)
            indice = dados.get("currentIndex", 0)
            campeao = campeao_livre(dados, 150) if dados.get("actions") else 150
            await rest(f"draft-action {tipo}, {de}", intruso.post("match/draft-action", {
                "matchId": alvo, "playerId": nome, "championId": campeao,
                "action": tipo, "actionIndex": indice}))
            await rest(f"draft/{tipo}, {de}", intruso.post(f"draft/{alvo}/{tipo}", {
                "match_id": alvo, "summoner_name": nome, "action_type": tipo,
                "champion_id": campeao}))
        await rest(f"sortear, {de}",
                   intruso.post(f"draft/{alvo}/randomize?summoner_name={nome.replace('#', '%23')}", {}))
        await rest(f"editar pick, {de}",
                   intruso.post(f"draft/{alvo}/changePick", {"playerId": nome, "championId": 160}))
        await rest(f"confirmar, {de}",
                   intruso.post(f"match/{alvo}/confirm-final-draft", {"playerId": nome}))
        for escolha in ("blue", "cancel", None):
            await rest(f"votar {escolha}, {de}",
                       intruso.post(f"match/{alvo}/vote", {"summonerName": nome, "choice": escolha}))
        for rota in ("vote", "vote-legacy"):
            await rest(f"{rota} do LoL, {de}", intruso.post(
                f"match/{alvo}/{rota}", {"summonerName": nome, "lcuGameId": 123456}))
        await rest(f"cancelar, {de}", intruso.post(f"match/{alvo}/cancel", {}) if nome == intruso.nome
                   else _cancelar_como(intruso, alvo, nome))
        base = {"summoner_name": nome, "match_id": alvo}
        await rpc(f"gRPC aceitar, {de}", match_pb2_grpc.MatchServiceStub, "AcceptMatch",
                  match_pb2.AcceptMatchRequest(**base))
        await rpc(f"gRPC recusar, {de}", match_pb2_grpc.MatchServiceStub, "DeclineMatch",
                  match_pb2.DeclineMatchRequest(**base))
        await rpc(f"gRPC cancelar, {de}", match_pb2_grpc.MatchServiceStub, "CancelMatch",
                  match_pb2.CancelMatchRequest(**base))
        await rpc(f"gRPC pick, {de}", draft_pb2_grpc.DraftServiceStub, "PickChampion",
                  draft_pb2.PickChampionRequest(**base, champion_id=150))
        await rpc(f"gRPC ban, {de}", draft_pb2_grpc.DraftServiceStub, "BanChampion",
                  draft_pb2.BanChampionRequest(**base, champion_id=150))
        await rpc(f"gRPC confirmar, {de}", draft_pb2_grpc.DraftServiceStub, "ConfirmDraft",
                  draft_pb2.ConfirmDraftRequest(**base))
    return nao_recusou


async def _cancelar_como(intruso: Cliente, alvo: int, nome: str):
    """DELETE com o nome de outro e a sessão do intruso."""
    import httpx
    from tests.integration.conftest import nome_no_cabecalho

    cabecalhos = {**intruso._cabecalhos(), "X-Summoner-Name": nome_no_cabecalho(nome)}
    async with httpx.AsyncClient(timeout=45) as http:
        return await http.delete(f"{intruso.base}/match/{alvo}/cancel", headers=cabecalhos)


async def intromissoes_sem_efeito(
    intrusos: list[tuple[Cliente, int, str]], clientes: list[Cliente]
) -> None:
    await asyncio.sleep(1)  # o que estava a caminho chega antes do retrato
    banco_antes, avisos_antes = await retrato_do_banco(), avisos_de_partida(clientes)
    for intruso, alvo, vitima in intrusos:
        assert await intromissoes(intruso, alvo, vitima) == {}, f"partida {alvo}"
    await asyncio.sleep(2)
    assert await retrato_do_banco() == banco_antes, "a intromissão mudou o banco"
    novos_avisos = [a[:2] for a in avisos_de_partida(clientes) if a not in avisos_antes]
    assert not novos_avisos, f"a intromissão gerou avisos: {novos_avisos[:10]}"


async def vai_e_volta(grupo: list[Cliente], match_id: int, vezes: int = 4) -> None:
    """Cinco votam e retiram, todos no mesmo instante, sem nunca fechar (6 fecham)."""
    for _ in range(vezes):
        for escolha in ("cancel", None):
            respostas = await asyncio.gather(*[c.escolher(match_id, escolha) for c in grupo[:5]])
            assert [r.status_code for r in respostas] == [200] * 5, [r.text[:150] for r in respostas]


async def votar_juntos(grupo: list[Cliente], match_id: int, escolha: str) -> list[int]:
    respostas = await asyncio.gather(*[c.escolher(match_id, escolha) for c in grupo])
    codigos = [r.status_code for r in respostas]
    assert set(codigos) <= {200, 409}, [r.text[:150] for r in respostas]
    assert sum(r.status_code == 200 and r.json()["closed"] for r in respostas) == 1, codigos
    return codigos


async def relatar_juntos(grupo: list[Cliente], match_id: int, numero: int) -> None:
    """Os dez apps mandam o jogo do histórico do LoL quase juntos: azul venceu."""
    linha = (await consultar(
        "select team1_players_json, team2_players_json from custom_matches where id = $1", match_id
    ))[0]
    lados = (json.loads(linha["team1_players_json"]), json.loads(linha["team2_players_json"]))
    _, dados = await partida_no_banco(match_id)
    campeoes = {j["summonerName"]: int(j["championId"]) for lado in dados["teams"].values()
                if isinstance(lado, dict) for j in lado.get("players", [])}
    todos = [(nome, lado) for lado, time_ in zip((100, 200), lados, strict=True) for nome in time_]
    jogo = {
        "gameId": numero, "gameCreation": int(time.time() * 1000) + 60_000,
        "gameDuration": 1800, "gameType": "CUSTOM_GAME",
        "teams": [{"teamId": 100, "win": "Win"}, {"teamId": 200, "win": "Fail"}],
        "participants": [
            {"participantId": i, "teamId": lado, "championId": campeoes[nome],
             "stats": {"kills": 3, "deaths": 1, "assists": 2}}
            for i, (nome, lado) in enumerate(todos, 1)],
        "participantIdentities": [
            {"participantId": i,
             "player": {"gameName": nome.split("#")[0], "tagLine": nome.split("#")[1]}}
            for i, (nome, _) in enumerate(todos, 1)],
    }
    respostas = await asyncio.gather(*[
        c.post(f"match/{match_id}/vote", {
            "summonerName": c.nome, "lcuGameId": numero, "result": jogo, "automatic": True})
        for c in grupo
    ])
    assert [r.status_code for r in respostas] == [200] * 10, [r.text[:150] for r in respostas]


async def espectador(grupo: list[Cliente], outros: list[Cliente], match_id: int) -> None:
    """(nit 4) Calar e liberar quem assiste: só os dez da partida são avisados."""
    for acao, aviso in (("mute", "discord_spectator_muted"), ("unmute", "discord_spectator_unmuted")):
        r = await grupo[0].post(f"discord/match/{match_id}/spectator/{900000000000000000 + match_id}/{acao}", {})
        assert r.status_code == 200, r.text[:200]
        await terminou(grupo, match_id, aviso)
        assert not any(c.recebidos(aviso, match_id) for c in outros)


async def terminou(grupo: list[Cliente], match_id: int, aviso: str = "game_ended") -> None:
    assert await esperar(lambda: all(c.recebidos(aviso, match_id) for c in grupo), 30), (
        f"{aviso} da {match_id} chegou a {sum(bool(c.recebidos(aviso, match_id)) for c in grupo)}"
    )


async def vincular_discord(clientes: list[Cliente]) -> dict[str, str]:
    """id do Discord -> jogador."""
    motor = create_async_engine(URL_DO_BANCO)
    ids = {str(100000000000000000 + i): c.nome for i, c in enumerate(clientes)}
    async with async_sessionmaker(motor)() as sessao:
        repo = SQLAlchemyDiscordLolLinkRepository(sessao)
        for discord_id, nome in ids.items():
            await save_link(repo, discord_id, "usuario", nome, confirmed=True)
        await sessao.commit()
    await motor.dispose()
    return ids


def movimentos(servidor: Servidor) -> list[tuple[str, str | None]]:
    registro = servidor.pasta / "discord.jsonl"
    if not registro.exists():
        return []
    return [tuple(json.loads(linha)) for linha in registro.read_text("utf-8").splitlines()]


async def conferir_discord(servidor: Servidor, sala: Sala, donos: dict[str, str]) -> None:
    """Cada um só é levado a canal da própria partida, e todos voltam para o lobby."""
    def dos_jogadores() -> list[tuple[str, str | None]]:
        return [(i, canal) for i, canal in movimentos(servidor) if i in donos]  # sem espectador

    def voltaram() -> bool:
        ultimo = dict(dos_jogadores())
        return len(ultimo) == len(donos) and set(ultimo.values()) == {"Lobby"}

    assert await esperar(voltaram, 30), f"Discord: {sorted(set(dict(dos_jogadores()).values()))}"
    levados = set()
    for discord_id, canal in dos_jogadores():
        if canal != "Lobby":
            match_id = int(canal.rsplit("#", 1)[1])
            assert donos[discord_id] in sala.elenco[match_id], (discord_id, canal)
            levados.add((donos[discord_id], match_id))
    assert levados == {(n, i) for i, elenco in sala.elenco.items() for n in elenco}


async def trinta(novos) -> tuple[list[Cliente], Sala]:
    clientes = await novos(*[n for _ in range(3) for n in _nomes()])
    sala = Sala()
    sala.universo = {c.nome for c in clientes}
    return clientes, sala


# --- cenários -------------------------------------------------------------------------


async def test_tres_partidas_juntas(servidor: Servidor, novos) -> None:
    """a-e e as cruzadas 1 (cliques juntos), 7 (volta à fila) e 8 (terminam juntas)."""
    clientes, sala = await trinta(novos)
    donos = await vincular_discord(clientes)
    await entrar_na_fila(clientes)  # os 30 de uma vez
    a, b, c = await partidas_formadas(clientes, sala)
    A, B, C = (da_partida(clientes, sala, i) for i in (a, b, c))

    # A até o jogo, B no meio do draft, C parada no aceite
    await asyncio.gather(aceitar_todos(A, a), aceitar_todos(B, b), aceitar_todos(C[:4], c))
    await asyncio.gather(draft(A, a), draft(B, b, fim=10, todos_clicam=True))
    await confirmar(A, a)
    await conferir_vagas(clientes, sala, {a: "in_progress", b: "draft", c: "accepting"})
    await espectador(A, [*B, *C], a)
    conferir(clientes, sala)

    vez_em_b = (await partida_no_banco(b))[1]["currentPlayer"]
    await intromissoes_sem_efeito(
        [(A[0], b, vez_em_b), (C[9], b, vez_em_b), (A[1], c, C[5].nome), (B[0], c, C[6].nome),
         (B[1], a, A[2].nome), (C[8], a, A[3].nome)],
        clientes,
    )

    # B termina o draft e espera na confirmação; C entra no draft ao mesmo tempo
    await asyncio.gather(draft(B, b, inicio=10), aceitar_todos(C[4:], c))
    await intromissoes_sem_efeito([(A[0], b, B[0].nome)], clientes)
    await asyncio.gather(confirmar(B, b), draft(C, c))
    await confirmar(C, c)
    await conferir_vagas(clientes, sala, {a: "in_progress", b: "in_progress", c: "in_progress"})
    for grupo, i in ((A, a), (B, b), (C, c)):
        await mesmo_draft_nos_10(grupo, i)

    # os três placares mexendo ao mesmo tempo, com cliques juntos dentro de cada um
    await asyncio.gather(vai_e_volta(A, a), vai_e_volta(B, b), vai_e_volta(C, c))
    await asyncio.sleep(2)
    conferir(clientes, sala)

    # A termina com as outras em jogo e volta para a fila
    await votar_juntos(A, a, "blue")
    await terminou(A, a)
    marca = {p.nome: len(p.eventos) for p in A}
    await entrar_na_fila(A)
    (d,) = await partidas_formadas(A, sala, depois_de=c)
    for p in A:
        resto = [(t, corpo) for t, corpo in p.eventos[marca[p.nome]:] if corpo.get("matchId") == a
                 and t != "game_lp_update"]
        assert not resto, f"{p.nome} recebeu resto da partida antiga: {[t for t, _ in resto]}"
    await aceitar_todos(A, d)
    await draft(A, d)
    await confirmar(A, d)
    await conferir_vagas(clientes, sala, {b: "in_progress", c: "in_progress", d: "in_progress"})

    # as três quase juntas, os 30 cliques de uma vez
    await asyncio.gather(relatar_juntos(B, b, 2583404284), votar_juntos(C, c, "red"),
                         votar_juntos(A, d, "red"))
    await asyncio.gather(terminou(B, b), terminou(C, c), terminou(A, d))
    await asyncio.sleep(3)  # um aviso repetido teria chegado

    vencedores = {linha["id"]: (linha["status"], linha["actual_winner"]) for linha in await consultar(
        "select id, status, actual_winner from custom_matches")}
    assert vencedores == {a: ("completed", 1), b: ("completed", 1),
                          c: ("completed", 2), d: ("completed", 2)}
    jogos = {linha["summoner_name"]: linha["custom_wins"] + linha["custom_losses"]
             for linha in await consultar("select summoner_name, custom_wins, custom_losses from players")}
    assert jogos == {p.nome: 2 if p in A else 1 for p in clientes}, "resultado contado mais de uma vez"
    lp = {linha["summoner_name"]: linha["custom_lp"]
          for linha in await consultar("select summoner_name, custom_lp from players")}
    soma: dict[str, int] = defaultdict(int)
    for linha in await consultar("select lp_changes from custom_matches"):
        for nome, delta in json.loads(linha["lp_changes"]).items():
            soma[nome] += delta
    assert lp == dict(soma), "LP somado mais de uma vez"
    for p in B:  # o relato chegou de fato à tela, e a contagem passou dos seis que fecham
        assert max(x["votedCount"] for x in p.recebidos("match_vote_progress", b)) >= 6, p.nome
    conferir(clientes, sala)
    await conferir_discord(servidor, sala, donos)
    print("\nRECUSAS", dict(sorted(Counter((e, c) for (e, _, c), n in RECUSAS.items() for _ in range(n)).items())))
    for (etapa, rotulo, codigo), _ in sorted(RECUSAS.items()):
        if codigo != 403:
            print(f"RECUSA-OUTRA {etapa} | {rotulo} | {codigo}")


@pytest.mark.parametrize("ambiente", [{"T_DRAFT": "25", "DRAFT_ACTION_TIMEOUT_SECONDS": "25"}])
async def test_tempo_vence_numa_e_um_recusa_noutra(novos) -> None:
    """Cruzadas 2 (tempo esgotado em uma) e 4 (um não aceita: nove voltam)."""
    clientes, sala = await trinta(novos)
    await entrar_na_fila(clientes)
    a, b, c = await partidas_formadas(clientes, sala)
    A, B, C = (da_partida(clientes, sala, i) for i in (a, b, c))

    await asyncio.gather(aceitar_todos(A, a), aceitar_todos(B, b), aceitar_todos(C[:9], c))
    assert (await C[9].recusar(c)).status_code == 200
    assert await esperar(lambda: all(p.recebidos("match_cancelled", c) for p in C), 20)
    fila = {linha["summoner_name"] for linha in await consultar(
        "select summoner_name from queue_players where is_active")}
    assert fila == {p.nome for p in C[:9]}

    # B ninguém clica: a primeira jogada vence sozinha enquanto A joga até o fim
    await draft(A, a)
    assert await esperar(
        lambda: all(p.recebidos("draft_draft_action", b) for p in B), 40
    ), "o tempo de B não venceu"
    _, dados = await partida_no_banco(b)
    assert dados["actions"][0].get("automatic") is True
    _, de_a = await partida_no_banco(a)
    assert not any(x.get("automatic") for x in de_a["actions"]), "A levou escolha automática"
    await confirmar(A, a)

    # a fila se refaz: um novo completa os nove
    (novato,) = await novos(*_nomes(1))
    sala.universo.add(novato.nome)
    clientes.append(novato)
    segunda = [*C[:9], novato]
    await novato.entrar_na_fila()
    (d,) = await partidas_formadas(segunda, sala, depois_de=c)
    await aceitar_todos(segunda, d)
    await draft(segunda, d, fim=1)
    for p in C[:9]:
        # depois do cancelamento, da partida antiga não chega mais nada
        tipos = [t for t, corpo in p.eventos if corpo.get("matchId") == c]
        assert tipos[-1] == "match_cancelled", f"{p.nome}: depois de cancelada chegou {tipos[-1]}"
    conferir(clientes, sala)


async def test_voto_cancela_uma_e_queda_e_reinicio_nas_tres(servidor: Servidor, novos) -> None:
    """Cruzadas 3 (uma cancelada por voto), 5 (queda e volta) e 6 (reinício com três vivas)."""
    clientes, sala = await trinta(novos)
    donos = await vincular_discord(clientes)
    await entrar_na_fila(clientes)
    a, b, c = await partidas_formadas(clientes, sala)
    A, B, C = (da_partida(clientes, sala, i) for i in (a, b, c))
    await asyncio.gather(aceitar_todos(A, a), aceitar_todos(B, b), aceitar_todos(C[:5], c))
    await asyncio.gather(draft(A, a), draft(B, b, fim=7))
    await confirmar(A, a)

    # queda e volta, ao mesmo tempo, de gente das três
    caidos = [*A[:3], *B[:3], *C[:3]]
    await asyncio.gather(*[p.fechar() for p in caidos])
    await asyncio.gather(*[p.reabrir() for p in caidos])
    retratos = await asyncio.gather(*[p.partida_ativa() for p in caidos])
    assert [r["matchId"] for r in retratos] == [a] * 3 + [b] * 3 + [c] * 3

    # reinício do servidor com as três vivas
    servidor.parar()
    await servidor.iniciar()
    await asyncio.gather(*[p.conectar() for p in clientes])
    await conferir_vagas(clientes, sala, {a: "in_progress", b: "draft", c: "accepting"})
    retratos = await asyncio.gather(*[p.partida_ativa() for p in clientes if p not in C])
    assert [r["matchId"] for r in retratos] == [a if p in A else b for p in clientes if p not in C]
    await asyncio.sleep(2)  # o que é reposto na reconexão chega antes da marca
    marca = {p.nome: len(p.eventos) for p in clientes}
    await asyncio.gather(aceitar_todos(C[5:], c), draft(B, b, inicio=7))
    await asyncio.gather(confirmar(B, b), draft(C, c))
    await confirmar(C, c)

    # B é cancelada por voto; A e C seguem
    antes = {i: (await partida_no_banco(i)) for i in (a, c)}
    respostas = await asyncio.gather(*[p.escolher(b, "cancel") for p in B])
    assert {r.status_code for r in respostas} <= {200, 409}
    await terminou(B, b, "game_cancelled")
    assert (await partida_no_banco(b))[0] == "cancelled"
    assert {i: (await partida_no_banco(i)) for i in (a, c)} == antes
    await conferir_vagas(clientes, sala, {a: "in_progress", c: "in_progress"})

    await asyncio.gather(votar_juntos(A, a, "red"), votar_juntos(C, c, "blue"))
    await asyncio.gather(terminou(A, a), terminou(C, c))
    await asyncio.sleep(3)
    jogos = {linha["summoner_name"]: linha["custom_wins"] + linha["custom_losses"]
             for linha in await consultar("select summoner_name, custom_wins, custom_losses from players")}
    assert jogos == {p.nome: 0 if p in B else 1 for p in clientes}
    conferir(clientes, sala, sem_queda=False)  # tudo: sem intruso e nada anda para trás
    conferir(clientes, sala, desde=marca)  # da reconexão em diante: sem buraco nem repetição
    await conferir_discord(servidor, sala, donos)


async def test_fila_com_35_cliques_juntos_mostra_o_estado_certo(novos) -> None:
    """Cruzada 1 na fila: quem ficou de fora vê a fila como ela está, não um aviso atrasado."""
    clientes = await novos(*_nomes(35))
    sala = Sala()
    sala.universo = {c.nome for c in clientes}
    await entrar_na_fila(clientes)

    def em_partida() -> list[Cliente]:
        return [c for c in clientes if c.recebidos("match_found")]

    assert await esperar(lambda: len(em_partida()) == 30, 90), f"{len(em_partida())} em partida"
    await asyncio.sleep(3)
    sobra = [c for c in clientes if not c.recebidos("match_found")]
    for match_id, dez in (await _por_partida(em_partida())).items():
        sala.partida(match_id, dez)

    na_fila = {linha["summoner_name"] for linha in await consultar(
        "select summoner_name from queue_players where is_active")}
    assert na_fila == {c.nome for c in sobra} and len(sobra) == 5
    for c in sobra:
        ultimo = c.recebidos("queue_queue_update")[-1]
        visto = {j["summonerName"] for j in ultimo["playersList"]}
        assert (ultimo["playersInQueue"], visto) == (5, na_fila), f"{c.nome} vê a fila velha"
    # quem foi para a partida não recebe mais a fila (a tela relê ao voltar), e nunca uma atrasada
    for c in em_partida():
        depois = c.eventos[[tipo for tipo, _ in c.eventos].index("match_found") + 1 :]
        for tipo, dados in depois:
            visto = {j["summonerName"] for j in dados.get("playersList", [])}
            assert tipo != "queue_queue_update" or c.nome not in visto, (
                f"{c.nome} já está em partida e recebeu uma fila em que ainda aparece"
            )
    conferir(clientes, sala)


@pytest.mark.parametrize("ambiente", [{"VAZAR_AVISO": "draft.draft_action"}])
async def test_o_verificador_acusa_aviso_de_outra_partida(novos) -> None:
    """Prova de que `conferir` sabe falhar: o servidor de teste vaza um aviso de propósito."""
    clientes = await novos(*_nomes(), *_nomes())  # só quem está em partida: o intruso é da outra
    sala = Sala()
    sala.universo = {c.nome for c in clientes}
    await entrar_na_fila(clientes)
    a, b = await partidas_formadas(clientes, sala)
    A, B = (da_partida(clientes, sala, i) for i in (a, b))
    await asyncio.gather(aceitar_todos(A, a), aceitar_todos(B, b))
    await draft(A, a, fim=1)
    assert await esperar(lambda: all(p.recebidos("draft_draft_action", a) for p in A), 20)
    await asyncio.sleep(1)

    with pytest.raises(AssertionError, match="recebeu draft_draft_action da") as vermelho:
        conferir(clientes, sala)
    print(f"\nVERIFICADOR ACUSOU: {vermelho.value}".split("\n\n")[0][:400])
