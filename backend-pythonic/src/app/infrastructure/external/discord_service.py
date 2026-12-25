"""
Discord Service - Integração com Discord via discord.py.

Funcionalidades:
- Bot Discord para gerenciar partidas
- Monitoramento de canais de voz
- Slash commands (/fila, /vincular, /status)
- Mover jogadores para canais de time
- Vinculação Discord ↔ LoL account

Segue Clean Architecture e padrões Python 3.12+.
"""

import asyncio
import logging
import re
from dataclasses import dataclass, field
from enum import Enum
from typing import Callable, Any, cast

try:
    import discord
    from discord import app_commands
    from discord.ext import commands
    DISCORD_AVAILABLE = True
except ImportError:
    DISCORD_AVAILABLE = False
    discord = cast(Any, None)
    app_commands = cast(Any, None)
    commands = cast(Any, None)

from app.domain.exceptions import DiscordError, DiscordLinkRefused
from app.domain.names import parse_riot_id
from app.infrastructure.external.riot_api_service import get_riot_api_service

logger = logging.getLogger(__name__)

_RIOT_TIMEOUT = 5.0  # conferir a conta é um extra; o pedido não espera a Riot (E188)

_UNDO_SECONDS = 5.0  # desfazer um mute pela metade não prende a trava da partida (E319)
_TEAM_CHANNELS = ("🔵 Time Azul #", "🔴 Time Vermelho #")  # azul, vermelho
_CHANNEL_NAME = re.compile(r"^(?:🔵 Time Azul|🔴 Time Vermelho) #(\d+)$")


def _member(guild: Any, user_id: str) -> Any | None:
    """None para quem não está na guilda ou para um id que não é número (E175)."""
    return guild.get_member(int(user_id)) if str(user_id).isdecimal() else None

BOT_NOT_CONNECTED = "Bot não está conectado"


# ============================================================================
# DATACLASSES
# ============================================================================

@dataclass(frozen=True, slots=True)
class DiscordUser:
    """Usuário do Discord."""
    id: str
    username: str
    display_name: str
    avatar_url: str | None = None
    discriminator: str = "0"


@dataclass(frozen=True, slots=True)
class VoiceChannelInfo:
    """Informações de um canal de voz."""
    id: str
    name: str
    guild_id: str
    member_count: int
    members: list[DiscordUser] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class GuildInfo:
    """Informações de um servidor Discord."""
    id: str
    name: str
    icon_url: str | None = None
    member_count: int = 0


@dataclass(slots=True)
class DiscordConfig:
    """Configuração do bot para um servidor."""
    guild_id: str
    lobby_voice_channel_id: str | None = None
    admin_role_id: str | None = None


@dataclass(slots=True)
class DiscordLolLink:
    """Vinculação entre conta Discord e conta LoL."""
    discord_id: str
    summoner_name: str
    verified: bool = False


class BotStatus(str, Enum):
    """Status do bot Discord."""
    DISCONNECTED = "disconnected"
    CONNECTING = "connecting"
    CONNECTED = "connected"
    ERROR = "error"


# ============================================================================
# DISCORD SERVICE
# ============================================================================

