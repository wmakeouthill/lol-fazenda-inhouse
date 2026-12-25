"""
Uma só configuração do Discord (E174, E179, E185, E191, E199, E201, E206, E240, E246).

Nomes, tokens e ids daqui são fictícios; nada fala com o Discord.
"""

import asyncio
import importlib
import logging
from types import SimpleNamespace
from typing import Any

from conftest import Api, consultar, sessao_de
from test_r2_admin import _conectar, _gravar, _lista, _valor

from app.domain.exceptions import DiscordError
from app.infrastructure.config.settings import settings
from app.infrastructure.external.discord_service import BotStatus, DiscordService

CHEFE, COMUM = "Chefe#BR1", "Comum#BR1"
SERVIDOR, CANAL, OUTRO_CANAL = "1" * 18, "2" * 18, "3" * 18


async def _como_chefe() -> None:
    await _lista(CHEFE)
    await _conectar(CHEFE)


async def _linha_do_banco(**colunas: Any) -> None:
    valores = {"guild_id": SERVIDOR, "queue_channel_id": None, "bot_token": None, **colunas}
    await consultar(
        "insert into discord_config (guild_id, queue_channel_id, bot_token, is_active)"
        " values ($1, $2, $3, true)",
        valores["guild_id"], valores["queue_channel_id"], valores["bot_token"],
    )


async def _configuracao() -> Any:
    from app.infrastructure.database.session import AsyncSessionLocal
    from app.infrastructure.external.discord_setup import load_discord_setup

    async with AsyncSessionLocal() as session:
        return await load_discord_setup(session)


async def test_e174_consultar_o_status_nao_liga_o_bot(api: Api, monkeypatch) -> None:
    await _gravar("discord_token", "token-ficticio")
    ligacoes: list[None] = []

    async def lento(_self) -> None:
        ligacoes.append(None)
        await asyncio.Event().wait()

    monkeypatch.setattr(DiscordService, "start", lento)

    async with asyncio.timeout(5):
        respostas = await asyncio.gather(
            *(api.http.get(url) for url in ("/discord/status", "/discord/users"))
        )

    assert [r.status_code for r in respostas] == [200, 200], respostas[0].text
    assert not ligacoes


async def test_e179_token_da_tela_liga_a_regra_de_vinculo(api: Api) -> None:
    sem_token = await api.pedir(
        "/queue/join", {"summonerName": CHEFE, "customSessionId": sessao_de(CHEFE)}, CHEFE
    )
    assert sem_token.status_code == 201, sem_token.text

    await _gravar("discord_token", "token-ficticio")

    for url in ("/queue/join", "/queue/join?require_discord=false"):
        resposta = await api.pedir(
            url, {"summonerName": COMUM, "customSessionId": sessao_de(COMUM)}, COMUM
        )
        assert resposta.status_code == 403, f"{url}: {resposta.text}"


async def test_e179_o_token_da_linha_antiga_tambem_vale(api: Api) -> None:
    await _linha_do_banco(bot_token="token-ficticio")

    resposta = await api.entrar(COMUM)

    assert resposta.status_code == 403, resposta.text


async def test_e191_ordem_do_token_ambiente_depois_tela_depois_linha(api: Api, monkeypatch) -> None:
    await _linha_do_banco(bot_token="token-da-linha")
    assert (await _configuracao()).token == "token-da-linha"

    await _gravar("discord_token", "token-da-tela")
    assert (await _configuracao()).token == "token-da-tela"

    monkeypatch.setattr(settings, "DISCORD_BOT_TOKEN", "token-do-ambiente")
    assert (await _configuracao()).token == "token-do-ambiente"


async def test_e185_canal_gravado_pela_tela_vale_para_todos(api: Api) -> None:
    await _linha_do_banco(queue_channel_id=OUTRO_CANAL)
    await _gravar("discord_channel_id", CANAL)

    lido = await _configuracao()

    assert lido.guild_id == SERVIDOR
    assert lido.guilds[SERVIDOR].lobby_voice_channel_id == CANAL


async def test_e185_so_a_tela_cadastrada(api: Api) -> None:
    await _gravar("discord_guild_id", SERVIDOR)
    await _gravar("discord_channel_id", CANAL)

    lido = await _configuracao()

    assert lido.guild_id == SERVIDOR
    assert lido.guilds[SERVIDOR].lobby_voice_channel_id == CANAL


