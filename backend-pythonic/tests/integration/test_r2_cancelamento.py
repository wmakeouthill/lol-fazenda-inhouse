"""Aceite e cancelamento (E91, E92, E103, E108, E112, E113, E126)."""

from __future__ import annotations

import asyncio

import pytest

from tests.integration.conftest import Api, ate, consultar, nomes, sessao_de


async def _retomar() -> None:
    """O mesmo que o servidor faz ao subir."""
    from app.application.services.draft_service import get_draft_service
    from app.application.services.match_acceptance_service import get_match_acceptance_service
    from app.application.services.match_session_recovery_service import (
        MatchSessionRecoveryService,
    )
    from app.infrastructure.database.session import AsyncSessionLocal
    from app.infrastructure.repositories.match_repository_impl import SQLAlchemyMatchRepository

    async with AsyncSessionLocal() as sessao:
        retomada = MatchSessionRecoveryService(
            session=sessao,
            match_repository=SQLAlchemyMatchRepository(sessao),
            acceptance_service=get_match_acceptance_service(),
            draft_service=get_draft_service(),
        )
        await retomada.restore_accepting_matches()
        await retomada.restore_draft_matches()


async def _status(partida: int) -> str:
    linha = await consultar("select status from custom_matches where id = $1", partida)
    return linha[0]["status"]


def _eventos(api: Api, *tipos: str) -> list[str]:
    return [e for e, _ in api.eventos if e in tipos]


async def _cancelar(api: Api, partida: int, nome: str):
    return await api.pedir(f"/match/{partida}/cancel", {}, nome)


async def _ate_o_decimo_aceite(api: Api, dez: list[str]) -> int:
    await api.enfileirar(dez)
    partida = await api.formar()
    for nome in dez[:9]:
        assert (await api.aceitar(partida, nome)).status_code == 200
    return partida


@pytest.mark.parametrize("atraso_no", ["antes", "depois"])
async def test_e91_cancelar_logo_apos_o_decimo_aceite(
    api: Api, monkeypatch: pytest.MonkeyPatch, atraso_no: str
) -> None:
    from app.application.services.draft_service import get_draft_service
    from app.application.services.match_acceptance_service import MatchAcceptanceService
    from app.infrastructure.cache.state_manager import state_manager

    passar = MatchAcceptanceService._update_match_status_to_draft
    chegou = asyncio.Event()

    async def passar_devagar(self, match_id):
        if atraso_no == "antes":
            chegou.set()
            await asyncio.sleep(0.5)
        resultado = await passar(self, match_id)
        if atraso_no == "depois":
            chegou.set()
            await asyncio.sleep(0.5)
        return resultado

    monkeypatch.setattr(MatchAcceptanceService, "_update_match_status_to_draft", passar_devagar)
    dez = nomes()
    partida = await _ate_o_decimo_aceite(api, dez)

    ultimo = asyncio.create_task(api.aceitar(partida, dez[9]))
    await chegou.wait()
    cancelar = await _cancelar(api, partida, dez[0])
    await ultimo
    await asyncio.sleep(1.5)

    assert cancelar.status_code == 200, cancelar.text
    assert await _status(partida) == "cancelled"
    assert await state_manager.get_draft_state(partida) is None
    assert partida not in get_draft_service()._active_timers
    assert (await api.dados_do_draft(partida))["status"] == "cancelled"
    avisos = _eventos(api, "draft.draft_started", "match.cancelled", "draft.cancelled")
    assert avisos[-1] != "draft.draft_started", avisos  # nada de draft depois do cancelado
    assert (await api.entrar("Outra#BR1")).status_code == 201


