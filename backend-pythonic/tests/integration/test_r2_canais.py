"""
Canais da partida e conciliação (E175, E184, E186, E193, E194, E205, E243, E281).
O servidor do Discord é de mentira; o serviço, a ponte e o banco são os de verdade.
"""

import asyncio
from types import SimpleNamespace
from unittest.mock import MagicMock

import discord
import pytest

from conftest import Api, ate, consultar, nomes

from app.application.services.discord_link_service import save_link
from app.infrastructure.external import discord_service as ds

LOBBY = 900


def _id(numero: int) -> str:
    return str(100000000000000000 + numero)


def _recusa() -> discord.Forbidden:
    return discord.Forbidden(SimpleNamespace(status=403, reason="Forbidden"), "Missing Permissions")


class _Membro:
    def __init__(self, guilda: "_Guilda", discord_id: str, canal) -> None:
        self.guilda, self.id, self.display_name = guilda, int(discord_id), discord_id
        self.voice = SimpleNamespace(channel=canal)
        self.status = discord.Status.online
        self.portao: asyncio.Event | None = None

    async def move_to(self, canal) -> None:
        self.guilda.pedidos.append((str(self.id), canal and canal.name))
        if canal is None:  # no Discord isto derruba a pessoa da voz
            self.voice = None
            return
        if self.guilda.sem_permissao:
            raise _recusa()
        if self.portao:
            await self.portao.wait()
        if self.voice:
            self.voice.channel.members.remove(self)
        self.voice = SimpleNamespace(channel=canal)
        canal.members.append(self)


class _Guilda:
    def __init__(self) -> None:
        self.voice_channels: list = []
        self.membros: dict[int, _Membro] = {}
        self.pedidos: list[tuple[str, str]] = []
        self.sem_permissao = False
        self.falhas_ao_criar: list[int] = []  # qual criação falha (1 = a primeira)
        self.falhas_ao_apagar = 0
        self.criados = 0
        self.lobby = self._canal(LOBBY, "Lobby")

    def _canal(self, canal_id: int, nome: str):
        canal = MagicMock(spec=discord.VoiceChannel)
        canal.id, canal.name, canal.members = canal_id, nome, []

        async def apagar(**_):
            if self.falhas_ao_apagar:
                self.falhas_ao_apagar -= 1
                raise _recusa()
            for membro in list(canal.members):
                membro.voice = None
            self.voice_channels.remove(canal)

        canal.delete = apagar
        self.voice_channels.append(canal)
        return canal

    async def create_voice_channel(self, name, category=None):
        self.criados += 1
        if self.sem_permissao or self.criados in self.falhas_ao_criar:
            raise _recusa()
        return self._canal(1000 + self.criados, name)

    def get_channel(self, canal_id):
        return next((c for c in self.voice_channels if c.id == canal_id), None)

    def get_member(self, membro_id):
        return self.membros.get(membro_id)

    def entrar(self, discord_id: str) -> _Membro:
        membro = _Membro(self, discord_id, self.lobby)
        self.lobby.members.append(membro)
        self.membros[membro.id] = membro
        return membro

    def onde(self, discord_id: str) -> str | None:
        voz = self.membros[int(discord_id)].voice
        return voz.channel.name if voz else None

    def da_partida(self, partida: int) -> list[str]:
        return sorted(c.name for c in self.voice_channels if c.name.endswith(f"#{partida}"))


def _servico(guilda: _Guilda) -> ds.DiscordService:
    servico = ds.DiscordService("ficticio", {"1": ds.DiscordConfig("1", str(LOBBY))})
    servico._bot = SimpleNamespace(
        get_guild=lambda _: guilda, user="RoboDeTeste", guilds=[], latency=0.0
    )
    servico._status = ds.BotStatus.CONNECTED
    return servico


