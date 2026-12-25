"""Comandos do bot e mensagens (E188, E195, E198, E202). O Discord é de mentira."""

import asyncio
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock

import discord
import pytest

from conftest import Api, consultar, nomes

from app.infrastructure.external import discord_service as ds
from app.interfaces.discord import runtime

D_ANA = "100000000000000001"


class _Interacao:
    def __init__(self, discord_id: str = D_ANA) -> None:
        self.user = SimpleNamespace(
            id=int(discord_id), name="usuario", display_avatar=SimpleNamespace(url="http://x")
        )
        self.passos: list[tuple[str, Any]] = []
        self.response = SimpleNamespace(
            defer=self._adiar, send_message=self._responder, is_done=lambda: bool(self.passos)
        )
        self.followup = SimpleNamespace(send=self._depois)

    async def _adiar(self, **extra: Any) -> None:
        self.passos.append(("adiou", extra.get("ephemeral")))

    async def _responder(self, texto: str | None = None, **_: Any) -> None:
        assert not self.passos, "respondeu duas vezes"
        self.passos.append(("respondeu", texto))

    async def _depois(self, texto: str | None = None, **_: Any) -> None:
        assert self.passos and self.passos[0][0] == "adiou", self.passos
        self.passos.append(("respondeu", texto))

    @property
    def resposta(self) -> str:
        textos = [texto for passo, texto in self.passos if passo == "respondeu"]
        assert len(textos) == 1, self.passos
        return textos[0]


def _bot() -> ds.DiscordService:
    servico = ds.DiscordService("ficticio", {})
    servico.set_link_callbacks(
        on_create=runtime._link_create, on_delete=runtime._link_delete, on_get=runtime._link_get
    )
    return servico


async def test_e188_responde_ao_discord_antes_de_perguntar_a_riot(
    api: Api, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.infrastructure.external.riot_api_service import RiotApiService

    perguntou = asyncio.Event()

    async def riot_presa(*_: Any, **__: Any) -> None:
        perguntou.set()
        await asyncio.Event().wait()  # a Riot nunca responde

    monkeypatch.setattr(RiotApiService, "get_account_by_riot_id", riot_presa)
    monkeypatch.setattr(ds, "_RIOT_TIMEOUT", 0.2)
    interacao = _Interacao()

    comando = asyncio.create_task(_bot()._handle_vincular_command(interacao, "Ana#BR1"))
    await asyncio.wait_for(perguntou.wait(), 5)
    assert interacao.passos == [("adiou", True)], "o Discord espera 3 s: adiar vem primeiro"

    await asyncio.wait_for(comando, 5)  # sem resposta da Riot, o pedido é gravado mesmo assim
    assert "Pedido registrado" in interacao.resposta, interacao.resposta


async def test_e195_fila_sai_do_bot_e_status_mostra_a_fila(api: Api) -> None:
    servico = _bot()
    cliente = discord.Client(intents=discord.Intents.none())
    servico._bot = SimpleNamespace(tree=discord.app_commands.CommandTree(cliente))
    servico._setup_commands()

    comandos = {comando.name for comando in servico._bot.tree.get_commands()}
    assert "fila" not in comandos and "status" in comandos, comandos

    servico.on_queue_size = runtime._queue_size
    await api.enfileirar(nomes(3))
    await consultar("update queue_players set is_active = false where summoner_name = $1", nomes(3)[0])
    interacao = _Interacao()
    await servico._handle_status_command(interacao)
    assert interacao.resposta.startswith("📊 2 na fila"), interacao.resposta


class _Texto:
    def __init__(self) -> None:
        self.enviados: list[dict] = []
        self.canal = MagicMock(spec=discord.TextChannel)

        async def enviar(**extra: Any) -> None:
            self.enviados.append(extra)

        self.canal.send = enviar


@pytest.fixture
async def texto(api: Api, monkeypatch: pytest.MonkeyPatch):
    from app.infrastructure.config.settings import settings

    cena = _Texto()
    servico = ds.DiscordService("ficticio", {})
    servico._bot = SimpleNamespace(
        get_guild=lambda _: SimpleNamespace(get_channel=lambda _: cena.canal)
    )
    servico._status = ds.BotStatus.CONNECTED
    monkeypatch.setattr(runtime, "current", lambda: servico)
    monkeypatch.setattr(settings, "DISCORD_GUILD_ID", "1")
    return cena


async def test_e202_canal_por_nome_e_erro_claro(api: Api, texto) -> None:
    from test_r2_admin import _como, _conectar, _lista

    await _lista("Chefe#BR1")
    await _conectar("Chefe#BR1")
    resposta = await _como(
        api, "Chefe#BR1", "POST", "/discord/send-message?channel_id=geral&message=oi"
    )
    assert resposta.status_code == 400, resposta.text
    assert "número" in resposta.text and texto.enviados == []


@pytest.mark.parametrize("embed", ["false", "true"])
async def test_e202_texto_sai_uma_vez_e_sem_marcar_todos(api: Api, texto, embed: str) -> None:
    from test_r2_admin import _como, _conectar, _lista

    await _lista("Chefe#BR1")
    await _conectar("Chefe#BR1")
    resposta = await _como(
        api, "Chefe#BR1", "POST",
        f"/discord/send-message?channel_id={D_ANA}&message=%40everyone+oi&embed={embed}",
    )
    assert resposta.status_code == 200, resposta.text
    (enviado,) = texto.enviados
    vezes = [enviado.get("content"), getattr(enviado.get("embed"), "description", None)]
    assert vezes.count("@everyone oi") == 1, enviado
    marcacoes = enviado["allowed_mentions"]
    assert not (marcacoes.everyone or marcacoes.users or marcacoes.roles), marcacoes
