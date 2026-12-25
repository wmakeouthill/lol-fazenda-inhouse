"""Falha de banco e reinício (E90, E94-E98, E100-E102, E110, E122)."""

from __future__ import annotations

import asyncio
import json
import time
from contextlib import asynccontextmanager
from types import SimpleNamespace
from typing import Any

import pytest

from tests.integration.conftest import Api, ate, consultar, nomes, sessao_de
from tests.integration.test_r2_cancelamento import _ate_o_decimo_aceite, _retomar, _status


async def _varrer() -> None:
    """A recuperação periódica: a partida precisa estar parada em duas passadas."""
    from app.infrastructure.tasks.match_recovery_task import MatchRecoveryTask

    tarefa = MatchRecoveryTask()
    await tarefa.execute()
    await tarefa.execute()


def _reiniciar(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.application.services import draft_service, match_acceptance_service
    from app.infrastructure.cache.state_manager import state_manager

    state_manager.__init__()
    monkeypatch.setattr(draft_service, "_draft_service", None)
    monkeypatch.setattr(match_acceptance_service, "_acceptance_service", None)


def _falhar_uma_vez(monkeypatch: pytest.MonkeyPatch, alvo: Any, nome: str) -> None:
    original = getattr(alvo, nome)
    falhas = [ConnectionError("banco piscou")]

    async def talvez(*args: Any, **kwargs: Any) -> Any:
        if falhas:
            raise falhas.pop()
        return await original(*args, **kwargs)

    monkeypatch.setattr(alvo, nome, talvez)


def _draft_andando(partida: int) -> bool:
    from app.application.services.draft_service import get_draft_service

    timer = get_draft_service()._active_timers.get(partida)
    return bool(timer and not timer.done())


async def _fim_do_draft(api: Api, dez: list[str], confirmacoes: int = 0) -> int:
    partida = await api.ate_o_draft(dez)
    await api.jogar(partida)
    for nome in dez[:confirmacoes]:
        assert (await api.confirmar(partida, nome)).status_code == 200
    return partida


async def test_e90_falha_logo_apos_formar_a_partida_nao_prende_os_dez(
    api: Api, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.infrastructure.tasks import matchmaking_orchestrator_task as orquestrador

    dez = nomes()
    await api.enfileirar(dez)
    _falhar_uma_vez(monkeypatch, orquestrador, "publish_queue_update")
    partida = await api.formar()
    assert not [e for e, _ in api.eventos if e == "match.found"]

    await _varrer()

    assert [e for e, _ in api.eventos if e == "match.found"]
    assert (await api.aceitar(partida, dez[0])).status_code == 200


async def test_e90_o_cronometro_do_aceite_liga_antes_do_aviso(
    api: Api, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.application.services.match_acceptance_service import (
        MatchAcceptanceService,
        get_match_acceptance_service,
    )

    await api.enfileirar(nomes())
    _falhar_uma_vez(monkeypatch, MatchAcceptanceService, "_build_match_found_payload")
    partida = await api.formar()

    assert partida in get_match_acceptance_service()._active_timers


async def test_e90_falha_no_fim_do_prazo_do_aceite_e_refeita(
    api: Api, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.application.services.match_acceptance_service import MatchAcceptanceService
    from app.infrastructure.config.settings import settings

    monkeypatch.setattr(settings, "MATCH_ACCEPTANCE_TIMEOUT_SECONDS", 1)
    _falhar_uma_vez(monkeypatch, MatchAcceptanceService, "_apply_dodge_penalty")
    dez = nomes()
    partida = await _ate_o_decimo_aceite(api, dez)
    await asyncio.sleep(2.5)
    assert await _status(partida) == "accepting"

    await _varrer()

    assert await _status(partida) == "cancelled"
    fila = await consultar("select count(*) from queue_players")
    assert fila[0]["count"] == 9


async def test_e90_falha_na_passagem_para_o_draft_e_refeita(
    api: Api, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.application.services.match_acceptance_service import MatchAcceptanceService

    _falhar_uma_vez(monkeypatch, MatchAcceptanceService, "_update_match_status_to_draft")
    dez = nomes()
    partida = await _ate_o_decimo_aceite(api, dez)
    assert (await api.aceitar(partida, dez[9])).status_code == 200
    await asyncio.sleep(0.5)
    assert await _status(partida) == "accepting"

    await _varrer()

    assert await _status(partida) == "draft"
    assert _draft_andando(partida)


async def test_e90_draft_que_nao_abriu_e_aberto_depois(
    api: Api, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.application.services.draft_service import DraftService

    _falhar_uma_vez(monkeypatch, DraftService, "_update_pick_ban_data_for_draft_start")
    dez = nomes()
    partida = await _ate_o_decimo_aceite(api, dez)
    assert (await api.aceitar(partida, dez[9])).status_code == 200
    await asyncio.sleep(0.5)
    assert await _status(partida) == "draft"
    assert not _draft_andando(partida)

    await _varrer()

    assert _draft_andando(partida)
    assert [e for e, _ in api.eventos if e == "draft.draft_started"]
    assert (await api.dados_do_draft(partida))["phase"] != "match_found"


async def test_e90_a_varredura_nao_mexe_em_partida_que_anda(api: Api) -> None:
    dez = nomes()
    partida = await api.ate_o_draft(dez)
    await api.jogar(partida, 2)
    antes = await api.dados_do_draft(partida)
    api.eventos.clear()

    await _varrer()

    assert await api.dados_do_draft(partida) == antes
    assert not [e for e, _ in api.eventos if e != "draft.timer"]


async def test_e94_depois_de_reiniciar_com_o_draft_completo_ainda_da_para_editar(
    api: Api, monkeypatch: pytest.MonkeyPatch
) -> None:
    dez = nomes()
    partida = await _fim_do_draft(api, dez)
    _reiniciar(monkeypatch)
    await _retomar()
    dados = await api.dados_do_draft(partida)
    quem = next(a["byPlayer"] for a in dados["actions"] if a["type"] == "pick")

    resposta = await api.pedir(
        f"/draft/{partida}/changePick", {"playerId": quem, "championId": 100}, quem
    )

    assert resposta.status_code == 200, resposta.text


@pytest.mark.parametrize("como", ["reinicio", "varredura"])
async def test_e95_dez_confirmacoes_sem_o_comeco_sao_retomadas(
    api: Api, monkeypatch: pytest.MonkeyPatch, como: str
) -> None:
    from app.application.services.draft_confirmation_service import DraftConfirmationService

    dez = nomes()
    partida = await _fim_do_draft(api, dez, 9)
    _falhar_uma_vez(monkeypatch, DraftConfirmationService, "_transition_to_in_progress")
    await api.confirmar(partida, dez[9])
    assert await _status(partida) == "draft"

    if como == "reinicio":
        _reiniciar(monkeypatch)
        await _retomar()
    else:
        await _varrer()

    assert await _status(partida) == "in_progress"


async def test_e96_o_tempo_fora_do_ar_nao_e_descontado_da_vez(
    api: Api, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.infrastructure.cache.state_manager import state_manager

    dez = nomes()
    partida = await api.ate_o_draft(dez)
    dados = await api.dados_do_draft(partida)
    dados["lastActionStartMs"] = int((time.time() - 60) * 1000)
    _reiniciar(monkeypatch)
    await consultar("update custom_matches set pick_ban_data = $1 where id = $2",
                    json.dumps(dados), partida)

    await _retomar()
    await asyncio.sleep(1.5)

    depois = await api.dados_do_draft(partida)
    assert depois["currentIndex"] == 0
    assert depois["lastActionStartMs"] > dados["lastActionStartMs"] + 50_000
    draft = await state_manager.get_draft_state(partida)
    assert draft.timer_remaining >= draft.timer_seconds - 3


async def test_e96_o_tempo_fora_do_ar_nao_e_descontado_do_aceite(
    api: Api, monkeypatch: pytest.MonkeyPatch
) -> None:
    dez = nomes()
    partida = await _ate_o_decimo_aceite(api, dez)
    _reiniciar(monkeypatch)
    await consultar(
        "update custom_matches set created_at = created_at - interval '40 seconds',"
        " pick_ban_data = jsonb_set(pick_ban_data::jsonb, '{createdAt}',"
        " to_jsonb(((pick_ban_data->>'createdAt')::bigint - 40000)))::json where id = $1",
        partida,
    )

    await _retomar()
    await asyncio.sleep(0.5)

    assert await _status(partida) == "accepting"
    assert (await api.aceitar(partida, dez[9])).status_code == 200


async def test_e97_os_emissores_ligam_antes_da_retomada(monkeypatch: pytest.MonkeyPatch) -> None:
    from app import main
    from app.application.services.match_session_recovery_service import (
        MatchSessionRecoveryService,
    )
    from app.interfaces.grpc import server
    from app.interfaces.grpc.event_emitter import grpc_event_emitter

    ordem: list[str] = []

    async def nada(*_: Any) -> list:
        return []

    async def retomou(self) -> list:
        ordem.append("retomada")
        return []

    async def parar(*_: Any) -> None:
        raise _Basta

    class _Basta(Exception):
        pass

    async def trava() -> Any:
        return SimpleNamespace(close=nada)

    monkeypatch.setattr(main, "acquire_single_instance_lock", trava)
    monkeypatch.setattr(main, "register_realtime_event_bridges", lambda: ordem.append("websocket"))
    monkeypatch.setattr(main, "register_discord_event_bridges", lambda: ordem.append("discord"))
    # a subida para antes do desligamento: o bot de verdade ficaria ligado para os testes seguintes
    monkeypatch.setattr(main.discord_runtime, "start", lambda: None)
    monkeypatch.setattr(
        grpc_event_emitter, "subscribe_to_event_bus", lambda: ordem.append("grpc")
    )
    monkeypatch.setattr(grpc_event_emitter, "load_owners", nada)  # sem banco neste teste
    monkeypatch.setattr(MatchSessionRecoveryService, "restore_accepting_matches", retomou)
    monkeypatch.setattr(MatchSessionRecoveryService, "restore_draft_matches", nada)
    monkeypatch.setattr(
        "app.application.services.match_monitoring_recovery_service."
        "MatchMonitoringRecoveryService.restore_in_progress_matches",
        nada,
    )
    monkeypatch.setattr(server, "start_grpc_server", parar)  # basta chegar até aqui
    monkeypatch.setattr(
        main,
        "get_task_manager",
        lambda: SimpleNamespace(
            get_task=lambda _: None, register=lambda _: None, start_all=nada, stop_all=nada
        ),
    )

    with pytest.raises(_Basta):
        async with main.lifespan(main.app):
            pass

    assert ordem.index("retomada") > max(ordem.index(x) for x in ("websocket", "grpc", "discord"))


async def test_e98_falha_ao_ligar_o_monitor_nao_cala_o_comeco(
    api: Api, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.application.services.draft_confirmation_service import DraftConfirmationService

    dez = nomes()
    partida = await _fim_do_draft(api, dez, 9)

    async def cai(*_: Any) -> None:
        raise ConnectionError("monitor fora")

    monkeypatch.setattr(DraftConfirmationService, "_start_monitoring", cai)
    resposta = await api.confirmar(partida, dez[9])

    assert resposta.status_code == 200, resposta.text
    assert [e for e, _ in api.eventos if e == "game.started"]


@pytest.mark.parametrize("com_reinicio", [False, True])
async def test_e100_quem_some_nao_prende_os_nove(
    api: Api, monkeypatch: pytest.MonkeyPatch, com_reinicio: bool
) -> None:
    from app.infrastructure.config.settings import settings

    monkeypatch.setattr(settings, "DRAFT_CONFIRMATION_TIMEOUT_SECONDS", 3)
    dez = nomes()
    partida = await _fim_do_draft(api, dez, 9)
    if com_reinicio:
        _reiniciar(monkeypatch)
        await _retomar()

    async def cancelada() -> bool:
        return await _status(partida) == "cancelled"

    assert await ate(cancelada, 10), "a confirmação não venceu"
    fila = await consultar("select summoner_name from queue_players order by summoner_name")
    assert [r["summoner_name"] for r in fila] == dez[:9]
    aviso = [d for e, d in api.eventos if e == "draft.cancelled"][-1]
    assert aviso["reason"] == "confirmation_timeout"
    assert (await api.entrar(dez[9])).status_code == 201


async def test_e101_falha_ao_gravar_a_edicao_nao_libera_o_campeao(
    api: Api, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.application.services.draft_persistence_service import DraftPersistenceService

    dez = nomes()
    partida = await _fim_do_draft(api, dez)
    escolhas = [
        a for a in (await api.dados_do_draft(partida))["actions"] if a["type"] == "pick"
    ]
    a, b = escolhas[0], escolhas[1]

    async def editar(quem: str, campeao: int):
        return await api.pedir(
            f"/draft/{partida}/changePick", {"playerId": quem, "championId": campeao}, quem
        )

    with monkeypatch.context() as troca:
        _falhar_uma_vez(troca, DraftPersistenceService, "_update_pick_ban_data")
        assert (await editar(a["byPlayer"], 100)).status_code >= 400
    resposta = await editar(b["byPlayer"], a["championId"])

    assert resposta.status_code >= 400, resposta.text
    picks = [
        x["championId"]
        for x in (await api.dados_do_draft(partida))["actions"]
        if x["type"] == "pick"
    ]
    assert len(picks) == len(set(picks)), picks


async def test_e102_reabrir_no_comeco_do_draft_fica_com_a_sessao_nova(
    api: Api, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.application.services.draft_persistence_service import DraftPersistenceService
    from app.application.services.session_takeover_service import take_over_session

    gravar = DraftPersistenceService._update_pick_ban_data
    abrindo = asyncio.Event()

    async def devagar(self, match_id, dados):
        if dados.get("phase") == "draft" and not abrindo.is_set():
            abrindo.set()
            await asyncio.sleep(0.6)
        return await gravar(self, match_id, dados)

    monkeypatch.setattr(DraftPersistenceService, "_update_pick_ban_data", devagar)
    dez = nomes()
    partida = await _ate_o_decimo_aceite(api, dez)
    assert (await api.aceitar(partida, dez[9])).status_code == 200
    await abrindo.wait()
    nova = sessao_de(dez[0])[:-1] + "2"

    assert await take_over_session(dez[0], nova)
    await asyncio.sleep(1)

    assert nova in json.dumps(await api.dados_do_draft(partida))


async def test_e110_quem_desiste_de_esperar_nao_solta_a_trava_dos_outros() -> None:
    from app.infrastructure.cache.concurrency import DistributedLock

    dentro = 0
    pico = 0

    @asynccontextmanager
    async def contando():
        nonlocal dentro, pico
        async with DistributedLock("e110").acquire():
            dentro += 1
            pico = max(pico, dentro)
            try:
                yield
            finally:
                dentro -= 1

    async def usar(segundos: float) -> None:
        async with contando():
            await asyncio.sleep(segundos)

    DistributedLock._locks.pop("e110", None)
    a = asyncio.create_task(usar(0.3))
    await asyncio.sleep(0.05)
    b = asyncio.create_task(usar(0.1))
    await asyncio.sleep(0.05)
    b.cancel()
    await asyncio.sleep(0.05)
    c = asyncio.create_task(usar(0.1))
    await asyncio.gather(a, b, c, return_exceptions=True)

    assert pico == 1


async def test_e122_o_draft_sai_da_memoria_quando_o_jogo_comeca(api: Api) -> None:
    from app.application.services.draft_service import get_draft_service
    from app.infrastructure.cache.state_manager import state_manager

    dez = nomes()
    partida = await _fim_do_draft(api, dez, 10)

    assert await _status(partida) == "in_progress"
    assert await state_manager.get_draft_state(partida) is None
    servico = get_draft_service()
    assert partida not in servico._active_timers
    assert partida not in servico._active_bot_actions


async def test_e149_a_lista_de_campeoes_vem_antes_das_vezes_e_nao_passa_do_prazo(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import app.main as main
    from app.application.services.match_session_recovery_service import (
        MatchSessionRecoveryService,
    )
    from app.infrastructure.external import champion_service
    from app.interfaces.grpc import server
    from app.interfaces.grpc.event_emitter import grpc_event_emitter

    ordem: list = []

    async def nada(*_: Any) -> list:
        return []

    async def retomou(self) -> list:
        servico = champion_service.get_champion_service()
        ordem.append(("retomada dos drafts", len(servico._champions)))
        return []

    class _Basta(Exception):
        pass

    async def parar(*_: Any) -> None:
        raise _Basta

    async def trava() -> Any:
        return SimpleNamespace(close=nada)

    solta = asyncio.Event()

    async def parada(self) -> int:  # o Data Dragon não responde
        await solta.wait()
        return 0

    monkeypatch.setattr(champion_service, "_champion_service", None)  # servidor recém-ligado
    monkeypatch.setattr(champion_service.ChampionService, "refresh", parada)
    monkeypatch.setattr(champion_service.ChampionService, "LOAD_TIMEOUT_SECONDS", 0.2, raising=False)
    monkeypatch.setattr(main, "acquire_single_instance_lock", trava)
    monkeypatch.setattr(main, "register_realtime_event_bridges", lambda: None)
    monkeypatch.setattr(main, "register_discord_event_bridges", lambda: None)
    monkeypatch.setattr(main.discord_runtime, "start", lambda: None)  # idem: não há desligamento
    monkeypatch.setattr(grpc_event_emitter, "subscribe_to_event_bus", lambda: None)
    monkeypatch.setattr(grpc_event_emitter, "load_owners", nada)  # sem banco neste teste
    monkeypatch.setattr(MatchSessionRecoveryService, "restore_accepting_matches", nada)
    monkeypatch.setattr(MatchSessionRecoveryService, "restore_draft_matches", retomou)
    monkeypatch.setattr(
        "app.application.services.match_monitoring_recovery_service."
        "MatchMonitoringRecoveryService.restore_in_progress_matches",
        nada,
    )
    monkeypatch.setattr(server, "start_grpc_server", parar)
    monkeypatch.setattr(
        main,
        "get_task_manager",
        lambda: SimpleNamespace(
            get_task=lambda _: None, register=lambda _: None, start_all=nada, stop_all=nada
        ),
    )

    async def subir() -> None:
        with pytest.raises(_Basta):
            async with main.lifespan(main.app):
                pass

    try:
        # o prazo só impede o teste de ficar pendurado: a prova é subir com o portão fechado
        await asyncio.wait_for(subir(), 60)
    except TimeoutError:
        pytest.fail("a subida esperou o Data Dragon")
    finally:
        solta.set()

    assert ordem and ordem[0][1] > 100  # a vez só volta a contar com a lista pronta


async def test_e154_o_retrato_diz_quanto_falta_para_confirmar(
    api: Api, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.infrastructure.config.settings import settings

    monkeypatch.setattr(settings, "DRAFT_CONFIRMATION_TIMEOUT_SECONDS", 120)
    dez = nomes()
    partida = await api.ate_o_draft(dez)

    async def retrato() -> dict:
        return (await api.pedir(f"match/{partida}/draft-session", None, dez[0], metodo="GET")).json()

    assert "confirmationSecondsLeft" not in await retrato()
    await api.jogar(partida)
    assert 110 <= (await retrato())["confirmationSecondsLeft"] <= 120