@pytest.fixture
async def discord_de_mentira(api: Api, monkeypatch: pytest.MonkeyPatch):
    from app.infrastructure.cache.concurrency import event_bus
    from app.infrastructure.config.settings import settings
    from app.interfaces.discord import event_bridge as ponte
    from app.interfaces.discord import runtime

    guilda = _Guilda()
    cena = SimpleNamespace(guilda=guilda, servico=_servico(guilda))

    async def obter(*_, **__):
        return cena.servico

    monkeypatch.setattr(runtime, "connected", obter)
    monkeypatch.setattr(runtime, "current", lambda: cena.servico)
    monkeypatch.setattr(ponte, "_BRIDGES_REGISTERED", False)
    monkeypatch.setattr(settings, "DISCORD_GUILD_ID", "1")
    monkeypatch.setattr(
        event_bus, "_subscribers", {k: list(v) for k, v in event_bus._subscribers.items()}
    )
    ponte.register_discord_event_bridges()
    yield cena
    await ponte.stop_discord_event_bridges(1)


async def _em_dia() -> None:
    from app.interfaces.discord import event_bridge as ponte

    await asyncio.wait_for(ponte.idle(), 10)


async def _vincular(guilda: _Guilda, jogadores: list[str], base: int = 0) -> list[str]:
    """Vínculo confirmado e a pessoa no canal de lobby."""
    from app.infrastructure.database import session as sessao
    from app.infrastructure.repositories import SQLAlchemyDiscordLolLinkRepository

    ids = [_id(base + i) for i in range(len(jogadores))]
    async with sessao.AsyncSessionLocal() as s:
        repo = SQLAlchemyDiscordLolLinkRepository(s)
        for discord_id, jogador in zip(ids, jogadores, strict=True):
            await save_link(repo, discord_id, "usuario", jogador, confirmed=True)
        await s.commit()
    for discord_id in ids:
        guilda.entrar(discord_id)
    return ids


async def _partida(api: Api, cena, jogadores: list[str], base: int = 0) -> tuple[int, list[str]]:
    """Partida no draft, com os 10 vinculados. O aceite já passou pela ponte."""
    ids = await _vincular(cena.guilda, jogadores, base)
    partida = await api.ate_o_draft(jogadores)
    return partida, ids


def _canais(partida: int) -> list[str]:
    return sorted([f"🔵 Time Azul #{partida}", f"🔴 Time Vermelho #{partida}"])


async def _status(partida: int, status: str) -> None:
    await consultar("update custom_matches set status = $1 where id = $2", status, partida)


async def test_e175_um_id_ruim_nao_para_os_outros(api: Api, discord_de_mentira) -> None:
    guilda, servico = discord_de_mentira.guilda, discord_de_mentira.servico
    bom = guilda.entrar(_id(1))
    await servico.create_match_channels("1", 7)

    resultado = await servico.move_match_players_to_channels("1", 7, ["nao-e-numero"], [_id(1)])

    assert resultado == {"nao-e-numero": False, _id(1): True}
    assert bom.voice.channel.name == "🔴 Time Vermelho #7"
    online = await servico.get_members_online_status("1", ["x²", _id(1)])
    assert online == {"x²": False, _id(1): True}
    with pytest.raises(ds.DiscordError):
        await servico.move_to_lobby("1", "nao-e-numero")


async def test_e194_falha_no_segundo_canal_nao_deixa_o_primeiro(api: Api, discord_de_mentira):
    guilda, servico = discord_de_mentira.guilda, discord_de_mentira.servico
    guilda.falhas_ao_criar = [2]

    with pytest.raises(ds.DiscordError):
        await servico.create_match_channels("1", 7)

    assert guilda.da_partida(7) == []