async def test_e191_put_nao_copia_o_token_do_ambiente(api: Api, monkeypatch) -> None:
    await _como_chefe()
    monkeypatch.setattr(settings, "DISCORD_BOT_TOKEN", "token-do-ambiente")

    for canal in (CANAL, OUTRO_CANAL):  # cria e depois atualiza
        resposta = await api.pedir(
            f"/discord/config?server_id={SERVIDOR}&queue_channel_id={canal}",
            nome=CHEFE, metodo="PUT",
        )
        assert resposta.status_code == 200, resposta.text

    linhas = await consultar("select bot_token from discord_config")
    assert [linha["bot_token"] for linha in linhas] == [None]


async def test_e246_e_e240_canal_e_servidor_invalidos_sao_recusados(api: Api) -> None:
    await _como_chefe()

    for corpo in (
        {"channelId": "2" * 2100, "guildId": SERVIDOR},
        {"channelId": "canal-geral", "guildId": SERVIDOR},
        {"channelId": CANAL, "guildId": "meu servidor"},
    ):
        resposta = await api.pedir("/config/discord-channel", corpo, CHEFE)
        assert resposta.status_code == 400, f"{str(corpo)[:60]}: {resposta.status_code}"

    assert await _valor("discord_channel_id") is None
    assert await _valor("discord_guild_id") is None


async def test_e240_canal_que_o_bot_nao_acha_e_recusado(api: Api, monkeypatch) -> None:
    from app.interfaces.discord import runtime

    await _como_chefe()
    servico = SimpleNamespace(
        is_connected=True,
        has_voice_channel=lambda servidor, canal: (servidor, canal) == (SERVIDOR, CANAL),
    )
    monkeypatch.setattr(runtime, "current", lambda: servico)

    errado = await api.pedir(
        "/config/discord-channel", {"channelId": OUTRO_CANAL, "guildId": SERVIDOR}, CHEFE
    )
    certo = await api.pedir(
        "/config/discord-channel", {"channelId": CANAL, "guildId": SERVIDOR}, CHEFE
    )

    assert errado.status_code == 400, errado.text
    assert certo.status_code == 200, certo.text
    assert await _valor("discord_channel_id") == CANAL


async def test_e240_token_recusado_pelo_discord_nao_e_gravado(api: Api, monkeypatch) -> None:
    # o pacote expõe o APIRouter com o nome do módulo: o remendo vai no módulo
    config_router = importlib.import_module("app.interfaces.api.v1.config_router")

    await _como_chefe()
    await _gravar("discord_token", "token-que-funciona")

    async def recusado(token: str) -> bool:
        return token == "token-errado"

    monkeypatch.setattr(config_router, "token_is_rejected", recusado)

    resposta = await api.pedir("/config/discord-token", {"token": "token-errado"}, CHEFE)

    assert resposta.status_code == 400, resposta.text
    assert await _valor("discord_token") == "token-que-funciona"


async def test_e240_aviso_quando_o_ambiente_manda_mais(api: Api, monkeypatch) -> None:
    # o pacote expõe o APIRouter com o nome do módulo: o remendo vai no módulo
    config_router = importlib.import_module("app.interfaces.api.v1.config_router")

    await _como_chefe()
    monkeypatch.setattr(settings, "DISCORD_BOT_TOKEN", "token-do-ambiente")

    async def aceito(_token: str) -> bool:
        return False

    monkeypatch.setattr(config_router, "token_is_rejected", aceito)

    resposta = await api.pedir("/config/discord-token", {"token": "token-da-tela"}, CHEFE)

    assert resposta.status_code == 200, resposta.text
    assert "ambiente" in resposta.json()["message"]


async def test_e240_aviso_de_ambiente_so_quando_ele_manda_mesmo(api: Api, monkeypatch) -> None:
    await _como_chefe()
    monkeypatch.setattr(settings, "DISCORD_GUILD_ID", SERVIDOR)
    monkeypatch.setattr(settings, "DISCORD_QUEUE_CHANNEL_ID", "")
    corpo = {"channelId": CANAL, "guildId": SERVIDOR}

    vale = await api.pedir("/config/discord-channel", corpo, CHEFE)
    assert "ambiente" not in vale.json()["message"], vale.text

    monkeypatch.setattr(settings, "DISCORD_QUEUE_CHANNEL_ID", OUTRO_CANAL)
    perde = await api.pedir("/config/discord-channel", corpo, CHEFE)
    assert "ambiente" in perde.json()["message"], perde.text