class DiscordService:
    """
    Serviço de integração com Discord.
    
    Gerencia o bot Discord para:
    - Monitorar canais de voz
    - Executar slash commands
    - Mover jogadores entre canais
    - Vincular contas Discord ↔ LoL
    """
    
    START_TIMEOUT = 30.0

    def __init__(
        self,
        bot_token: str,
        guild_configs: dict[str, DiscordConfig] | None = None
    ):
        if not DISCORD_AVAILABLE:
            raise DiscordError("discord.py não está instalado. Execute: pip install discord.py")
        
        self.token = bot_token
        self.token_rejected = False  # o Discord recusou: só um token novo tenta de novo (E183)
        self._commands_synced = False
        self._guild_configs = guild_configs or {}
        self._status = BotStatus.DISCONNECTED
        self._bot: Any | None = None
        self._bot_task: asyncio.Task | None = None
        self._lock = asyncio.Lock()
        self._ready_event = asyncio.Event()

        # Rastreia canais temporários por partida: match_id -> (blue_channel_id, red_channel_id)
        self._match_channels: dict[int, tuple[str, str]] = {}
        self._problems: dict[str, str] = {}  # o que o Discord está recusando (E243)

        # Callbacks para eventos customizados
        self.on_queue_size: Callable[[], Any] | None = None  # quantos estão na fila
        
        # Callbacks para persistência no banco de dados
        self._on_link_create_callback: Callable[[str, str, str, bool], Any] | None = None  # discord_id, discord_username, summoner_name, verified
        self._on_link_delete_callback: Callable[[str], Any] | None = None  # discord_id
        self._on_link_get_callback: Callable[[str], Any] | None = None  # discord_id -> link ou None

    def _require_bot(self) -> Any:
        """Retorna bot configurado ou lança erro."""
        if not self._bot:
            raise DiscordError("Bot não inicializado")
        return self._bot
    
    # ------------------------------------------------------------------------
    # LIFECYCLE
    # ------------------------------------------------------------------------
    
    async def start(self) -> None:
        """Liga o bot. Se não der, fecha o que abriu e diz por quê."""
        async with self._lock:
            if self._bot_task and not self._bot_task.done() and self._ready_event.is_set():
                return  # caiu depois de pronto: a biblioteca religa sozinha

            await self._close_bot()
            self._status = BotStatus.CONNECTING
            try:
                # presences e members são "Privileged Gateway Intents": sem ligá-los no
                # Developer Portal o bot não conecta (o Discord recusa a ligação).
                intents = discord.Intents.default()
                intents.voice_states = True
                intents.guilds = True
                intents.members = True
                intents.presences = True

                self._bot = commands.Bot(command_prefix="!", intents=intents, help_command=None)
                self._setup_events()
                self._setup_commands()
                self._bot_task = asyncio.create_task(self._run_bot())

                ready = asyncio.create_task(self._ready_event.wait())
                try:
                    await asyncio.wait(
                        {ready, self._bot_task},
                        timeout=self.START_TIMEOUT,
                        return_when=asyncio.FIRST_COMPLETED,
                    )
                finally:
                    ready.cancel()

                if self._ready_event.is_set():
                    self._status = BotStatus.CONNECTED
                    logger.info("Bot Discord conectado com sucesso")
                    return
                if not self._bot_task.done():
                    raise DiscordError("Timeout ao conectar bot Discord")
                error = self._bot_task.exception()
                if isinstance(error, discord.LoginFailure):
                    self.token_rejected = True
                    raise DiscordError("O Discord recusou o token do bot")
                raise DiscordError(f"Erro ao iniciar bot Discord: {error}")
            except BaseException as error:
                # inclui o cancelamento (servidor encerrando): nenhum bot fica aberto (E182)
                await self._close_bot()
                self._status = BotStatus.ERROR
                if not isinstance(error, Exception):
                    raise
                logger.error("Erro ao iniciar bot Discord: %s", error)
                if isinstance(error, DiscordError):
                    raise
                raise DiscordError(f"Erro ao iniciar bot: {error}") from error

    async def stop(self) -> None:
        """Para o bot Discord."""
        async with self._lock:
            await self._close_bot()
            self._status = BotStatus.DISCONNECTED
            logger.info("Bot Discord desconectado")

    async def _close_bot(self) -> None:
        task, self._bot_task = self._bot_task, None
        if self._bot and not self._bot.is_closed():
            await self._bot.close()
        if task:
            task.cancel()
            await asyncio.wait({task})
            if not task.cancelled():
                task.exception()  # já registrado em _run_bot
        self._ready_event.clear()

    async def _run_bot(self) -> None:
        """Executa o bot (bloqueante)."""
        try:
            bot = self._require_bot()
            await bot.start(self.token)
        except Exception:
            logger.exception("Bot Discord encerrou com erro")
            self._status = BotStatus.ERROR
            raise
    
    # ------------------------------------------------------------------------
    # EVENT SETUP
    # ------------------------------------------------------------------------
    
    def _setup_events(self) -> None:
        """Configura event handlers do bot."""
        bot = self._require_bot()

        @bot.event
        async def on_ready():
            await self._handle_ready()

        @bot.event
        async def on_disconnect():
            if self._status == BotStatus.CONNECTED:
                self._status = BotStatus.DISCONNECTED

        @bot.event
        async def on_resumed():
            self._status = BotStatus.CONNECTED

    async def _handle_ready(self) -> None:
        """Handler para evento on_ready."""
        bot = self._require_bot()
        logger.info(f"Bot logado como {bot.user}")
        if not self._commands_synced:  # on_ready repete a cada religação (E200)
            try:
                synced = await bot.tree.sync()
                self._commands_synced = True
                logger.info(f"Sincronizados {len(synced)} slash commands")
            except Exception as e:
                logger.error(f"Erro ao sincronizar commands: {e}")
        self._status = BotStatus.CONNECTED
        self._ready_event.set()

    def _setup_commands(self) -> None:
        """Registra slash commands."""
        bot = self._require_bot()

        @bot.tree.command(name="vincular", description="Vincular conta LoL")
        @app_commands.describe(summoner="Nome de invocador (ex: Faker#BR1)")
        async def vincular_command(interaction: Any, summoner: str):
            await self._handle_vincular_command(interaction, summoner)
        
        @bot.tree.command(name="status", description="Ver status da fila")
        async def status_command(interaction: Any):
            await self._handle_status_command(interaction)
        
        @bot.tree.command(name="desvincular", description="Remover vínculo com conta LoL")
        async def desvincular_command(interaction: Any):
            await self._handle_desvincular_command(interaction)
        
        @bot.tree.command(name="perfil", description="Ver seu perfil")
        async def perfil_command(interaction: Any):
            await self._handle_perfil_command(interaction)
        
        @bot.tree.command(name="alterar", description="Alterar conta LoL vinculada")
        @app_commands.describe(summoner="Novo nome de invocador (ex: Faker#BR1)")
        async def alterar_command(interaction: Any, summoner: str):
            await self._handle_alterar_command(interaction, summoner)

    # ------------------------------------------------------------------------
    # SLASH COMMAND HANDLERS
    # ------------------------------------------------------------------------

    async def _handle_vincular_command(self, interaction: Any, summoner: str) -> None:
        """Handler para /vincular - pede o vínculo; quem confirma é o app (D2)."""
        await interaction.response.defer(ephemeral=True)  # o Discord só espera 3 s (E188)
        await self._request_link(interaction, summoner, replace=False)

    async def _handle_status_command(self, interaction: Any) -> None:
        """Handler para /status - quantos estão na fila."""
        try:
            if not self.on_queue_size:
                raise DiscordError("sem onde ler a fila")
            size = await self.on_queue_size()
        except Exception as exc:
            logger.error("Erro ao ler a fila: %s", exc)
            await self._reply(interaction, "❌ Erro ao consultar a fila. Tente novamente.")
            return
        await self._reply(interaction, f"📊 {size} na fila. A entrada é pelo app.")

    async def _handle_desvincular_command(self, interaction: Any) -> None:
        """Handler para /desvincular - remover vínculo."""
        discord_id = str(interaction.user.id)
        link = await self._read_link(interaction, discord_id)
        if not link:
            return

        try:
            if not self._on_link_delete_callback:
                raise DiscordError("sem onde apagar o vínculo")
            await self._on_link_delete_callback(discord_id)
        except Exception as exc:
            logger.error("❌ Erro ao remover vínculo do banco: %s", exc)
            await self._reply(interaction, "❌ Erro ao remover vínculo. Tente novamente.")
            return

        await self._reply(
            interaction,
            f"✅ Conta desvinculada: **{link.summoner_name}**\n"
            f"Você pode vincular outra conta usando `/vincular`.",
        )

    async def _handle_perfil_command(self, interaction: Any) -> None:
        """Handler para /perfil - ver perfil."""
        link = await self._read_link(interaction, str(interaction.user.id))
        if not link:
            return

        embed = discord.Embed(
            title=f"🎮 {link.summoner_name}",
            color=discord.Color.blue()
        )
        embed.add_field(name="Confirmado no app", value="✅" if link.verified else "❌")
        embed.set_thumbnail(url=interaction.user.display_avatar.url)

        await interaction.response.send_message(embed=embed, ephemeral=True)

    async def _handle_alterar_command(self, interaction: Any, summoner: str) -> None:
        """Handler para /alterar - pede outra conta; quem confirma é o app (D2)."""
        await interaction.response.defer(ephemeral=True)
        if not await self._read_link(interaction, str(interaction.user.id)):
            return
        await self._request_link(interaction, summoner, replace=True)

    # ------------------------------------------------------------------------
    # COMMAND HELPER METHODS
    # ------------------------------------------------------------------------

    @staticmethod
    async def _reply(interaction: Any, text: str) -> None:
        # depois do defer, a resposta vai pelo followup
        send = (
            interaction.followup.send
            if interaction.response.is_done()
            else interaction.response.send_message
        )
        await send(text, ephemeral=True)

    async def _read_link(self, interaction: Any, discord_id: str) -> DiscordLolLink | None:
        """O vínculo como está no banco; sem ele, já responde por quê."""
        try:
            if not self._on_link_get_callback:
                raise DiscordError("sem onde ler o vínculo")
            link = await self._on_link_get_callback(discord_id)
        except Exception as exc:
            logger.error("Erro ao buscar vínculo: %s", exc)
            await self._reply(interaction, "❌ Erro ao consultar o vínculo. Tente novamente.")
            return None
        if not link:
            await self._reply(interaction, "❌ Conta não vinculada. Use `/vincular`")
        return link

    async def _request_link(self, interaction: Any, typed: str, *, replace: bool) -> None:
        try:
            game_name, tag_line = parse_riot_id(typed)
        except ValueError as error:
            await self._reply(interaction, f"❌ {error}")
            return
        if await self._verify_summoner(game_name, tag_line) is False:
            await self._reply(interaction, f"❌ A Riot não conhece a conta {game_name}#{tag_line}.")
            return

        try:
            if not self._on_link_create_callback:
                raise DiscordError("sem onde gravar o vínculo")
            full_name = await self._on_link_create_callback(
                str(interaction.user.id), interaction.user.name, f"{game_name}#{tag_line}", replace
            )
        except DiscordLinkRefused as refused:
            await self._reply(interaction, f"❌ {refused.message}")
            return
        except Exception as exc:
            logger.error("❌ Erro ao salvar vínculo no banco: %s", exc)
            await self._reply(interaction, "❌ Erro ao salvar vínculo. Tente novamente.")
            return

        await self._reply(
            interaction,
            f"📝 Pedido registrado: **{full_name}**\n"
            "Falta confirmar: abra o app neste computador, entre no canal de voz do lobby e "
            "clique em **Vincular** na sua linha.",
        )

    async def _verify_summoner(self, game_name: str, tag_line: str) -> bool | None:
        """A conta existe na Riot? None quando não deu para saber (E189)."""
        try:
            account = await asyncio.wait_for(
                get_riot_api_service().get_account_by_riot_id(game_name, tag_line), _RIOT_TIMEOUT
            )
        except Exception as exc:
            logger.warning("Falha ao conferir a conta na Riot: %r", exc)
            return None
        return account is not None

    # ------------------------------------------------------------------------
    # VOICE CHANNEL OPERATIONS
    # ------------------------------------------------------------------------
    
    async def get_voice_channel_members(
        self,
        guild_id: str,
        channel_id: str
    ) -> list[DiscordUser]:
        """Retorna membros de um canal de voz."""
        await asyncio.sleep(0)
        if not self._bot or self._status != BotStatus.CONNECTED:
            raise DiscordError(BOT_NOT_CONNECTED)

        bot = self._require_bot()
        guild = bot.get_guild(int(guild_id))
        if not guild:
            raise DiscordError(f"Guild {guild_id} não encontrada")
        
        channel = None
        try:
            channel = guild.get_channel(int(channel_id))
        except (TypeError, ValueError):
            channel = None

        if not channel:
            # Fallback por nome (compatível com Spring backend)
            channel = next(
                (voice for voice in guild.voice_channels if voice.name == channel_id),
                None,
            )

        if not channel or not isinstance(channel, discord.VoiceChannel):
            raise DiscordError(f"Canal de voz {channel_id} não encontrado")
        
        return [
            DiscordUser(
                id=str(member.id),
                username=member.name,
                display_name=member.display_name,
                avatar_url=str(member.display_avatar.url) if member.display_avatar else None,
                discriminator=member.discriminator or "0"
            )
            for member in channel.members
        ]
    
    async def get_lobby_members(self, guild_id: str) -> list[DiscordUser]:
        """Retorna membros do canal de lobby configurado."""
        config = self._guild_configs.get(guild_id)
        if not config or not config.lobby_voice_channel_id:
            raise DiscordError(f"Canal de lobby não configurado para guild {guild_id}")
        
        return await self.get_voice_channel_members(guild_id, config.lobby_voice_channel_id)
    
    def in_queue_channel(self, discord_id: str) -> bool | None:
        """Está agora no canal de voz da fila? None: não dá para saber (bot fora, sem canal)."""
        if not self._bot or self._status != BotStatus.CONNECTED:
            return None
        lobbies = []
        for guild_id, config in self._guild_configs.items():
            if not config.lobby_voice_channel_id:
                continue
            guild = self._bot.get_guild(int(guild_id)) if guild_id.isdecimal() else None
            loaded = guild is not None and not getattr(guild, "unavailable", False)
            channel = loaded and self._resolve_lobby_channel(guild, config.lobby_voice_channel_id)
            lobbies.append(channel or None)
        user = int(discord_id) if discord_id.isdecimal() else 0
        # voice_states não depende da lista de membros já ter sido carregada
        if any(channel is not None and user in channel.voice_states for channel in lobbies):
            return True
        if not lobbies or any(channel is None for channel in lobbies):
            return None
        return False

    def _resolve_lobby_channel(self, guild: Any, lobby_id: str) -> Any | None:
        """Resolve canal de lobby por ID numérico ou por nome."""
        try:
            ch = guild.get_channel(int(lobby_id))
        except (ValueError, TypeError):
            ch = next((c for c in guild.voice_channels if c.name == lobby_id), None)
            if ch:
                logger.debug("[DiscordService] Canal de lobby encontrado pelo nome '%s'", lobby_id)
            else:
                logger.warning("[DiscordService] Canal de lobby '%s' não encontrado por ID nem por nome", lobby_id)
        return ch if isinstance(ch, discord.VoiceChannel) else None

    async def move_to_lobby(self, guild_id: str, user_id: str) -> bool:
        """Move usuário para o canal de lobby configurado."""
        if not self._bot or self._status != BotStatus.CONNECTED:
            raise DiscordError(BOT_NOT_CONNECTED)

        config = self._guild_configs.get(guild_id)
        if not config or not config.lobby_voice_channel_id:
            raise DiscordError(f"Canal de lobby não configurado para guild {guild_id}")

        bot = self._require_bot()
        guild = bot.get_guild(int(guild_id))
        if not guild:
            raise DiscordError(f"Guild {guild_id} não encontrada")

        member = _member(guild, user_id)
        if not member:
            raise DiscordError(f"Membro {user_id} não encontrado")

        channel = self._resolve_lobby_channel(guild, config.lobby_voice_channel_id)
        if not channel:
            raise DiscordError("Canal de lobby inválido")

        try:
            await member.move_to(channel)
            logger.info(f"Movido {member.display_name} para {channel.name}")
            return True
        except discord.Forbidden:
            raise DiscordError("Sem permissão para mover membros")
        except Exception as e:
            raise DiscordError(f"Erro ao mover membro: {e}") from e

    # ------------------------------------------------------------------------
    # MATCH TEMPORARY CHANNELS
    # ------------------------------------------------------------------------

    @property
    def problem(self) -> str | None:
        """O que o Discord recusou e ainda não voltou a aceitar, para a tela (E243)."""
        return " ".join(self._problems.values()) or None

    def _team_channels(self, guild: Any, match_id: int) -> list[Any]:
        """Os canais azul e vermelho que existem hoje, pelo id lembrado ou pelo nome."""
        known = self._match_channels.get(match_id, (None, None))
        found = []
        for channel_id, prefix in zip(known, _TEAM_CHANNELS, strict=True):
            channel = guild.get_channel(int(channel_id)) if channel_id else None
            if not channel:
                name = f"{prefix}{match_id}"
                channel = next((c for c in guild.voice_channels if c.name == name), None)
            found.append(channel)
        return found

    def has_match_channels(self, guild_id: str, match_id: int) -> bool:
        guild = self._require_bot().get_guild(int(guild_id))
        return bool(guild) and all(self._team_channels(guild, match_id))

    def match_ids_with_channels(self, guild_id: str) -> set[int]:
        """Partidas com canal: os que o servidor lembra e os que estão na guilda."""
        guild = self._require_bot().get_guild(int(guild_id))
        named = {
            int(found[1])
            for channel in (guild.voice_channels if guild else [])
            if (found := _CHANNEL_NAME.match(channel.name))
        }
        return named | set(self._match_channels)

    async def create_match_channels(
        self,
        guild_id: str,
        match_id: int,
        category_id: str | None = None,
    ) -> tuple[str, str]:
        """Cria os canais de voz da partida que faltam.

        Retorna (blue_channel_id, red_channel_id). Pedido repetido devolve o mesmo par.
        """
        if not self._bot or self._status != BotStatus.CONNECTED:
            raise DiscordError(BOT_NOT_CONNECTED)

        bot = self._require_bot()
        guild = bot.get_guild(int(guild_id))
        if not guild:
            raise DiscordError(f"Guild {guild_id} não encontrada")

        category = None
        if category_id:
            category = guild.get_channel(int(category_id))

        channels = self._team_channels(guild, match_id)
        made: list[Any] = []
        try:
            for side, prefix in enumerate(_TEAM_CHANNELS):
                if not channels[side]:
                    channels[side] = await guild.create_voice_channel(
                        f"{prefix}{match_id}", category=category
                    )
                    made.append(channels[side])
        except Exception as e:
            for channel in made:  # um canal só não serve a ninguém (E194)
                try:
                    await channel.delete(reason="Criação dos canais da partida falhou")
                except Exception as exc:
                    logger.error("Erro ao desfazer canal %s: %s", channel.name, exc)
            if isinstance(e, discord.Forbidden):
                self._problems["create"] = "O bot está sem permissão para criar canais de voz."
                raise DiscordError("Sem permissão para criar canais de voz") from e
            raise DiscordError(f"Erro ao criar canais temporários: {e}") from e

        self._problems.pop("create", None)
        blue_id, red_id = (str(channel.id) for channel in channels)
        self._match_channels[match_id] = (blue_id, red_id)
        logger.info("Canais da partida: match=%s blue=%s red=%s", match_id, blue_id, red_id)
        return blue_id, red_id

    async def _move(self, member: Any, channel: Any) -> bool:
        try:
            await member.move_to(channel)
        except discord.Forbidden:
            self._problems["move"] = "O bot está sem permissão para mover pessoas entre canais."
            logger.error("Sem permissão para mover %s", member.display_name)
            return False
        except Exception as exc:
            logger.error("Erro ao mover %s: %s", member.display_name, exc)
            return False
        self._problems.pop("move", None)
        logger.info("Movido %s para %s", member.display_name, channel.name)
        return True

    async def move_match_players_to_channels(
        self,
        guild_id: str,
        match_id: int,
        blue_user_ids: list[str],
        red_user_ids: list[str],
        still_wanted: Callable[[], Any] | None = None,
    ) -> dict[str, bool]:
        """Move os jogadores da partida para os canais dela, todos ao mesmo tempo (E281).

        Só move quem está em algum canal de voz. `still_wanted` é conferido antes de cada um.
        """
        if not self._bot or self._status != BotStatus.CONNECTED:
            raise DiscordError(BOT_NOT_CONNECTED)

        bot = self._require_bot()
        guild = bot.get_guild(int(guild_id))
        if not guild:
            raise DiscordError(f"Guild {guild_id} não encontrada")
        blue_channel, red_channel = self._team_channels(guild, match_id)
        if not (blue_channel or red_channel):
            raise DiscordError(f"Canais da partida {match_id} não encontrados")

        async def _try_move(user_id: str, target: Any) -> bool:
            member = _member(guild, user_id)
            # sem canal, move_to(None) derrubaria a pessoa da voz (E205)
            if not target or not member or not member.voice:
                return False
            if still_wanted and not await still_wanted():
                return False
            return await self._move(member, target)

        targets = [(user_id, blue_channel) for user_id in blue_user_ids]
        targets += [(user_id, red_channel) for user_id in red_user_ids]
        moved = await asyncio.gather(*(_try_move(user_id, target) for user_id, target in targets))
        return {user_id: ok for (user_id, _), ok in zip(targets, moved, strict=True)}

    def spectators(self, guild_id: str, match_id: int, players: set[str]) -> list[dict]:
        """Quem está nos canais dos times e não é um dos 10; bots ficam fora."""
        channels = self._spectator_channels(guild_id, match_id)
        return [
            {
                "discordId": str(member.id),
                "discordUsername": member.display_name,
                "channelName": channel.name,
                # um canal calado basta: o botão vira Desmutar e limpa os dois (E319)
                "isMuted": any(c.overwrites_for(member).speak is False for c in channels),
            }
            for channel in channels
            for member in channel.members
            if not member.bot and str(member.id) not in players
        ]

    def _spectator_channels(self, guild_id: str, match_id: int) -> list[Any]:
        if not self._bot or self._status != BotStatus.CONNECTED:
            raise DiscordError(BOT_NOT_CONNECTED)
        guild = self._require_bot().get_guild(int(guild_id))
        if not guild:
            raise DiscordError(f"Guild {guild_id} não encontrada")
        return [channel for channel in self._team_channels(guild, match_id) if channel]

    async def set_spectator_mute(
        self, guild_id: str, match_id: int, discord_id: str, muted: bool, players: set[str]
    ) -> None:
        """
        Nega (ou devolve) a fala nos dois canais da partida. O bloqueio mora no canal e some
        com ele. Só volta sem erro depois de o Discord confirmar; repetir não muda nada.
        """
        channels = self._spectator_channels(guild_id, match_id)
        watching = {entry["discordId"]: entry for entry in self.spectators(guild_id, match_id, players)}
        if discord_id not in watching:
            raise DiscordError("Só dá para calar quem está assistindo num canal da partida.")
        channel, member = next(
            (c, m) for c in channels for m in c.members if str(m.id) == discord_id
        )
        # canal a canal: um só calado (prazo vencido no meio) ainda precisa do pedido
        if all((c.overwrites_for(member).speak is False) is muted for c in channels):
            return
        owner = getattr(member.guild_permissions, "administrator", False)
        if owner or member.id == self._require_bot().get_guild(int(guild_id)).owner_id:
            raise DiscordError("Não dá para calar o dono ou um administrador do servidor do Discord.")
        # como cada canal estava: é para lá que o desfazer volta
        before = [(c, c.overwrites_for(member).speak is False) for c in channels]
        done = 0
        try:
            for target in channels:
                if muted:
                    await target.set_permissions(member, speak=False, reason="Espectador mutado")
                else:
                    await target.set_permissions(member, overwrite=None, reason="Espectador liberado")
                done += 1
        except asyncio.CancelledError:
            # o prazo do pedido venceu no meio: o canal em curso pode ter entrado também
            await self._undo_mute(before[: done + 1], member)
            raise
        except discord.Forbidden as exc:
            await self._undo_mute(before[:done], member)
            raise DiscordError(
                "O bot está sem permissão para editar os canais da partida: dê a ele "
                "Gerenciar canais e Gerenciar permissões no servidor do Discord."
            ) from exc
        except discord.HTTPException as exc:
            await self._undo_mute(before[:done], member)
            raise DiscordError("O Discord recusou o pedido. Tente de novo.") from exc
        # a permissão vale ao entrar no canal: quem já está nele sai para o lobby e volta.
        # Protegido do prazo do pedido: ninguém fica no lobby pela metade
        await asyncio.shield(self._reenter(guild_id, member, channel))

    async def _undo_mute(self, before: list[tuple[Any, bool]], member: Any) -> None:
        """Um canal mudado e o outro não: cada um volta a como estava, com prazo próprio."""

        async def restore(channel: Any, was_muted: bool) -> None:
            try:
                async with asyncio.timeout(_UNDO_SECONDS):
                    if was_muted:
                        await channel.set_permissions(member, speak=False)
                    else:
                        await channel.set_permissions(member, overwrite=None)
            except Exception as exc:
                logger.error("Erro ao desfazer permissão em %s: %r", channel.name, exc)

        await asyncio.gather(*(restore(channel, was_muted) for channel, was_muted in before))

    async def _reenter(self, guild_id: str, member: Any, channel: Any) -> None:
        config = self._guild_configs.get(guild_id)
        guild = self._require_bot().get_guild(int(guild_id))
        if not config or not config.lobby_voice_channel_id:
            return
        lobby = self._resolve_lobby_channel(guild, config.lobby_voice_channel_id)
        if lobby and await self._move(member, lobby):
            await self._move(member, channel)

    async def cleanup_match_channels(self, guild_id: str, match_id: int) -> int:
        """Move TODOS os membros dos canais temporários para o lobby e os deleta.

        Retorna o número de membros movidos.
        """
        if not self._bot or self._status != BotStatus.CONNECTED:
            raise DiscordError(BOT_NOT_CONNECTED)

        config = self._guild_configs.get(guild_id)

        bot = self._require_bot()
        guild = bot.get_guild(int(guild_id))
        if not guild:
            raise DiscordError(f"Guild {guild_id} não encontrada")

        lobby_channel = None
        if config and config.lobby_voice_channel_id:
            lobby_channel = self._resolve_lobby_channel(guild, config.lobby_voice_channel_id)
            if not lobby_channel:
                logger.warning("[DiscordService] Canal de lobby não encontrado — membros não serão movidos (match=%s)", match_id)

        channels = [c for c in self._team_channels(guild, match_id) if c]
        moved_count = 0
        stuck = False
        for channel in channels:
            left_behind = False
            for member in list(channel.members):
                if not lobby_channel:
                    logger.warning("Sem canal de lobby: %s fica (match=%s)", member.display_name, match_id)
                    left_behind = True
                elif await self._move(member, lobby_channel):
                    moved_count += 1
                else:
                    left_behind = True
            if left_behind:  # apagar derrubaria da voz; a conciliação tenta de novo (E184)
                stuck = True
                continue
            try:
                await channel.delete(reason=f"Partida #{match_id} encerrada")
                self._problems.pop("delete", None)
                logger.info("Canal %s deletado (match=%s)", channel.name, match_id)
            except discord.NotFound:
                pass
            except Exception as exc:
                if isinstance(exc, discord.Forbidden):
                    self._problems["delete"] = "O bot está sem permissão para apagar canais de voz."
                logger.error("Erro ao deletar canal %s: %s", channel.name, exc)
                stuck = True

        if not stuck:  # só esquece depois de apagar (E184)
            self._match_channels.pop(match_id, None)
        logger.info("Limpeza: match=%s moved=%s pendente=%s", match_id, moved_count, stuck)
        return moved_count

    # ------------------------------------------------------------------------
    # MESSAGING
    # ------------------------------------------------------------------------
    
    async def send_message(
        self,
        guild_id: str,
        channel_id: str,
        message: str,
        embed: dict | None = None
    ) -> bool:
        """Envia mensagem para um canal específico."""
        if not self._bot or self._status != BotStatus.CONNECTED:
            raise DiscordError(BOT_NOT_CONNECTED)

        bot = self._require_bot()
        guild = bot.get_guild(int(guild_id))
        if not guild:
            raise DiscordError(f"Guild {guild_id} não encontrada")

        if not channel_id.isdecimal():
            raise DiscordError("Canal de texto inválido: informe o número (id) do canal.")
        channel = guild.get_channel(int(channel_id))
        if not channel or not isinstance(channel, discord.TextChannel):
            raise DiscordError("Canal de texto inválido")

        try:
            discord_embed = None
            if embed:
                discord_embed = discord.Embed(
                    title=embed.get("title"),
                    description=embed.get("description"),
                    color=discord.Color.from_str(embed.get("color", "#5865F2"))
                )
                for field_data in embed.get("fields", []):
                    discord_embed.add_field(
                        name=field_data["name"],
                        value=field_data["value"],
                        inline=field_data.get("inline", False)
                    )

            # com embed o texto já vai nele; ninguém é marcado (E202)
            await channel.send(
                content=None if discord_embed else message,
                embed=discord_embed,
                allowed_mentions=discord.AllowedMentions.none(),
            )
            return True
        except Exception as e:
            logger.error(f"Erro ao enviar mensagem: {e}")
            raise DiscordError(f"Erro ao enviar: {e}") from e
    
    # ------------------------------------------------------------------------
    # ACCOUNT LINKING
    # ------------------------------------------------------------------------
    
    # ------------------------------------------------------------------------
    # CONFIGURATION
    # ------------------------------------------------------------------------
    
    def set_guild_configs(self, configs: dict[str, DiscordConfig]) -> None:
        """Troca a configuração inteira: servidor que saiu dela sai do bot."""
        self._guild_configs = configs

    def has_voice_channel(self, guild_id: str, channel_id: str) -> bool:
        guild = self._bot.get_guild(int(guild_id)) if self._bot else None
        return bool(guild) and isinstance(guild.get_channel(int(channel_id)), discord.VoiceChannel)

    def set_link_callbacks(
        self,
        on_create: Callable[[str, str, str, bool], Any] | None = None,
        on_delete: Callable[[str], Any] | None = None,
        on_get: Callable[[str], Any] | None = None,
    ) -> None:
        """
        Define onde os comandos gravam e leem vínculos; o bot não guarda cópia.

        Args:
            on_create: pede o vínculo (discord_id, discord_username, summoner, replace) -> nome
            on_delete: desfaz o vínculo (discord_id)
            on_get: lê o vínculo ativo (discord_id) -> link ou None
        """
        self._on_link_create_callback = on_create
        self._on_link_delete_callback = on_delete
        self._on_link_get_callback = on_get

    # ------------------------------------------------------------------------
    # STATUS
    # ------------------------------------------------------------------------
    
    @property
    def status(self) -> BotStatus:
        """Status atual do bot."""
        return self._status
    
    @property
    def is_connected(self) -> bool:
        """Verifica se bot está conectado."""
        return self._status == BotStatus.CONNECTED
    
    async def get_bot_info(self) -> dict:
        """Retorna informações do bot."""
        await asyncio.sleep(0)
        if not self._bot or self._status != BotStatus.CONNECTED:
            return {"status": self._status.value}
        bot = self._require_bot()
        return {
            "status": self._status.value,
            "username": str(bot.user),
            "guilds": len(bot.guilds),
            "latency_ms": round(bot.latency * 1000, 2)
        }

    async def get_voice_channels(self, guild_id: str) -> list[VoiceChannelInfo]:
        """Lista canais de voz disponíveis no servidor."""
        await asyncio.sleep(0)
        if not self._bot or self._status != BotStatus.CONNECTED:
            raise DiscordError(BOT_NOT_CONNECTED)

        bot = self._require_bot()
        guild = bot.get_guild(int(guild_id))
        if not guild:
            raise DiscordError(f"Guild {guild_id} não encontrada")

        voice_channels: list[VoiceChannelInfo] = []
        for channel in guild.voice_channels:
            members = [
                DiscordUser(
                    id=str(member.id),
                    username=member.name,
                    display_name=member.display_name,
                    avatar_url=str(member.display_avatar.url) if member.display_avatar else None,
                    discriminator=member.discriminator or "0"
                )
                for member in channel.members
            ]
            voice_channels.append(
                VoiceChannelInfo(
                    id=str(channel.id),
                    name=channel.name,
                    guild_id=str(guild.id),
                    member_count=len(channel.members),
                    members=members,
                )
            )

        return voice_channels

    async def get_online_users(self, guild_id: str) -> list[DiscordUser]:
        """Lista usuários online no servidor."""
        await asyncio.sleep(0)
        if not self._bot or self._status != BotStatus.CONNECTED:
            raise DiscordError(BOT_NOT_CONNECTED)

        bot = self._require_bot()
        guild = bot.get_guild(int(guild_id))
        if not guild:
            raise DiscordError(f"Guild {guild_id} não encontrada")

        online_users: list[DiscordUser] = []
        for member in guild.members:
            if member.status == discord.Status.offline:
                continue
            online_users.append(
                DiscordUser(
                    id=str(member.id),
                    username=member.name,
                    display_name=member.display_name,
                    avatar_url=str(member.display_avatar.url) if member.display_avatar else None,
                    discriminator=member.discriminator or "0"
                )
            )

        return online_users

    async def get_members_online_status(self, guild_id: str, discord_ids: list[str]) -> dict[str, bool]:
        """
        Retorna {discord_id: is_online} para os IDs fornecidos.

        Requer intents.presences=True no bot (Privileged Gateway Intent no Developer Portal).
        Sem esse intent, todos aparecem como offline (status=offline mesmo estando online).
        """
        await asyncio.sleep(0)
        if not self._bot or self._status != BotStatus.CONNECTED:
            return {uid: False for uid in discord_ids}

        bot = self._require_bot()
        guild = bot.get_guild(int(guild_id))
        if not guild:
            return {uid: False for uid in discord_ids}

        result: dict[str, bool] = {}
        for uid in discord_ids:
            member = _member(guild, uid)
            if member is None:
                result[uid] = False
            else:
                result[uid] = member.status != discord.Status.offline
        return result