async def test_e205_canal_apagado_a_mao_nao_derruba_da_voz(api: Api, discord_de_mentira):
    guilda, servico = discord_de_mentira.guilda, discord_de_mentira.servico
    membro = guilda.entrar(_id(1))
    azul, _ = await servico.create_match_channels("1", 7)
    guilda.voice_channels.remove(guilda.get_channel(int(azul)))

    resultado = await servico.move_match_players_to_channels("1", 7, [_id(1)], [])

    assert resultado == {_id(1): False}
    assert membro.voice.channel is guilda.lobby and guilda.pedidos == []


async def test_e184_partida_que_acabou_com_o_bot_fora_e_limpa_ao_voltar(
    api: Api, discord_de_mentira
) -> None:
    from app.interfaces.discord import event_bridge as ponte

    cena = discord_de_mentira
    partida, ids = await _partida(api, cena, nomes())
    await _em_dia()
    assert cena.guilda.da_partida(partida) == _canais(partida)

    await _status(partida, "completed")  # acabou sem aviso: o bot estava fora
    cena.servico = _servico(cena.guilda)  # religou, sem memória dos canais
    await ponte.reconcile_match_channels()
    await _em_dia()

    assert cena.guilda.da_partida(partida) == []
    assert {cena.guilda.onde(i) for i in ids} == {"Lobby"}


async def test_e184_recusa_ao_apagar_e_tentada_de_novo(api: Api, discord_de_mentira) -> None:
    from app.interfaces.discord import event_bridge as ponte

    cena = discord_de_mentira
    partida, _ = await _partida(api, cena, nomes())
    await _em_dia()
    cena.guilda.falhas_ao_apagar = 1
    await _status(partida, "completed")

    await ponte.reconcile_match_channels()
    await _em_dia()
    assert len(cena.guilda.da_partida(partida)) == 1
    assert partida in cena.servico.match_ids_with_channels("1")

    await ponte.reconcile_match_channels()
    await _em_dia()
    assert cena.guilda.da_partida(partida) == []


async def test_e184_sem_lobby_o_canal_com_gente_fica(api: Api, discord_de_mentira) -> None:
    cena = discord_de_mentira
    guilda, servico = cena.guilda, cena.servico
    membro = guilda.entrar(_id(1))
    await servico.create_match_channels("1", 7)
    await servico.move_match_players_to_channels("1", 7, [_id(1)], [])
    servico.set_guild_configs({"1": ds.DiscordConfig("1")})

    await servico.cleanup_match_channels("1", 7)

    assert membro.voice.channel.name == "🔵 Time Azul #7"
    assert guilda.da_partida(7) == ["🔵 Time Azul #7"]


async def test_e193_aceite_com_o_bot_fora_ganha_canais_quando_ele_volta(
    api: Api, discord_de_mentira
) -> None:
    from app.interfaces.discord import event_bridge as ponte

    cena = discord_de_mentira
    de_pe = cena.servico
    cena.servico = ds.get_null_discord_service()  # bot fora no aceite
    partida, ids = await _partida(api, cena, nomes())
    await _em_dia()
    assert cena.guilda.da_partida(partida) == []

    cena.servico = de_pe
    await ponte.reconcile_match_channels()
    await ponte.reconcile_match_channels()  # repetível
    await _em_dia()

    assert cena.guilda.da_partida(partida) == _canais(partida)
    assert cena.guilda.criados == 2
    assert sorted(cena.guilda.onde(i)[0] for i in ids) == ["🔴"] * 5 + ["🔵"] * 5
    assert len(cena.guilda.pedidos) == 10


async def test_e193_partida_em_jogo_nao_e_mexida(api: Api, discord_de_mentira) -> None:
    """Depois do tempo máximo os canais saem e a partida segue em jogo: não recriar."""
    from app.interfaces.discord import event_bridge as ponte

    cena = discord_de_mentira
    partida, _ = await _partida(api, cena, nomes())
    await _em_dia()
    await _status(partida, "in_progress")
    await cena.servico.cleanup_match_channels("1", partida)

    await ponte.reconcile_match_channels()
    await _em_dia()

    assert cena.guilda.da_partida(partida) == []


