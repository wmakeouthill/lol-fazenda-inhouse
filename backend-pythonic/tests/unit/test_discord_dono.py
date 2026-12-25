"""
Um só dono do bot (E177, E182, E183, E192, E199, E200, E207).

O bot do Discord é de mentira: cada tentativa segue o roteiro do teste.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from app.domain.exceptions import DiscordError
from app.infrastructure.external import discord_service as ds
from app.infrastructure.external.discord_setup import DiscordSetup
from app.interfaces.discord import runtime


class BotFalso:
    """O que o serviço usa de `commands.Bot`."""

    criados: list[BotFalso] = []
    roteiro: list[str] = []

    def __init__(self, **opcoes):
        self.intents = opcoes.get("intents")
        self.eventos = {}
        self.fechado = asyncio.Event()
        self.sincronias = 0
        self.tree = SimpleNamespace(sync=self._sincronizar)
        self.user = "BotDaCasa#0001"
        self.guilds = []
        self.latency = 0.01
        BotFalso.criados.append(self)

    def event(self, funcao):
        self.eventos[funcao.__name__] = funcao
        return funcao

    async def _sincronizar(self):
        self.sincronias += 1
        return []

    async def start(self, _token):
        passo = BotFalso.roteiro.pop(0) if BotFalso.roteiro else "pronto"
        if passo == "recusa":
            raise ds.discord.LoginFailure("token recusado")
        if passo == "falha":
            raise OSError("sem rede")
        if passo == "pronto":
            await self.eventos["on_ready"]()
        await self.fechado.wait()

    async def close(self):
        self.fechado.set()

    def is_closed(self):
        return self.fechado.is_set()


@pytest.fixture(autouse=True)
def bot_falso(monkeypatch):
    BotFalso.criados, BotFalso.roteiro = [], []
    monkeypatch.setattr(ds.commands, "Bot", BotFalso)
    monkeypatch.setattr(ds.DiscordService, "_setup_commands", lambda self: None)


@pytest.fixture
def config(monkeypatch):
    """A configuração que o dono lê; o teste troca o token à vontade."""
    atual = SimpleNamespace(token="token-um")

    async def ler():
        return DiscordSetup(token=atual.token, guild_id=None, guilds={})

    async def vinculos():
        return []

    monkeypatch.setattr(runtime, "_read_setup", ler)
    monkeypatch.setattr(runtime, "_links_load_all", vinculos)
    return atual


@pytest.fixture(autouse=True)
async def limpar_dono():
    yield
    await runtime.stop()


async def test_e183_token_recusado_nao_repete_ate_trocar(config) -> None:
    BotFalso.roteiro = ["recusa", "pronto"]

    for _ in range(4):
        await runtime.sync()

    assert len(BotFalso.criados) == 1
    assert runtime.current().status == ds.BotStatus.ERROR

    config.token = "token-dois"
    await runtime.sync()

    assert len(BotFalso.criados) == 2
    assert runtime.current().is_connected


async def test_e183_outra_falha_espera_cada_vez_mais(config) -> None:
    BotFalso.roteiro = ["falha"] * 12

    esperas = [await runtime.sync() for _ in range(12)]

    assert esperas[0] < esperas[1] < esperas[2]
    assert esperas[-1] == esperas[-2] == runtime.MAX_DELAY
    assert all(bot.is_closed() for bot in BotFalso.criados)


async def test_e182_prazo_estourado_fecha_o_bot_antigo(monkeypatch) -> None:
    monkeypatch.setattr(ds.DiscordService, "START_TIMEOUT", 0.05)
    BotFalso.roteiro = ["trava", "pronto"]
    servico = ds.DiscordService("token-um")

    with pytest.raises(DiscordError):
        await servico.start()
    assert BotFalso.criados[0].is_closed()
    assert servico.status == ds.BotStatus.ERROR

    await servico.start()

    assert servico.is_connected
    assert [bot.is_closed() for bot in BotFalso.criados] == [True, False]
    await servico.stop()


async def test_e182_marca_de_pronto_nao_vale_para_o_bot_novo(monkeypatch) -> None:
    monkeypatch.setattr(ds.DiscordService, "START_TIMEOUT", 0.05)
    BotFalso.roteiro = ["pronto", "trava"]
    servico = ds.DiscordService("token-um")
    await servico.start()
    await servico.stop()

    with pytest.raises(DiscordError):
        await servico.start()

    assert not servico.is_connected


async def test_e192_queda_e_retomada_mudam_o_estado() -> None:
    servico = ds.DiscordService("token-um")
    await servico.start()
    bot = BotFalso.criados[0]

    await bot.eventos["on_disconnect"]()
    assert not servico.is_connected

    await bot.eventos["on_resumed"]()
    assert servico.is_connected
    await servico.stop()


async def test_e200_comandos_registrados_uma_vez() -> None:
    servico = ds.DiscordService("token-um")
    await servico.start()
    bot = BotFalso.criados[0]

    await bot.eventos["on_ready"]()

    assert bot.sincronias == 1
    await servico.stop()


async def test_e207_nao_pede_leitura_de_mensagem() -> None:
    servico = ds.DiscordService("token-um")
    await servico.start()

    assert not BotFalso.criados[0].intents.message_content
    await servico.stop()


async def test_dono_liga_no_inicio_e_desliga_no_encerramento(config) -> None:
    runtime.start()
    assert (await runtime.connected(5)).is_connected

    await runtime.stop()

    assert BotFalso.criados[0].is_closed()
    assert not runtime.current().is_connected


async def test_e191_token_novo_religa_o_bot(config) -> None:
    await runtime.sync()
    config.token = "token-dois"

    await runtime.sync()

    assert [bot.is_closed() for bot in BotFalso.criados] == [True, False]


async def test_sem_token_o_bot_e_desligado(config) -> None:
    await runtime.sync()
    config.token = None

    await runtime.sync()

    assert BotFalso.criados[0].is_closed()
    assert len(BotFalso.criados) == 1
    assert not runtime.current().is_connected


async def test_dono_vivo_reage_ao_aviso_de_configuracao_nova(config) -> None:
    config.token = None
    runtime.start()
    await runtime.connected(1)
    assert not BotFalso.criados

    config.token = "token-um"
    runtime.wake()

    async with asyncio.timeout(5):
        while not runtime.current().is_connected:
            await asyncio.sleep(0.01)


async def test_e177_vincular_sem_onde_gravar_responde_erro(monkeypatch) -> None:
    respostas: list[str] = []

    async def responder(texto=None, **_):
        respostas.append(texto)

    interacao = SimpleNamespace(
        user=SimpleNamespace(id=1, name="fulano"),
        response=SimpleNamespace(send_message=responder),
    )

    async def verificado(*_):
        return True

    monkeypatch.setattr(ds.DiscordService, "_verify_summoner", verificado)
    servico = ds.DiscordService("token-um")

    await servico._handle_vincular_command(interacao, "Nome#BR1")

    assert len(respostas) == 1 and respostas[0].startswith("❌"), respostas
    assert not servico._links
