"""Elo parado: E212 e E229 a E233 (lado do servidor)."""
import asyncio
import json
import unicodedata

import pytest

from tests.integration.conftest import Api, consultar, nomes, sessao_de

CHEFE = "Chefe#BR1"
OURO = {"tier": "GOLD", "division": "IV", "lp": 0}  # 1400


async def _login(api: Api, nome: str, **elo) -> int:
    from app.interfaces.grpc.event_emitter import grpc_event_emitter

    # o cadastro por HTTP só vale com o canal do app aberto (E313)
    await grpc_event_emitter.register_listener(nome, asyncio.Queue(), sessao_de(nome))
    resposta = await api.pedir(
        "/player/save-on-login", {"summoner_name": nome, "puuid": "p" * 78, **elo}, nome
    )
    assert resposta.json()["success"], resposta.text
    return resposta.json()["player"]["current_mmr"]


async def _cadastro(nome: str) -> tuple[int, int, int]:
    linha = (await consultar(
        "select current_mmr, custom_mmr, custom_peak_mmr from players where summoner_name = $1", nome
    ))[0]
    return linha["current_mmr"], linha["custom_mmr"], linha["custom_peak_mmr"]


async def _virar_admin(nome: str) -> None:
    from app.interfaces.grpc.event_emitter import grpc_event_emitter

    await consultar(
        "insert into settings (settings_key, value) values ('special_users', $1) "
        "on conflict (settings_key) do update set value = excluded.value",
        json.dumps([nome]),
    )
    await grpc_event_emitter.register_listener(nome, asyncio.Queue(), sessao_de(nome))


async def test_e212_sem_elo_o_salvo_fica(api: Api) -> None:
    assert await _login(api, "Ouro#BR1", **OURO) == 1400

    # app antigo com o elo sem resposta, jogador sem elo e formatos vazios do LoL
    for sem_elo in ({}, {"tier": ""}, {"tier": "NONE", "division": "NA"}, {"tier": "UNRANKED"}):
        assert await _login(api, "Ouro#BR1", **sem_elo) == 1400, sem_elo

    assert (await _cadastro("Ouro#BR1"))[:2] == (1400, 1400)


async def test_e212_e230_novo_comeca_em_1200_e_o_elo_lido_vale_na_fila(api: Api) -> None:
    dez = nomes()
    assert await _login(api, dez[0]) == 1200  # ainda sem elo: provisório
    await api.enfileirar(dez)

    assert await _login(api, dez[0], **OURO) == 1400  # leu depois, já na fila

    fila = (await api.pedir("/queue/status", nome=dez[0], metodo="GET")).json()
    na_tela = {p["summonerName"]: p["customMmr"] for p in fila["playersInQueueList"]}
    assert na_tela[dez[0]] == 1400

    partida = await api.formar()
    linha = await consultar("select participants_data from custom_matches where id = $1", partida)
    participantes = json.loads(linha[0]["participants_data"])
    mmr = {p["summonerName"]: p["mmr"] for p in participantes}
    assert mmr[dez[0]] == 1400, mmr


async def test_e212_quem_a_fila_cadastra_tambem_comeca_em_1200(api: Api) -> None:
    await api.enfileirar(["Novato#BR1"])  # sem save-on-login antes

    assert await _cadastro("Novato#BR1") == (1200, 1200, 1200)


async def test_e232_zerar_estatisticas_volta_ao_elo_salvo(api: Api) -> None:
    for nome in (CHEFE, "Ouro#BR1"):
        await _login(api, nome, **OURO)
    await _virar_admin(CHEFE)
    await consultar("update players set custom_lp = 300, custom_mmr = 1700, custom_peak_mmr = 1900")

    um = await api.pedir("/Ouro%23BR1/reset-stats", nome=CHEFE)
    assert um.status_code == 200, um.text
    assert await _cadastro("Ouro#BR1") == (1400, 1400, 1400)

    todos = await api.pedir("/admin/players/reset-all-stats?confirm=true", nome=CHEFE)
    assert todos.status_code == 200, todos.text
    assert await _cadastro(CHEFE) == (1400, 1400, 1400)


async def test_e295_corrigir_o_elo_refaz_o_mmr(api: Api) -> None:
    for nome in (CHEFE, "Ouro#BR1"):
        await _login(api, nome, **OURO)
    await _virar_admin(CHEFE)
    await consultar("update players set custom_lp = 100 where summoner_name = 'Ouro#BR1'")

    resposta = await api.pedir("/Ouro%23BR1", {"current_mmr": 2000}, nome=CHEFE, metodo="PUT")

    assert resposta.status_code == 200, resposta.text
    assert await _cadastro("Ouro#BR1") == (2000, 2100, 2100)