class _Ligado:
    """Serviço conectado de mentira, como a rota o enxerga."""

    status = BotStatus.CONNECTED
    is_connected = True

    async def get_bot_info(self) -> dict:
        return {"status": "connected", "username": "BotDaCasa#0001"}


async def test_e201_status_por_grpc_diz_o_nome_do_bot(api: Api, monkeypatch) -> None:
    from app.interfaces.discord import runtime
    from app.interfaces.grpc.generated.lol_fazenda.gateway.v1 import discord_pb2
    from app.interfaces.grpc.servicers.discord_servicer import DiscordServicer

    monkeypatch.setattr(runtime, "current", lambda: _Ligado())

    resposta = await DiscordServicer().GetStatus(discord_pb2.GetDiscordStatusRequest(), None)

    assert (resposta.ready, resposta.bot_name) == (True, "BotDaCasa#0001")


async def test_e206_bot_com_erro_aparece_como_erro(api: Api, monkeypatch) -> None:
    from app.interfaces.discord import runtime

    await _gravar("discord_token", "token-ficticio")
    monkeypatch.setattr(
        runtime, "current",
        lambda: SimpleNamespace(status=BotStatus.ERROR, is_connected=False),
    )

    resposta = await api.http.get("/discord/status")

    assert resposta.json()["status"] == "error", resposta.text


async def test_e206_lobby_errado_deixa_aviso(api: Api, monkeypatch, caplog) -> None:
    from app.interfaces.discord import runtime

    await _gravar("discord_guild_id", SERVIDOR)
    await _gravar("discord_channel_id", CANAL)  # um lobby que o bot não acha

    async def sem_canal(_servidor: str) -> list:
        raise DiscordError("Canal de voz 999 não encontrado")

    servico = SimpleNamespace(
        status=BotStatus.CONNECTED, is_connected=True, get_lobby_members=sem_canal
    )
    monkeypatch.setattr(runtime, "current", lambda: servico)

    with caplog.at_level(logging.WARNING):
        resposta = await api.http.get("/discord/users")

    assert resposta.status_code == 200, resposta.text
    assert "Canal de voz 999" in caplog.text


async def test_e199_o_servidor_liga_o_dono_e_o_desliga_ao_encerrar(api: Api, monkeypatch) -> None:
    from app import main
    from app.application.services.match_session_recovery_service import (
        MatchSessionRecoveryService,
    )
    from app.interfaces.discord import runtime
    from app.interfaces.grpc import server
    from app.interfaces.grpc.event_emitter import grpc_event_emitter

    ordem: list[str] = []

    async def nada(*_: Any) -> list:
        return []

    async def trava() -> Any:
        return SimpleNamespace(close=nada)

    async def parar_bot() -> None:
        ordem.append("bot desligado")

    monkeypatch.setattr(main, "acquire_single_instance_lock", trava)
    monkeypatch.setattr(main, "register_realtime_event_bridges", lambda: None)
    monkeypatch.setattr(main, "register_discord_event_bridges", lambda: None)
    monkeypatch.setattr(grpc_event_emitter, "subscribe_to_event_bus", lambda: None)
    monkeypatch.setattr(MatchSessionRecoveryService, "restore_accepting_matches", nada)
    monkeypatch.setattr(MatchSessionRecoveryService, "restore_draft_matches", nada)
    monkeypatch.setattr(
        "app.application.services.match_monitoring_recovery_service."
        "MatchMonitoringRecoveryService.restore_in_progress_matches",
        nada,
    )
    monkeypatch.setattr(server, "start_grpc_server", nada)
    monkeypatch.setattr(server, "stop_grpc_server", nada)
    monkeypatch.setattr(
        main,
        "get_task_manager",
        lambda: SimpleNamespace(
            get_task=lambda _: None, register=lambda _: None, start_all=nada, stop_all=nada
        ),
    )
    monkeypatch.setattr(runtime, "start", lambda: ordem.append("bot ligado"))
    monkeypatch.setattr(runtime, "stop", parar_bot)

    async with main.lifespan(main.create_app()):
        assert ordem == ["bot ligado"]

    assert ordem == ["bot ligado", "bot desligado"]