async def test_e91_cancelar_junto_com_a_decima_confirmacao_deixa_um_estado_so(
    api: Api, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.application.services.match_service import MatchService

    dez = nomes()
    partida = await api.ate_o_draft(dez)
    await api.jogar(partida)
    for nome in dez[:9]:
        assert (await api.confirmar(partida, nome)).status_code == 200

    iniciar = MatchService.start_game
    chegou = asyncio.Event()

    async def iniciar_devagar(self, match_id):
        gravar = self._match_repo.update

        async def gravar_devagar(entidade):
            chegou.set()
            await asyncio.sleep(0.6)
            return await gravar(entidade)

        self._match_repo.update = gravar_devagar
        return await iniciar(self, match_id)

    monkeypatch.setattr(MatchService, "start_game", iniciar_devagar)
    ultima = asyncio.create_task(api.confirmar(partida, dez[9]))
    await chegou.wait()
    cancelar = await _cancelar(api, partida, dez[0])
    await ultima

    assert cancelar.status_code == 200, cancelar.text
    assert await _status(partida) == "cancelled"
    assert (await api.dados_do_draft(partida))["status"] == "cancelled"
    avisos = _eventos(api, "game.started", "game.cancelled", "match.cancelled", "draft.cancelled")
    assert avisos[-1] != "game.started", avisos
    estados = await consultar("select distinct state from players")
    assert [r["state"] for r in estados] == ["idle"]


@pytest.mark.parametrize("metodo", ["POST", "DELETE"])
async def test_e92_so_um_dos_dez_cancela_a_partida(api: Api, metodo: str) -> None:
    dez = nomes()
    await api.enfileirar(dez)
    partida = await api.formar()
    url = f"/match/{partida}/cancel"

    anonimo = await api.http.request(metodo, url)
    sessao_errada = await api.pedir(url, {}, dez[0], metodo=metodo, sessao=sessao_de(dez[1]))
    de_fora = await api.pedir(url, {}, "Zed#BR1", metodo=metodo)

    assert [r.status_code for r in (anonimo, sessao_errada, de_fora)] == [403, 403, 403]
    assert await _status(partida) == "accepting"
    assert (await api.pedir(url, {}, dez[0], metodo=metodo)).status_code == 200


async def test_e103_cancelar_no_aceite_grava_antes_de_avisar_e_devolve_quem_aceitou(
    api: Api,
) -> None:
    from app.infrastructure.cache.concurrency import event_bus

    dez = nomes()
    partida = await _ate_o_decimo_aceite(api, dez)
    no_aviso: list[tuple[str, int]] = []

    async def ouvir(_dados) -> None:
        fila = await consultar("select count(*) from queue_players")
        no_aviso.append((await _status(partida), fila[0]["count"]))

    cancelar_assinatura = event_bus.subscribe("match.cancelled", ouvir)
    try:
        resposta = await _cancelar(api, partida, dez[0])
        await asyncio.sleep(0.5)
    finally:
        cancelar_assinatura()

    assert resposta.status_code == 200, resposta.text
    assert no_aviso == [("cancelled", 9)]


async def test_e108_partida_cancelada_nao_aceita_confirmacao(api: Api) -> None:
    dez = nomes()
    partida = await api.ate_o_draft(dez)
    await api.jogar(partida)
    assert (await api.confirmar(partida, dez[0])).status_code == 200
    assert (await _cancelar(api, partida, dez[0])).status_code == 200
    api.eventos.clear()

    resposta = await api.confirmar(partida, dez[1])

    assert resposta.status_code == 409, resposta.text
    assert _eventos(api, "draft.confirmation_update") == []


async def test_e112_depois_de_reiniciar_os_bots_ainda_aceitam(
    api: Api, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.application.services import match_acceptance_service as modulo
    from app.infrastructure.cache.state_manager import state_manager
    from app.infrastructure.config.settings import settings

    monkeypatch.setattr(settings, "MATCH_ACCEPTANCE_BOT_DELAY_SECONDS", 30)
    await api.enfileirar(["Bot1", *nomes(9)])
    await consultar("update queue_players set custom_session_id = null"
                    " where summoner_name = 'Bot1'")
    partida = await api.formar()

    # o servidor caiu antes de o bot aceitar
    for tarefa in modulo.get_match_acceptance_service()._background_tasks:
        tarefa.cancel()
    state_manager.__init__()
    monkeypatch.setattr(modulo, "_acceptance_service", None)
    monkeypatch.setattr(settings, "MATCH_ACCEPTANCE_BOT_DELAY_SECONDS", 0)

    await _retomar()

    async def bot_aceitou() -> bool:
        return bool(await consultar(
            "select 1 from match_acceptances where match_id = $1 and summoner_name = 'Bot1'",
            partida,
        ))

    assert await ate(bot_aceitou), "o bot não aceitou depois do reinício"


async def test_e113_todo_aviso_de_aceite_e_cancelamento_leva_uma_versao_que_cresce(
    api: Api,
) -> None:
    dez = nomes()
    await api.enfileirar(dez)
    partida = await api.formar()
    for nome in dez:
        assert (await api.aceitar(partida, nome)).status_code == 200

    async def passou() -> bool:
        return bool(_eventos(api, "match.all_accepted"))

    assert await ate(passou)
    await asyncio.sleep(0.5)
    assert (await _cancelar(api, partida, dez[0])).status_code == 200

    versoes = {
        tipo: [d.get("version") for e, d in api.eventos if e == tipo]
        for tipo in ("match.player_accepted", "match.all_accepted", "draft.cancelled")
    }
    aceites = versoes["match.player_accepted"]
    assert len(aceites) == 10 and aceites == sorted(set(aceites)), versoes
    assert versoes["match.all_accepted"][0] > aceites[-1], versoes
    assert versoes["draft.cancelled"][0] > versoes["match.all_accepted"][0], versoes


async def test_e113_cancelamento_no_aceite_e_contagem_levam_versao(api: Api) -> None:
    dez = nomes()
    partida = await _ate_o_decimo_aceite(api, dez)
    aceitos = [d["version"] for e, d in api.eventos if e == "match.player_accepted"]

    def contagens() -> list:
        return [d.get("version") for e, d in api.eventos if e == "match.acceptance_timer"]

    async def contou_de_novo() -> bool:  # a contagem de 1 em 1 s depois do 9º aceite
        return aceitos[-1] in contagens()

    assert await ate(contou_de_novo), contagens()
    assert (await _cancelar(api, partida, dez[0])).status_code == 200

    cancelado = [d for e, d in api.eventos if e == "match.cancelled"][-1]
    assert cancelado.get("version", 0) > aceitos[-1], cancelado


async def test_e126_a_consulta_da_partida_em_aceite_diz_o_tempo_que_falta(api: Api) -> None:
    dez = nomes()
    partida = await _ate_o_decimo_aceite(api, dez)
    await asyncio.sleep(1.2)

    consulta = await api.pedir(
        f"/queue/my-active-match?summonerName={dez[0].replace('#', '%23')}", None, dez[0],
        metodo="GET",
    )

    corpo = consulta.json()
    assert corpo["matchId"] == partida and corpo["acceptedCount"] == 9, corpo
    assert 0 < corpo["secondsRemaining"] < 30, corpo
    assert corpo["version"] >= 9, corpo
