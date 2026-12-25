"""Cada mudança de etapa: cancelar junto, falhar uma vez no banco e reiniciar."""

from __future__ import annotations

import asyncio

import pytest

from tests.integration.conftest import Api, consultar, nomes, sessao_de
from tests.integration.test_r2_cancelamento import _cancelar, _eventos, _retomar, _status
from tests.integration.test_r2_falhas import _draft_andando, _falhar_uma_vez, _fim_do_draft, _reiniciar


@pytest.mark.parametrize("quando", ["antes_de_gravar", "depois_de_gravar"])
@pytest.mark.parametrize("indice", [0, 10, 19])
async def test_cancelar_junto_com_uma_escolha(
    api: Api, monkeypatch: pytest.MonkeyPatch, indice: int, quando: str
) -> None:
    from app.application.services.draft_persistence_service import DraftPersistenceService
    from app.application.services.draft_service import get_draft_service
    from app.infrastructure.cache.state_manager import state_manager

    dez = nomes()
    partida = await api.ate_o_draft(dez)
    await api.jogar(partida, indice)
    gravar = DraftPersistenceService.update_draft_action
    chegou = asyncio.Event()

    async def gravar_devagar(self, **campos):
        if quando == "antes_de_gravar":
            chegou.set()
            await asyncio.sleep(0.5)
        resultado = await gravar(self, **campos)
        if quando == "depois_de_gravar":
            chegou.set()
            await asyncio.sleep(0.5)
        return resultado

    monkeypatch.setattr(DraftPersistenceService, "update_draft_action", gravar_devagar)
    vez = (await api.dados_do_draft(partida))["currentPlayer"]
    escolha = asyncio.create_task(api.agir(partida, vez))
    await chegou.wait()
    cancelar = await _cancelar(api, partida, dez[0])
    await escolha
    await asyncio.sleep(1.5)

    assert cancelar.status_code == 200, cancelar.text
    assert await _status(partida) == "cancelled"
    assert (await api.dados_do_draft(partida))["status"] == "cancelled"
    assert partida not in get_draft_service()._active_timers
    assert await state_manager.get_draft_state(partida) is None
    avisos = _eventos(
        api, "draft.draft_action", "draft.draft_completed", "draft.timer", "draft.cancelled"
    )
    assert avisos[-1] == "draft.cancelled", avisos[-5:]
    estados = await consultar("select distinct state from players")
    assert [r["state"] for r in estados] == ["idle"]


@pytest.mark.parametrize("indice", [0, 19])
async def test_falha_ao_gravar_uma_escolha_nao_pula_nem_perde_a_vez(
    api: Api, monkeypatch: pytest.MonkeyPatch, indice: int
) -> None:
    from app.application.services.draft_persistence_service import DraftPersistenceService

    dez = nomes()
    partida = await api.ate_o_draft(dez)
    await api.jogar(partida, indice)
    _falhar_uma_vez(monkeypatch, DraftPersistenceService, "update_draft_action")
    vez = (await api.dados_do_draft(partida))["currentPlayer"]

    assert (await api.agir(partida, vez)).status_code >= 500
    assert (await api.dados_do_draft(partida))["currentIndex"] == indice
    assert _draft_andando(partida)
    assert (await api.agir(partida, vez)).status_code == 200
    assert (await api.dados_do_draft(partida))["currentIndex"] == indice + 1


async def test_falha_ao_gravar_uma_confirmacao_deixa_tentar_de_novo(
    api: Api, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.application.services.draft_persistence_service import DraftPersistenceService

    dez = nomes()
    partida = await _fim_do_draft(api, dez, 9)
    _falhar_uma_vez(monkeypatch, DraftPersistenceService, "_update_pick_ban_data")

    assert (await api.confirmar(partida, dez[9])).status_code >= 500
    assert len((await api.dados_do_draft(partida))["confirmations"]) == 9
    assert (await api.confirmar(partida, dez[9])).status_code == 200
    assert await _status(partida) == "in_progress"


@pytest.mark.parametrize("etapa", ["draft", "confirmacao", "jogo"])
async def test_falha_ao_cancelar_nao_deixa_meio_cancelada(
    api: Api, monkeypatch: pytest.MonkeyPatch, etapa: str
) -> None:
    from app.infrastructure.repositories.match_repository_impl import SQLAlchemyMatchRepository

    dez = nomes()
    if etapa == "draft":
        partida = await api.ate_o_draft(dez)
    else:
        partida = await _fim_do_draft(api, dez, 10 if etapa == "jogo" else 0)
    antes = await _status(partida)
    _falhar_uma_vez(monkeypatch, SQLAlchemyMatchRepository, "update")

    assert (await _cancelar(api, partida, dez[0])).status_code >= 500
    assert await _status(partida) == antes
    assert not _eventos(api, "match.cancelled", "draft.cancelled", "game.cancelled")
    assert (await _cancelar(api, partida, dez[0])).status_code == 200
    assert await _status(partida) == "cancelled"


async def test_a_fila_e_o_jogo_sobrevivem_ao_reinicio(
    api: Api, monkeypatch: pytest.MonkeyPatch
) -> None:
    dez = nomes()
    await api.enfileirar(dez)
    _reiniciar(monkeypatch)
    await _retomar()
    partida = await api.formar()
    for nome in dez:
        assert (await api.aceitar(partida, nome)).status_code == 200
    from app.application.services.draft_service import get_draft_service

    for _ in range(100):
        if partida in get_draft_service()._active_timers:
            break
        await asyncio.sleep(0.05)
    await api.jogar(partida)
    for nome in dez:
        assert (await api.confirmar(partida, nome)).status_code == 200

    _reiniciar(monkeypatch)
    await _retomar()

    assert await _status(partida) == "in_progress"
    assert not _draft_andando(partida)
    ativa = await api.pedir(
        f"/queue/my-active-match?summonerName=Jog0%23BR1", None, dez[0], metodo="GET"
    )
    assert ativa.status_code == 200 and ativa.json()["status"] == "in_progress", ativa.text
    assert (await _cancelar(api, partida, dez[0])).status_code == 200
    assert await _status(partida) == "cancelled"


@pytest.mark.parametrize("instante", ["antes_de_gravar", "antes_do_aceite_existir"])
async def test_reabrir_no_instante_da_formacao_nao_perde_a_vaga(
    api: Api, monkeypatch: pytest.MonkeyPatch, instante: str
) -> None:
    from app.application.services.matchmaking_service import MatchmakingService
    from app.infrastructure.tasks import matchmaking_orchestrator_task as orquestrador

    dono, nome = (
        (MatchmakingService, "create_match")
        if instante == "antes_de_gravar"
        else (orquestrador, "publish_queue_update")
    )
    original = getattr(dono, nome)
    chegou = asyncio.Event()

    async def devagar(*args, **kwargs):
        chegou.set()
        await asyncio.sleep(0.5)
        return await original(*args, **kwargs)

    monkeypatch.setattr(dono, nome, devagar)
    dez = nomes()
    nova = sessao_de(dez[0]).replace("__s1", "__s2")  # mesmo PC, app reaberto
    await api.enfileirar(dez)
    formar = asyncio.create_task(api.formar())
    await chegou.wait()
    retomar = await api.pedir(
        "/queue/my-active-match?summonerName=Jog0%23BR1", None, dez[0],
        metodo="GET", sessao=nova,
    )
    partida = await formar

    assert retomar.status_code == 200, retomar.text
    resposta = await api.aceitar(partida, dez[0], sessao=nova)
    assert resposta.status_code == 200, resposta.text