async def token_is_rejected(token: str) -> bool:
    """O Discord recusa este token? Sem resposta dele não se sabe, e não é recusa."""
    if not DISCORD_AVAILABLE:
        return False
    client = discord.Client(intents=discord.Intents.none())
    try:
        await client.login(token)
    except discord.LoginFailure:
        return True
    except Exception as error:
        logger.warning("Não foi possível conferir o token no Discord: %s", error)
    finally:
        await client.close()
    return False


# ============================================================================
# NULL OBJECT (para quando Discord não está configurado)
# ============================================================================

class NullDiscordService:
    """
    Implementação nula do DiscordService.
    
    Usada quando Discord não está configurado ou discord.py não está instalado.
    Todas as operações são no-op mas não lançam exceções.
    """
    
    @property
    def status(self) -> BotStatus:
        return BotStatus.DISCONNECTED
    
    @property
    def is_connected(self) -> bool:
        return False

    async def _noop_bool(self, value: bool = False) -> bool:
        await asyncio.sleep(0)
        return value

    async def _noop_list(self) -> list[Any]:
        await asyncio.sleep(0)
        return []

    async def _noop_dict(self) -> dict[str, bool]:
        await asyncio.sleep(0)
        return {}
    
    async def start(self) -> None:
        logger.warning("DiscordService não configurado - operação ignorada")
        await asyncio.sleep(0)
    
    async def stop(self) -> None:
        # Método intencionalmente vazio: não há recursos a encerrar.
        await asyncio.sleep(0)
    
    async def get_voice_channel_members(self, _guild_id: str, _channel_id: str) -> list[DiscordUser]:
        return await self._noop_list()
    
    def in_queue_channel(self, _discord_id: str) -> None:
        return None

    async def get_lobby_members(self, _guild_id: str) -> list[DiscordUser]:
        return await self._noop_list()
    
    async def move_to_lobby(self, _guild_id: str, _user_id: str) -> bool:
        return await self._noop_bool(False)

    async def create_match_channels(
        self,
        _guild_id: str,
        _match_id: int,
        _category_id: str | None = None,
    ) -> tuple[str, str]:
        await asyncio.sleep(0)
        return ("", "")

    async def move_match_players_to_channels(
        self,
        _guild_id: str,
        _match_id: int,
        _blue_user_ids: list[str],
        _red_user_ids: list[str],
    ) -> dict[str, bool]:
        return await self._noop_dict()

    async def cleanup_match_channels(self, _guild_id: str, _match_id: int) -> int:
        await asyncio.sleep(0)
        return 0

    async def send_message(
        self,
        _guild_id: str,
        _channel_id: str,
        _message: str,
        _embed: dict | None = None
    ) -> bool:
        return await self._noop_bool(False)
    
    async def get_bot_info(self) -> dict:
        await asyncio.sleep(0)
        return {"status": "not_configured"}

    async def get_voice_channels(self, _guild_id: str) -> list[VoiceChannelInfo]:
        return await self._noop_list()

    async def get_online_users(self, _guild_id: str) -> list[DiscordUser]:
        return await self._noop_list()

    async def get_members_online_status(self, _guild_id: str, discord_ids: list[str]) -> dict[str, bool]:
        await asyncio.sleep(0)
        return {uid: False for uid in discord_ids}


def get_null_discord_service() -> NullDiscordService:
    """Retorna implementação nula do DiscordService."""
    return NullDiscordService()
