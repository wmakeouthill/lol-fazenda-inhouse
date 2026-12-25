"""P24a: votos, fim do jogo e LP uma vez só, contra o app de verdade sobre Postgres."""

from __future__ import annotations

import asyncio
import json
from datetime import datetime, timedelta

import asyncpg
import pytest
from conftest import BANCO, PG, Api, ate, consultar, nomes

from app.application.services.match_completion_service import MatchCompletionService
from app.infrastructure.cache.concurrency import event_bus
from app.infrastructure.cache.state_manager import state_manager
from app.infrastructure.database.session import AsyncSessionLocal
from app.infrastructure.repositories.match_repository_impl import SQLAlchemyMatchRepository
from app.infrastructure.repositories.player_repository_impl import SQLAlchemyPlayerRepository

DEZ = nomes()


async def em_andamento(api: Api) -> int:
    partida = await api.ate_o_draft(DEZ)
    await api.jogar(partida)
    for nome in DEZ:
        resposta = await api.confirmar(partida, nome)
        assert resposta.status_code == 200, resposta.text
    assert await situacao(partida) == "in_progress"
    return partida


async def situacao(partida: int) -> str:
    return (await consultar("select status from custom_matches where id=$1", partida))[0][0]


async def executar(sql: str, *argumentos) -> None:
    conexao = await asyncpg.connect(database=BANCO, **PG)
    try:
        await conexao.execute(sql, *argumentos)
    finally:
        await conexao.close()


async def vitorias_e_derrotas() -> tuple[int, int]:
    linha = await consultar(
        "select coalesce(sum(custom_wins),0), coalesce(sum(custom_losses),0) from players"
    )
    return int(linha[0][0]), int(linha[0][1])


async def alguem_esperando_trava() -> bool:
    linhas = await consultar(
        "select 1 from pg_stat_activity where datname = current_database() and wait_event_type = 'Lock'"
    )
    return bool(linhas)


async def concluir(partida: int, vencedor: str):
    async with AsyncSessionLocal() as sessao:
        servico = MatchCompletionService(
            SQLAlchemyMatchRepository(sessao), SQLAlchemyPlayerRepository(sessao)
        )
        resultado = await servico.complete_match(partida, vencedor)
        await sessao.commit()
        return resultado


def portao_na_conclusao(monkeypatch: pytest.MonkeyPatch) -> tuple[list[int], asyncio.Event]:
    """Segura quem já leu a partida e ainda não gravou."""
    chegaram: list[int] = []
    portao = asyncio.Event()
    original = MatchCompletionService._finalize_monitoring_if_needed

    async def esperar(self, *args):
        chegaram.append(1)
        await portao.wait()
        return await original(self, *args)

    monkeypatch.setattr(MatchCompletionService, "_finalize_monitoring_if_needed", esperar)
    return chegaram, portao


async def test_e381_duas_conclusoes_juntas_contam_uma_vez(api: Api, monkeypatch) -> None:
    partida = await em_andamento(api)
    chegaram, portao = portao_na_conclusao(monkeypatch)

    primeira = asyncio.create_task(concluir(partida, "blue"))
    assert await ate(lambda: _verdadeiro(bool(chegaram)))
    segunda = asyncio.create_task(concluir(partida, "red"))

    async def segunda_parada() -> bool:
        return len(chegaram) == 2 or segunda.done() or await alguem_esperando_trava()

    assert await ate(segunda_parada)
    portao.set()
    await asyncio.wait_for(primeira, 30)

    atrasada = await asyncio.wait_for(segunda, 30)
    assert (atrasada.already_completed, atrasada.winner_team) == (True, 1)
    assert await vitorias_e_derrotas() == (5, 5)


async def test_e383_cancelar_no_meio_da_conclusao_nao_vale(api: Api, monkeypatch) -> None:
    partida = await em_andamento(api)
    chegaram, portao = portao_na_conclusao(monkeypatch)

    conclusao = asyncio.create_task(concluir(partida, "blue"))
    assert await ate(lambda: _verdadeiro(bool(chegaram)))
    cancelamento = asyncio.create_task(api.pedir(f"/match/{partida}/cancel", {}, DEZ[1]))

    async def cancelamento_parado() -> bool:
        return cancelamento.done() or await alguem_esperando_trava()

    assert await ate(cancelamento_parado)
    portao.set()
    await asyncio.wait_for(conclusao, 30)
    resposta = await asyncio.wait_for(cancelamento, 30)

    assert resposta.status_code >= 400, resposta.text
    assert await situacao(partida) == "completed"
    assert await vitorias_e_derrotas() == (5, 5)