async def test_e295_a_planilha_usa_a_mesma_conta(api: Api, tmp_path) -> None:
    for nome in (CHEFE, "Ouro#BR1", "Prata#BR1"):
        await _login(api, nome, **OURO)
    await _virar_admin(CHEFE)
    await consultar("update players set custom_lp = 300, custom_mmr = 1700, custom_peak_mmr = 1700")

    async def importar(csv: str) -> None:
        arquivo = tmp_path / "jogadores.csv"
        arquivo.write_text(csv, encoding="utf-8")
        resposta = await api.pedir(f"/admin/players/import?file_path={arquivo.as_posix()}", nome=CHEFE)
        assert resposta.status_code == 200, resposta.text

    async def elo_mmr_lp(nome: str) -> tuple[int, int, int]:
        linha = (await consultar(
            "select current_mmr, custom_mmr, custom_lp from players where summoner_name = $1", nome
        ))[0]
        return linha["current_mmr"], linha["custom_mmr"], linha["custom_lp"]

    # exportar e importar de volta não muda ninguém
    exportado = (await api.pedir("/admin/players/export", nome=CHEFE)).json()["csv"]
    await importar(exportado)
    assert await elo_mmr_lp("Ouro#BR1") == (1400, 1700, 300)

    # com MMR na linha, o elo é o MMR menos o LP; sem MMR, fica o elo salvo
    await importar(
        "summoner_name,custom_mmr,custom_lp\n"
        "Ouro#BR1,1900,100\nPrata#BR1,,50\nNovato#BR1,,\nVeterano#BR1,1500,0\n"
    )
    assert await elo_mmr_lp("Ouro#BR1") == (1800, 1900, 100)
    assert await elo_mmr_lp("Prata#BR1") == (1400, 1450, 50)
    assert await elo_mmr_lp("Novato#BR1") == (1200, 1200, 0)
    assert await elo_mmr_lp("Veterano#BR1") == (1500, 1500, 0)

    # a próxima entrada não apaga o que foi importado
    await _login(api, "Ouro#BR1")
    assert await elo_mmr_lp("Ouro#BR1") == (1800, 1900, 100)


async def test_e295_quem_nunca_teve_elo_entra_na_fila_com_1200(api: Api) -> None:
    await _login(api, "Velho#BR1")
    # cadastro antigo: elo zerado e MMR 1000
    await consultar("update players set current_mmr = 0, custom_mmr = 1000")

    await api.enfileirar(["Velho#BR1"])

    fila = (await api.pedir("/queue/status", nome="Velho#BR1", metodo="GET")).json()
    assert [p["customMmr"] for p in fila["playersInQueueList"]] == [1200]


async def test_partida_inteira_sem_elo_nenhum_com_novos_e_antigos(api: Api) -> None:
    dez = nomes()
    antigos, novos = dez[:5], dez[5:]
    for nome in antigos:
        await _login(api, nome, **OURO)  # elo salvo de uma sessão anterior
    for nome in dez:
        await _login(api, nome)  # hoje o elo do LoL não responde a ninguém

    partida = await api.ate_o_draft(dez)  # fila, partida encontrada e aceite
    await api.jogar(partida)
    for nome in dez:
        resposta = await api.confirmar(partida, nome)
        assert resposta.status_code == 200, f"{nome}: {resposta.text}"

    linha = (await consultar(
        "select status, participants_data from custom_matches where id = $1", partida
    ))[0]
    assert linha["status"] == "in_progress"
    mmr = {p["summonerName"]: p["mmr"] for p in json.loads(linha["participants_data"])}
    assert mmr == {**dict.fromkeys(antigos, 1400), **dict.fromkeys(novos, 1200)}
    for nome in antigos:
        assert (await _cadastro(nome))[:2] == (1400, 1400)


async def test_e302_o_nome_decomposto_nao_vira_outro_cadastro(api: Api) -> None:
    composto = "João Andrés#BR1"
    decomposto = unicodedata.normalize("NFD", composto)
    await _login(api, decomposto, **OURO)

    for nome in (decomposto, composto):
        resposta = await api.pedir(
            "/player/refresh-by-display-name", {"displayName": nome, "region": "br1"}, nome
        )
        assert resposta.json()["success"], resposta.text
        assert resposta.json()["data"]["current_mmr"] == 1400, resposta.text

    await _login(api, composto)
    gravados = await consultar("select summoner_name from players")
    assert [linha["summoner_name"] for linha in gravados] == [composto]


async def test_e302_o_cadastro_antigo_decomposto_e_o_mesmo_jogador(api: Api) -> None:
    """Linha gravada antes da regra única: entra, joga e recebe o resultado (E297, E302)."""
    from app.application.services.match_completion_service import MatchCompletionService
    from app.infrastructure.database import session as sessao
    from app.infrastructure.repositories import (
        SQLAlchemyMatchRepository,
        SQLAlchemyPlayerRepository,
    )

    dez = nomes(10, "João")
    antigo = unicodedata.normalize("NFD", dez[0])
    partida = await api.ate_o_draft(dez)
    await consultar("update players set summoner_name = $1 where summoner_name = $2", antigo, dez[0])
    await consultar("update custom_matches set status = 'in_progress' where id = $1", partida)

    async with sessao.AsyncSessionLocal() as s:
        servico = MatchCompletionService(
            SQLAlchemyMatchRepository(s), SQLAlchemyPlayerRepository(s)
        )
        await servico.complete_match(partida, 1)
        await s.commit()

    jogos = await consultar("select summoner_name, custom_games_played from players")
    assert sorted(linha["custom_games_played"] for linha in jogos) == [1] * 10, jogos
    await _login(api, dez[0])
    assert len(await consultar("select 1 from players")) == 10, "o nome virou outro cadastro"


@pytest.mark.parametrize("elo", [OURO, {"tier": "IRON", "division": "IV", "lp": 0}])
async def test_e308_o_recorde_de_quem_acabou_de_entrar_e_o_mmr_dele(api: Api, elo: dict) -> None:
    nome = nomes(1)[0]
    await _login(api, nome, **elo)

    _, mmr, recorde = await _cadastro(nome)

    assert recorde == mmr
