"""Aceite e cancelamento (E91, E92, E103, E108, E112, E113, E126)."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import MagicMock

import discord
import pytest

from app.infrastructure.database import session as sessao_do_app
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

    # P24h: a partida começou antes de o clique pegar a trava, então o clique é um voto
    assert cancelar.status_code == 409, cancelar.text
    assert "registrado: 1 de 6" in cancelar.text
    assert await _status(partida) == "in_progress"
    avisos = _eventos(api, "game.started", "game.cancelled", "match.cancelled", "draft.cancelled")
    assert avisos == ["game.started"], avisos
    estados = await consultar("select distinct state from players")
    assert [r["state"] for r in estados] == ["in_game"]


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


async def _formar_sem_aceite(api: Api, monkeypatch: pytest.MonkeyPatch, dez: list[str]) -> int:
    """A formação grava a partida e cai antes de montar o aceite."""
    from app.infrastructure.tasks import matchmaking_orchestrator_task as orquestrador

    async def cai(*_, **__):
        raise ConnectionError("banco piscou depois do commit")

    await api.enfileirar(dez)
    with monkeypatch.context() as falha:
        falha.setattr(orquestrador, "publish_queue_update", cai)
        return await api.formar()


def _entre_a_leitura_e_a_remontagem(monkeypatch: pytest.MonkeyPatch, acao) -> None:
    """Roda `acao` uma vez, depois que a varredura leu a partida e antes de remontar o aceite."""
    from app.application.services.match_session_recovery_service import (
        MatchSessionRecoveryService,
    )

    ler = MatchSessionRecoveryService._load_acceptance_statuses
    feito: list[int] = []

    async def ler_e_agir(self, partida):
        lido = await ler(self, partida)
        if not feito:
            feito.append(1)
            await acao()
        return lido

    monkeypatch.setattr(MatchSessionRecoveryService, "_load_acceptance_statuses", ler_e_agir)


async def test_e167_cancelada_no_meio_da_varredura_nao_volta_a_chamar_para_o_aceite(
    api: Api, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.application.services.match_acceptance_service import get_match_acceptance_service
    from app.infrastructure.cache.state_manager import state_manager
    from tests.integration.test_r2_falhas import _varrer

    dez = nomes()
    partida = await _formar_sem_aceite(api, monkeypatch, dez)

    async def cancela() -> None:
        assert (await _cancelar(api, partida, dez[0])).status_code == 200

    _entre_a_leitura_e_a_remontagem(monkeypatch, cancela)
    await _varrer()

    assert _eventos(api, "match.found", "match.cancelled") == ["match.cancelled"]
    assert not get_match_acceptance_service().is_live(partida)
    assert await state_manager.get_acceptance_state(partida) is None
    # sem aceite montado, o aviso ainda chega aos 10
    aviso = next(dados for evento, dados in api.eventos if evento == "match.cancelled")
    assert sorted(aviso["customSessionIds"]) == sorted(sessao_de(nome) for nome in dez)


async def test_e167_app_reaberto_no_meio_da_varredura_consegue_aceitar(
    api: Api, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.application.services.session_takeover_service import take_over_session
    from tests.integration.test_r2_falhas import _varrer

    dez = nomes()
    partida = await _formar_sem_aceite(api, monkeypatch, dez)
    nova = sessao_de(dez[0])[:-1] + "2"

    async def reabre() -> None:
        assert await take_over_session(dez[0], nova)

    _entre_a_leitura_e_a_remontagem(monkeypatch, reabre)
    await _varrer()

    resposta = await api.aceitar(partida, dez[0], sessao=nova)
    assert resposta.status_code == 200, resposta.text


async def _ligado(portao: asyncio.Event) -> bool:
    return portao.is_set()


async def test_e168_discord_lento_nao_atrasa_o_jogo(
    api: Api, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.application.services.draft_service import get_draft_service
    from app.infrastructure.cache.concurrency import event_bus
    from app.infrastructure.config.settings import settings
    from app.infrastructure.external import BotStatus
    from app.interfaces.discord import event_bridge as ponte
    from app.interfaces.discord import runtime

    chamadas: list[tuple[str, int]] = []
    entrou, solta = asyncio.Event(), asyncio.Event()

    class DiscordLento:
        status = BotStatus.CONNECTED
        is_connected = True

        def set_guild_config(self, _config) -> None:
            pass

        async def cleanup_match_channels(self, _guild, partida):
            entrou.set()
            await solta.wait()
            chamadas.append(("limpou", partida))
            return 0

        async def create_match_channels(self, _guild, partida):
            chamadas.append(("criou", partida))
            return "1", "2"

        async def move_match_players_to_channels(self, *_):
            return {}

    servico = DiscordLento()

    async def obter(*_, **__):
        return servico

    monkeypatch.setattr(runtime, "connected", obter)
    monkeypatch.setattr(ponte, "_BRIDGES_REGISTERED", False)
    monkeypatch.setattr(settings, "DISCORD_GUILD_ID", "1")
    monkeypatch.setattr(
        event_bus, "_subscribers", {k: list(v) for k, v in event_bus._subscribers.items()}
    )
    ponte.register_discord_event_bridges()

    async def abriu(partida: int) -> bool:
        return partida in get_draft_service()._active_timers

    primeira, segunda = nomes(10, "A"), nomes(10, "B")
    await api.enfileirar(primeira)
    partida_a = await api.formar()
    await api.enfileirar(segunda)

    async def segue_o_jogo() -> int:
        assert (await _cancelar(api, partida_a, primeira[0])).status_code == 200
        partida_b = await api.formar()
        for nome in segunda:
            assert (await api.aceitar(partida_b, nome)).status_code == 200
        assert await ate(lambda: abriu(partida_b), 30)
        return partida_b

    try:
        # o Discord está preso no portão; o prazo só impede o teste de ficar pendurado
        partida_b = await asyncio.wait_for(segue_o_jogo(), 90)
        assert await ate(lambda: _ligado(entrou), 30), "o Discord nem foi chamado"

        async def criou_a_segunda() -> bool:
            return ("criou", partida_b) in chamadas

        # a ordem é por partida: a segunda não espera a limpeza presa da primeira (E281)
        assert await ate(criou_a_segunda, 30), chamadas
        assert not solta.is_set() and chamadas == [("criou", partida_b)], chamadas
    except TimeoutError:
        pytest.fail("o jogo esperou o Discord")
    finally:
        solta.set()
    await ponte.stop_discord_event_bridges()
    # o desligamento espera o que já estava na fila
    assert chamadas == [("criou", partida_b), ("limpou", partida_a)]


async def test_e170_draft_retomado_antes_da_primeira_escolha_avisa_os_dez(
    api: Api, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.application.services.draft_persistence_service import DraftPersistenceService
    from app.application.services.draft_service import get_draft_service
    from tests.integration.test_r2_falhas import _varrer

    gravar = DraftPersistenceService._update_pick_ban_data
    caiu: list[int] = []

    async def grava_e_cai(self, partida, dados):
        resultado = await gravar(self, partida, dados)
        if dados.get("phase") == "draft" and not caiu:
            caiu.append(1)
            raise ConnectionError("caiu depois do commit")
        return resultado

    monkeypatch.setattr(DraftPersistenceService, "_update_pick_ban_data", grava_e_cai)
    dez = nomes()
    partida = await _ate_o_decimo_aceite(api, dez)
    assert (await api.aceitar(partida, dez[9])).status_code == 200

    async def falhou() -> bool:
        return bool(caiu)

    assert await ate(falhou)
    await asyncio.sleep(0.2)
    assert _eventos(api, "draft.draft_started") == []

    await _varrer()

    assert partida in get_draft_service()._active_timers
    assert _eventos(api, "draft.draft_started") == ["draft.draft_started"]
    aviso = next(dados for evento, dados in api.eventos if evento == "draft.draft_started")
    assert aviso["version"] == (await api.dados_do_draft(partida))["version"]


class _Guilda:
    """Servidor do Discord de mentira: só o que criar e apagar canal de voz usa."""

    def __init__(self) -> None:
        self.voice_channels: list = []
        self.criados = 0
        self.ao_criar = None

    async def create_voice_channel(self, name, category=None):
        self.criados += 1
        if self.ao_criar:
            acao, self.ao_criar = self.ao_criar, None
            await acao()
        canal = MagicMock(spec=discord.VoiceChannel)
        canal.id, canal.name, canal.members = 100 + self.criados, name, []

        async def apagar(**_):
            self.voice_channels.remove(canal)

        canal.delete = apagar
        self.voice_channels.append(canal)
        return canal

    def get_channel(self, canal_id):
        return next((c for c in self.voice_channels if c.id == canal_id), None)


@pytest.fixture
async def guilda(api: Api, monkeypatch: pytest.MonkeyPatch):
    from app.infrastructure.cache.concurrency import event_bus
    from app.infrastructure.config.settings import settings
    from app.infrastructure.external import BotStatus
    from app.infrastructure.external.discord_service import DiscordService
    from app.interfaces.discord import event_bridge as ponte
    from app.interfaces.discord import runtime

    servidor = _Guilda()
    servico = DiscordService("ficticio", {})
    servico._bot = SimpleNamespace(get_guild=lambda _: servidor)
    servico._status = BotStatus.CONNECTED

    async def obter(*_, **__):
        servidor.conexoes_presas = sessao_do_app.AsyncSessionLocal.kw["bind"].pool.checkedout()
        return servico

    monkeypatch.setattr(runtime, "connected", obter)
    monkeypatch.setattr(ponte, "_BRIDGES_REGISTERED", False)
    monkeypatch.setattr(settings, "DISCORD_GUILD_ID", "1")
    monkeypatch.setattr(
        event_bus, "_subscribers", {k: list(v) for k, v in event_bus._subscribers.items()}
    )
    ponte.register_discord_event_bridges()
    yield servidor
    await ponte.stop_discord_event_bridges()


async def _discord_em_dia() -> None:
    from app.interfaces.discord import event_bridge as ponte

    await asyncio.wait_for(ponte.idle(), 5)


async def _avisar_aceite(partida: int) -> None:
    from app.infrastructure.cache.concurrency import event_bus

    await event_bus.publish("match.all_accepted", {"match_id": partida})
    await _discord_em_dia()


async def test_e294_o_aviso_de_2_horas_nao_mexe_nos_canais(api: Api, guilda: _Guilda) -> None:
    from app.infrastructure.cache.concurrency import event_bus

    partida = await api.ate_o_draft(nomes())
    await _discord_em_dia()
    assert len(guilda.voice_channels) == 2

    await event_bus.publish("game.timeout", {"match_id": partida})
    await _discord_em_dia()

    assert len(guilda.voice_channels) == 2, "a partida segue aberta: ninguém sai da sala"


async def test_e168_aceite_repetido_nao_cria_outro_par_de_canais(api: Api, guilda: _Guilda) -> None:
    partida = await api.ate_o_draft(nomes())
    await _discord_em_dia()

    await _avisar_aceite(partida)

    assert guilda.criados == 2
    assert guilda.conexoes_presas == 0, "esperou o bot com conexão do banco aberta"


async def test_e168_partida_cancelada_antes_nao_ganha_canais(api: Api, guilda: _Guilda) -> None:
    dez = nomes()
    partida = await _ate_o_decimo_aceite(api, dez)
    assert (await _cancelar(api, partida, dez[0])).status_code == 200

    await _avisar_aceite(partida)

    assert guilda.criados == 0


async def test_e168_partida_encerrada_durante_a_criacao_nao_fica_com_canais(
    api: Api, guilda: _Guilda
) -> None:
    async def encerra() -> None:
        # o fim chega sem aviso na fila: só a releitura depois de criar pega
        await consultar("update custom_matches set status = 'cancelled'")

    partida = await _ate_o_decimo_aceite(api, nomes())
    await consultar("update custom_matches set status = 'draft' where id = $1", partida)
    guilda.ao_criar = encerra

    await _avisar_aceite(partida)

    assert guilda.criados == 2
    assert guilda.voice_channels == []