async def test_e281_cancelar_para_os_movimentos_e_outra_partida_nao_espera(
    api: Api, discord_de_mentira
) -> None:
    from app.infrastructure.cache.concurrency import event_bus

    cena = discord_de_mentira
    primeira, segunda = nomes(10, "A"), nomes(10, "B")
    ids_a = await _vincular(cena.guilda, primeira)
    portao = asyncio.Event()
    for discord_id in ids_a[3:]:  # três vão na hora, sete ficam presos
        cena.guilda.membros[int(discord_id)].portao = portao
    partida_a = await api.ate_o_draft(primeira)

    async def pediu_os_dez() -> bool:
        return len(cena.guilda.pedidos) == 10

    assert await ate(pediu_os_dez, 10), "os 10 não foram pedidos em paralelo"

    partida_b, ids_b = await _partida(api, cena, segunda, 50)

    async def segunda_foi() -> bool:
        return all((cena.guilda.onde(i) or "").endswith(f"#{partida_b}") for i in ids_b)

    assert await ate(segunda_foi, 10), "a segunda partida esperou a primeira"

    await _status(partida_a, "cancelled")
    await event_bus.publish("game.cancelled", {"match_id": partida_a})
    await asyncio.wait_for(_limpou(cena, partida_a), 10)
    portao.set()  # o que ainda estivesse pendurado andaria agora
    await _em_dia()

    assert {cena.guilda.onde(i) for i in ids_a} == {"Lobby"}
    voltas = [p for p in cena.guilda.pedidos if p == (p[0], "Lobby")]
    assert sorted(p[0] for p in voltas) == sorted(ids_a[:3]), "só quem foi movido volta"


async def _limpou(cena, partida: int) -> None:
    while cena.guilda.da_partida(partida):
        await asyncio.sleep(0.05)


async def test_e186_move_to_teams_usa_os_canais_da_partida(api: Api, discord_de_mentira) -> None:
    from test_r2_admin import _como, _conectar, _lista

    cena = discord_de_mentira
    partida, ids = await _partida(api, cena, nomes())
    await _em_dia()
    for discord_id in ids:
        await cena.guilda.membros[int(discord_id)].move_to(cena.guilda.lobby)
    await _lista("Chefe#BR1")
    await _conectar("Chefe#BR1")

    resposta = await _como(api, "Chefe#BR1", "POST", f"/discord/move-to-teams?match_id={partida}")

    assert resposta.status_code == 200, resposta.text
    assert list(resposta.json()["results"].values()) == [True] * 10
    assert sorted(cena.guilda.onde(i)[0] for i in ids) == ["🔴"] * 5 + ["🔵"] * 5

    for membro in cena.guilda.membros.values():
        membro.voice = None  # ninguém na voz
    vazio = await _como(api, "Chefe#BR1", "POST", f"/discord/move-to-teams?match_id={partida}")
    assert vazio.status_code == 409, vazio.text
    assert "Ninguém foi movido" in vazio.text

    await _status(partida, "completed")
    acabada = await _como(api, "Chefe#BR1", "POST", f"/discord/move-to-teams?match_id={partida}")
    assert acabada.status_code == 409, acabada.text


async def test_e243_falta_de_permissao_aparece_no_status(api: Api, discord_de_mentira) -> None:
    cena = discord_de_mentira
    await consultar(
        "insert into settings (settings_key, value) values ('discord_token', 'ficticio') "
        "on conflict (settings_key) do update set value = excluded.value"
    )
    cena.guilda.sem_permissao = True
    with pytest.raises(ds.DiscordError):
        await cena.servico.create_match_channels("1", 7)

    status = (await api.http.get("/discord/status")).json()
    assert "sem permissão" in status["problem"], status

    cena.guilda.sem_permissao = False
    await cena.servico.create_match_channels("1", 7)
    assert (await api.http.get("/discord/status")).json()["problem"] is None