async def test_e381_aviso_de_fim_so_sai_depois_de_gravado(api: Api, monkeypatch) -> None:
    partida = await em_andamento(api)
    no_banco: list[str] = []
    publicar = event_bus.publish

    async def olhar_o_banco(evento: str, *args, **kwargs):
        if evento == "game.ended":
            no_banco.append(await situacao(partida))
        return await publicar(evento, *args, **kwargs)

    monkeypatch.setattr(event_bus, "publish", olhar_o_banco)
    await concluir(partida, "blue")

    assert no_banco == ["completed"]


async def _verdadeiro(valor: bool) -> bool:
    return valor


# número de jogo do servidor BR, maior que int32 (formato do histórico: BR1_2583404284)
JOGO = 2583404284


async def votar(api: Api, partida: int, nome: str, jogo: int = JOGO, **extra):
    return await api.pedir(
        f"/match/{partida}/vote", {"summonerName": nome, "lcuGameId": jogo, **extra}, nome
    )


async def contagem(api: Api, partida: int) -> dict:
    return (await api.pedir(f"/match/{partida}/votes", metodo="GET")).json()


async def linhas_de_voto(partida: int) -> list[tuple[int, int]]:
    linhas = await consultar(
        "select player_id, lcu_game_id from match_votes where match_id = $1 order by id", partida
    )
    return [(linha["player_id"], linha["lcu_game_id"]) for linha in linhas]


def reiniciar_servidor(monkeypatch) -> None:
    """O que só morava na memória do processo some."""
    from app.application.services import match_vote_service

    monkeypatch.setattr(match_vote_service, "_vote_service", None, raising=False)
    state_manager.__init__()


async def so_estas_pessoas(partida: int, pessoas: list[str]) -> None:
    """Os outros participantes passam a ser bots: sem sessão em lugar nenhum da partida."""
    def tirar_sessao(no):
        if isinstance(no, list):
            return [tirar_sessao(item) for item in no]
        if not isinstance(no, dict):
            return no
        nome = no.get("summonerName")
        bot = nome is not None and nome not in pessoas
        return {
            chave: tirar_sessao({k: v for k, v in valor.items() if k != "customSessionId"}
                                if bot and chave == "metadata" else valor)
            for chave, valor in no.items()
            if not (bot and chave == "customSessionId")
        }

    linha = (await consultar(
        "select participants_data, pick_ban_data from custom_matches where id = $1", partida
    ))[0]
    await executar(
        "update custom_matches set participants_data = $2, pick_ban_data = $3 where id = $1",
        partida, *[json.dumps(tirar_sessao(json.loads(coluna))) for coluna in linha],
    )


async def test_e349_voto_grava_numero_de_jogo_do_br(api: Api):
    partida = await em_andamento(api)

    resposta = await votar(api, partida, DEZ[0])

    assert resposta.status_code == 200, resposta.text
    assert [jogo for _, jogo in await linhas_de_voto(partida)] == [JOGO]


async def test_e347_voto_sobrevive_ao_reinicio_e_votar_de_novo_troca(api: Api, monkeypatch):
    partida = await em_andamento(api)
    for nome in DEZ[:5]:
        assert (await votar(api, partida, nome)).status_code == 200

    reiniciar_servidor(monkeypatch)
    depois = await contagem(api, partida)
    troca = await votar(api, partida, DEZ[0], JOGO + 1)

    assert depois == {str(JOGO): 5}
    assert troca.status_code == 200, troca.text
    assert await contagem(api, partida) == {str(JOGO): 4, str(JOGO + 1): 1}
    assert len(await linhas_de_voto(partida)) == 5
    assert await situacao(partida) == "in_progress"


async def test_e385_votacao_nao_vence_com_o_tempo(api: Api, monkeypatch):
    from app.application.services import match_vote_service

    partida = await em_andamento(api)
    assert (await votar(api, partida, DEZ[0])).status_code == 200

    class UmaHoraDepois(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime.now(tz) + timedelta(hours=1)

    monkeypatch.setattr(match_vote_service, "datetime", UmaHoraDepois, raising=False)
    resposta = await votar(api, partida, DEZ[1])

    assert resposta.status_code == 200, resposta.text
    assert await contagem(api, partida) == {str(JOGO): 2}


async def test_e391_votos_necessarios_seguem_as_pessoas_da_partida(api: Api):
    partida = await em_andamento(api)
    await so_estas_pessoas(partida, DEZ[:4])

    resposta = await votar(api, partida, DEZ[0])

    assert resposta.json()["requiredVotes"] == 4, resposta.text


async def test_e391_com_dez_pessoas_sao_seis(api: Api):
    partida = await em_andamento(api)

    resposta = await votar(api, partida, DEZ[0])

    assert resposta.json()["requiredVotes"] == 6, resposta.text
