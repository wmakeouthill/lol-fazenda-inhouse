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
from dataclasses import dataclass, field
from datetime import datetime, UTC
from enum import Enum
from typing import Protocol, Callable, Any, cast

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

from app.domain.exceptions import DiscordError
from app.infrastructure.external.riot_api_service import get_riot_api_service

logger = logging.getLogger(__name__)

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
    blue_team_channel_id: str | None = None
    red_team_channel_id: str | None = None
    notification_channel_id: str | None = None
    admin_role_id: str | None = None


@dataclass(slots=True)
class DiscordLolLink:
    """Vinculação entre conta Discord e conta LoL."""
    discord_id: str
    summoner_name: str
    puuid: str | None = None
    linked_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    verified: bool = False


class BotStatus(str, Enum):
    """Status do bot Discord."""
    DISCONNECTED = "disconnected"
    CONNECTING = "connecting"
    CONNECTED = "connected"
    ERROR = "error"


# ============================================================================
# PROTOCOLS
# ============================================================================

class DiscordEventHandler(Protocol):
    """Interface para handlers de eventos Discord."""
    
    async def on_voice_state_update(
        self,
        user_id: str,
        before_channel_id: str | None,
        after_channel_id: str | None
    ) -> None:
        """Chamado quando usuário entra/sai de canal de voz."""
        ...
    
    async def on_member_join(self, user: DiscordUser, guild_id: str) -> None:
        """Chamado quando membro entra no servidor."""
        ...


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
    
    def __init__(
        self,
        bot_token: str,
        guild_configs: dict[str, DiscordConfig] | None = None
    ):
        if not DISCORD_AVAILABLE:
            raise DiscordError("discord.py não está instalado. Execute: pip install discord.py")
        
        self._token = bot_token
        self._guild_configs = guild_configs or {}
        self._links: dict[str, DiscordLolLink] = {}  # discord_id -> link
        self._status = BotStatus.DISCONNECTED
        self._bot: Any | None = None
        self._bot_task: asyncio.Task | None = None
        self._event_handlers: list[DiscordEventHandler] = []
        self._lock = asyncio.Lock()
        self._ready_event = asyncio.Event()

        # Rastreia canais temporários por partida: match_id -> (blue_channel_id, red_channel_id)
        self._match_channels: dict[int, tuple[str, str]] = {}

        # Callbacks para eventos customizados
        self._on_queue_join_callback: Callable[[str, str], Any] | None = None
        self._on_queue_leave_callback: Callable[[str], Any] | None = None
        
        # Callbacks para persistência no banco de dados
        self._on_link_create_callback: Callable[[str, str, str, bool], Any] | None = None  # discord_id, discord_username, summoner_name, verified
        self._on_link_delete_callback: Callable[[str], Any] | None = None  # discord_id
        self._on_link_get_callback: Callable[[str], Any] | None = None  # discord_id -> link ou None
        self._on_links_load_callback: Callable[[], Any] | None = None  # Carrega todos os links ativos

    def _require_bot(self) -> Any:
        """Retorna bot configurado ou lança erro."""
        if not self._bot:
            raise DiscordError("Bot não inicializado")
        return self._bot
    
    # ------------------------------------------------------------------------
    # LIFECYCLE
    # ------------------------------------------------------------------------
    
    async def start(self) -> None:
        """Inicia o bot Discord."""
        async with self._lock:
            if self._status == BotStatus.CONNECTED:
                return
            
            self._status = BotStatus.CONNECTING
            
            try:
                # Configurar intents
                # NOTA: presences é um "Privileged Gateway Intent" — deve estar habilitado em
                # Discord Developer Portal → Bot → Privileged Gateway Intents → Presence Intent.
                # Sem ele, member.status aparece sempre como offline (não há erro, só status errado).
                intents = discord.Intents.default()
                intents.message_content = True
                intents.voice_states = True
                intents.guilds = True
                intents.members = True
                intents.presences = True
                
                # Criar bot
                self._bot = commands.Bot(
                    command_prefix="!",
                    intents=intents,
                    help_command=None
                )
                
                # Registrar eventos
                self._setup_events()
                
                # Registrar slash commands
                self._setup_commands()
                
                # Iniciar em background
                self._bot_task = asyncio.create_task(self._run_bot())

                # Aguardar conexão (timeout 30s) ou falha do bot
                ready_task = asyncio.create_task(self._ready_event.wait())
                try:
                    done, _ = await asyncio.wait(
                        {ready_task, self._bot_task},
                        timeout=30.0,
                        return_when=asyncio.FIRST_COMPLETED,
                    )

                    if ready_task in done and self._ready_event.is_set():
                        self._status = BotStatus.CONNECTED
                        logger.info("Bot Discord conectado com sucesso")
                        return

                    if self._bot_task in done:
                        error = self._bot_task.exception()
                        self._status = BotStatus.ERROR
                        raise DiscordError(
                            f"Erro ao iniciar bot Discord: {error}"
                        )

                    self._status = BotStatus.ERROR
                    raise DiscordError("Timeout ao conectar bot Discord")
                finally:
                    if not ready_task.done():
                        ready_task.cancel()
                    
            except Exception as e:
                self._status = BotStatus.ERROR
                logger.error(f"Erro ao iniciar bot Discord: {e}")
                raise DiscordError(f"Erro ao iniciar bot: {e}") from e
    
    async def stop(self) -> None:
        """Para o bot Discord."""
        async with self._lock:
            if self._bot and not self._bot.is_closed():
                await self._bot.close()
            self._status = BotStatus.DISCONNECTED
            self._ready_event.clear()
            logger.info("Bot Discord desconectado")
    
    async def _run_bot(self) -> None:
        """Executa o bot (bloqueante)."""
        try:
            bot = self._require_bot()
            await bot.start(self._token)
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
        async def on_voice_state_update(
            member: Any,
            before: Any,
            after: Any
        ):
            await self._handle_voice_state_update(member, before, after)

    async def _handle_ready(self) -> None:
        """Handler para evento on_ready."""
        bot = self._require_bot()
        logger.info(f"Bot logado como {bot.user}")
        try:
            synced = await bot.tree.sync()
            logger.info(f"Sincronizados {len(synced)} slash commands")
        except Exception as e:
            logger.error(f"Erro ao sincronizar commands: {e}")
        self._ready_event.set()

    async def _handle_voice_state_update(
        self,
        member: Any,
        before: Any,
        after: Any,
    ) -> None:
        """Handler para entrada/saída de canal de voz."""
        before_id = str(before.channel.id) if before.channel else None
        after_id = str(after.channel.id) if after.channel else None
        await self._notify_voice_handlers(member, before_id, after_id)
        await self._handle_lobby_transitions(member, before_id, after_id)

    async def _notify_voice_handlers(
        self,
        member: Any,
        before_id: str | None,
        after_id: str | None,
    ) -> None:
        for handler in self._event_handlers:
            try:
                await handler.on_voice_state_update(
                    str(member.id),
                    before_id,
                    after_id,
                )
            except Exception as e:
                logger.error(f"Erro em handler de voice_state: {e}")

    async def _handle_lobby_transitions(
        self,
        member: Any,
        before_id: str | None,
        after_id: str | None,
    ) -> None:
        guild_config = self._guild_configs.get(str(member.guild.id))
        if not guild_config:
            return

        lobby_channel_id = guild_config.lobby_voice_channel_id
        if not lobby_channel_id:
            return

        if after_id == lobby_channel_id:
            await self._handle_lobby_join(member)
            return

        if before_id == lobby_channel_id and after_id != lobby_channel_id:
            await self._handle_lobby_leave(member)

    async def _handle_lobby_join(self, member: Any) -> None:
        if not self._on_queue_join_callback:
            return
        link = self._links.get(str(member.id))
        if link:
            await self._on_queue_join_callback(link.summoner_name, str(member.id))

    async def _handle_lobby_leave(self, member: Any) -> None:
        if self._on_queue_leave_callback:
            await self._on_queue_leave_callback(str(member.id))
    
    def _setup_commands(self) -> None:
        """Registra slash commands."""
        bot = self._require_bot()

        @bot.tree.command(name="fila", description="Entrar/sair da fila de partidas")
        async def fila_command(interaction: Any):
            await self._handle_fila_command(interaction)
        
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

    async def _handle_fila_command(self, interaction: Any) -> None:
        """Handler para /fila - entrar na fila de partidas."""
        link = self._links.get(str(interaction.user.id))
        if not link:
            await interaction.response.send_message(
                "❌ Você precisa vincular sua conta LoL primeiro. Use `/vincular`",
                ephemeral=True
            )
            return
        
        if self._on_queue_join_callback:
            await self._on_queue_join_callback(link.summoner_name, str(interaction.user.id))
            await interaction.response.send_message(
                f"✅ {link.summoner_name} entrou na fila!",
                ephemeral=False
            )
            return

        await interaction.response.send_message(
            "✅ Fila registrada no Discord. Integração de fila indisponível.",
            ephemeral=True,
        )

    async def _handle_vincular_command(self, interaction: Any, summoner: str) -> None:
        """Handler para /vincular - vincular conta LoL."""
        discord_id = str(interaction.user.id)
        discord_username = interaction.user.name

        # Verificar se já tem vínculo
        if await self._check_existing_link(interaction, discord_id):
            return

        # Verificar summoner na Riot API
        verified = await self._verify_summoner(summoner)

        # Persistir no banco de dados
        if not await self._persist_link(interaction, discord_id, discord_username, summoner, verified):
            return

        # Atualizar cache em memória
        self._links[discord_id] = DiscordLolLink(
            discord_id=discord_id,
            summoner_name=summoner,
            verified=verified,
        )
        
        await interaction.response.send_message(
            f"✅ Conta vinculada: **{summoner}**\n"
            f"{'✅ Verificado com sucesso.' if verified else '⚠️ Verificação pendente.'}",
            ephemeral=True
        )

    async def _handle_status_command(self, interaction: Any) -> None:
        """Handler para /status - ver status da fila."""
        await interaction.response.send_message(
            "📊 **Status da Fila**\n"
            "Status indisponível no momento.",
            ephemeral=True,
        )

    async def _handle_desvincular_command(self, interaction: Any) -> None:
        """Handler para /desvincular - remover vínculo."""
        discord_id = str(interaction.user.id)
        
        # Buscar vínculo existente
        link = await self._get_link_from_cache_or_db(discord_id)
        
        if not link:
            await interaction.response.send_message(
                "❌ Você não possui uma conta vinculada.",
                ephemeral=True
            )
            return
        
        summoner_name = link.summoner_name
        
        # Remover do banco de dados
        if not await self._delete_link_from_db(interaction, discord_id):
            return
        
        # Remover do cache em memória
        self._links.pop(discord_id, None)
        
        await interaction.response.send_message(
            f"✅ Conta desvinculada: **{summoner_name}**\n"
            f"Você pode vincular outra conta usando `/vincular`.",
            ephemeral=True
        )

    async def _handle_perfil_command(self, interaction: Any) -> None:
        """Handler para /perfil - ver perfil."""
        discord_id = str(interaction.user.id)
        
        # Buscar vínculo
        link = await self._get_link_from_cache_or_db(discord_id)
        if link and discord_id not in self._links:
            self._links[discord_id] = link
        
        if not link:
            await interaction.response.send_message(
                "❌ Conta não vinculada. Use `/vincular`",
                ephemeral=True
            )
            return
        
        embed = discord.Embed(
            title=f"🎮 {link.summoner_name}",
            color=discord.Color.blue()
        )
        embed.add_field(name="Verificado", value="✅" if link.verified else "❌")
        embed.add_field(name="Vinculado em", value=link.linked_at.strftime("%d/%m/%Y"))
        embed.set_thumbnail(url=interaction.user.display_avatar.url)
        
        await interaction.response.send_message(embed=embed, ephemeral=True)

    async def _handle_alterar_command(self, interaction: Any, summoner: str) -> None:
        """Handler para /alterar - alterar conta vinculada."""
        discord_id = str(interaction.user.id)
        discord_username = interaction.user.name
        
        # Buscar vínculo existente
        existing_link = await self._get_link_from_cache_or_db(discord_id)
        
        if not existing_link:
            await interaction.response.send_message(
                "❌ Você não possui uma conta vinculada.\n"
                "Use `/vincular` para criar um novo vínculo.",
                ephemeral=True
            )
            return
        
        old_summoner = existing_link.summoner_name
        verified = await self._verify_summoner(summoner)
        
        # Atualizar no banco (deletar e criar novo)
        if not await self._update_link_in_db(interaction, discord_id, discord_username, summoner, verified):
            return
        
        # Atualizar cache em memória
        self._links[discord_id] = DiscordLolLink(
            discord_id=discord_id,
            summoner_name=summoner,
            verified=verified,
        )
        
        await interaction.response.send_message(
            f"✅ Conta alterada!\n"
            f"**Anterior:** {old_summoner}\n"
            f"**Nova:** {summoner}\n"
            f"{'✅ Verificado com sucesso.' if verified else '⚠️ Verificação pendente.'}",
            ephemeral=True
        )

    # ------------------------------------------------------------------------
    # COMMAND HELPER METHODS
    # ------------------------------------------------------------------------

    async def _check_existing_link(self, interaction: Any, discord_id: str) -> bool:
        """Verifica se já existe vínculo. Retorna True se existe (e envia erro)."""
        if not self._on_link_get_callback:
            return False
        try:
            existing = await self._on_link_get_callback(discord_id)
            if existing:
                await interaction.response.send_message(
                    f"❌ Você já possui uma conta vinculada: **{existing.summoner_name}**\n"
                    f"Use `/desvincular` primeiro para trocar de conta.",
                    ephemeral=True
                )
                return True
        except Exception as exc:
            logger.warning("Erro ao verificar vínculo existente: %s", exc)
        return False

    async def _verify_summoner(self, summoner: str) -> bool:
        """Verifica summoner na Riot API."""
        try:
            riot_service = get_riot_api_service()
            return await riot_service.get_summoner_by_name(summoner) is not None
        except Exception as exc:
            logger.warning("Falha ao verificar summoner via Riot API: %s", exc)
            return False

    async def _persist_link(
        self,
        interaction: Any,
        discord_id: str,
        discord_username: str,
        summoner: str,
        verified: bool,
    ) -> bool:
        """Persiste vínculo no banco. Retorna True se sucesso."""
        if not self._on_link_create_callback:
            return True
        try:
            await self._on_link_create_callback(discord_id, discord_username, summoner, verified)
            logger.info("✅ Vínculo salvo no banco: discord_id=%s, summoner=%s", discord_id, summoner)
            return True
        except Exception as exc:
            logger.error("❌ Erro ao salvar vínculo no banco: %s", exc)
            await interaction.response.send_message(
                "❌ Erro ao salvar vínculo. Tente novamente.",
                ephemeral=True
            )
            return False

    async def _get_link_from_cache_or_db(self, discord_id: str) -> DiscordLolLink | None:
        """Busca vínculo do cache ou banco de dados."""
        link = self._links.get(discord_id)
        if link:
            return link
        if self._on_link_get_callback:
            try:
                return await self._on_link_get_callback(discord_id)
            except Exception as exc:
                logger.warning("Erro ao buscar vínculo: %s", exc)
        return None

    async def _delete_link_from_db(self, interaction: Any, discord_id: str) -> bool:
        """Remove vínculo do banco. Retorna True se sucesso."""
        if not self._on_link_delete_callback:
            return True
        try:
            await self._on_link_delete_callback(discord_id)
            logger.info("✅ Vínculo removido do banco: discord_id=%s", discord_id)
            return True
        except Exception as exc:
            logger.error("❌ Erro ao remover vínculo do banco: %s", exc)
            await interaction.response.send_message(
                "❌ Erro ao remover vínculo. Tente novamente.",
                ephemeral=True
            )
            return False

    async def _update_link_in_db(
        self,
        interaction: Any,
        discord_id: str,
        discord_username: str,
        summoner: str,
        verified: bool,
    ) -> bool:
        """Atualiza vínculo no banco (delete + create). Retorna True se sucesso."""
        if not (self._on_link_delete_callback and self._on_link_create_callback):
            return True
        try:
            await self._on_link_delete_callback(discord_id)
            await self._on_link_create_callback(discord_id, discord_username, summoner, verified)
            logger.info("✅ Vínculo alterado no banco: discord_id=%s", discord_id)
            return True
        except Exception as exc:
            logger.error("❌ Erro ao alterar vínculo no banco: %s", exc)
            await interaction.response.send_message(
                "❌ Erro ao alterar vínculo. Tente novamente.",
                ephemeral=True
            )
            return False
    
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
    
    async def move_to_team_channel(
        self,
        guild_id: str,
        user_id: str,
        team: str  # "blue" ou "red"
    ) -> bool:
        """Move usuário para canal do time."""
        if not self._bot or self._status != BotStatus.CONNECTED:
            raise DiscordError(BOT_NOT_CONNECTED)

        config = self._guild_configs.get(guild_id)
        if not config:
            raise DiscordError(f"Configuração não encontrada para guild {guild_id}")
        
        channel_id = (
            config.blue_team_channel_id if team == "blue"
            else config.red_team_channel_id
        )
        
        if not channel_id:
            raise DiscordError(f"Canal do time {team} não configurado")
        
        bot = self._require_bot()
        guild = bot.get_guild(int(guild_id))
        if not guild:
            raise DiscordError(f"Guild {guild_id} não encontrada")
        
        member = guild.get_member(int(user_id))
        if not member:
            raise DiscordError(f"Membro {user_id} não encontrado")
        
        channel = guild.get_channel(int(channel_id))
        if not channel or not isinstance(channel, discord.VoiceChannel):
            raise DiscordError(f"Canal {channel_id} não é um canal de voz válido")
        
        try:
            await member.move_to(channel)
            logger.info(f"Movido {member.display_name} para {channel.name}")
            return True
        except discord.Forbidden:
            raise DiscordError("Sem permissão para mover membros")
        except Exception as e:
            raise DiscordError(f"Erro ao mover membro: {e}") from e
    
    async def move_teams_to_channels(
        self,
        guild_id: str,
        blue_team_user_ids: list[str],
        red_team_user_ids: list[str]
    ) -> dict[str, bool]:
        """Move todos os jogadores para seus respectivos canais."""
        results: dict[str, bool] = {}
        
        for user_id in blue_team_user_ids:
            try:
                results[user_id] = await self.move_to_team_channel(guild_id, user_id, "blue")
            except Exception as e:
                logger.error(f"Erro ao mover {user_id} para blue: {e}")
                results[user_id] = False
        
        for user_id in red_team_user_ids:
            try:
                results[user_id] = await self.move_to_team_channel(guild_id, user_id, "red")
            except Exception as e:
                logger.error(f"Erro ao mover {user_id} para red: {e}")
                results[user_id] = False
        
        return results

    def _resolve_lobby_channel(self, guild: Any, lobby_id: str) -> Any | None:
        """Resolve canal de lobby por ID numérico ou por nome."""
        try:
            ch = guild.get_channel(int(lobby_id))
        except (ValueError, TypeError):
            ch = next((c for c in guild.voice_channels if c.name == lobby_id), None)
            if ch:
                logger.info("[DiscordService] Canal de lobby encontrado pelo nome '%s'", lobby_id)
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

        member = guild.get_member(int(user_id))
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

    async def create_match_channels(
        self,
        guild_id: str,
        match_id: int,
        category_id: str | None = None,
    ) -> tuple[str, str]:
        """Cria canais de voz temporários para a partida.

        Retorna (blue_channel_id, red_channel_id). Pedido repetido devolve o mesmo par.
        """
        if match_id in self._match_channels:
            return self._match_channels[match_id]

        if not self._bot or self._status != BotStatus.CONNECTED:
            raise DiscordError(BOT_NOT_CONNECTED)

        bot = self._require_bot()
        guild = bot.get_guild(int(guild_id))
        if not guild:
            raise DiscordError(f"Guild {guild_id} não encontrada")

        category = None
        if category_id:
            category = guild.get_channel(int(category_id))

        try:
            blue_channel = await guild.create_voice_channel(
                f"🔵 Time Azul #{match_id}",
                category=category,
            )
            red_channel = await guild.create_voice_channel(
                f"🔴 Time Vermelho #{match_id}",
                category=category,
            )
        except discord.Forbidden:
            raise DiscordError("Sem permissão para criar canais de voz")
        except Exception as e:
            raise DiscordError(f"Erro ao criar canais temporários: {e}") from e

        self._match_channels[match_id] = (str(blue_channel.id), str(red_channel.id))
        logger.info(
            "Canais temporários criados: match=%s blue=%s red=%s",
            match_id,
            blue_channel.id,
            red_channel.id,
        )
        return str(blue_channel.id), str(red_channel.id)

    async def move_match_players_to_channels(
        self,
        guild_id: str,
        match_id: int,
        blue_user_ids: list[str],
        red_user_ids: list[str],
    ) -> dict[str, bool]:
        """Move os jogadores da partida para seus respectivos canais temporários.

        Apenas move quem estiver em algum canal de voz no momento.
        """
        if not self._bot or self._status != BotStatus.CONNECTED:
            raise DiscordError(BOT_NOT_CONNECTED)

        channels = self._match_channels.get(match_id)
        if not channels:
            raise DiscordError(f"Canais da partida {match_id} não encontrados")

        blue_channel_id, red_channel_id = channels
        bot = self._require_bot()
        guild = bot.get_guild(int(guild_id))
        if not guild:
            raise DiscordError(f"Guild {guild_id} não encontrada")

        blue_channel = guild.get_channel(int(blue_channel_id))
        red_channel = guild.get_channel(int(red_channel_id))

        results: dict[str, bool] = {}

        async def _try_move(user_id: str, target_channel: Any) -> bool:
            member = guild.get_member(int(user_id))
            if not member or not member.voice:
                return False
            try:
                await member.move_to(target_channel)
                logger.info("Movido %s para %s", member.display_name, target_channel.name)
                return True
            except Exception as exc:
                logger.error("Erro ao mover %s: %s", user_id, exc)
                return False

        for user_id in blue_user_ids:
            results[user_id] = await _try_move(user_id, blue_channel)

        for user_id in red_user_ids:
            results[user_id] = await _try_move(user_id, red_channel)

        return results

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

        # Tenta obter IDs do dict em memória; se não encontrar (ex: restart do servidor),
        # busca os canais pelo nome padronizado na guild.
        channels = self._match_channels.get(match_id)
        if not channels:
            blue_name = f"🔵 Time Azul #{match_id}"
            red_name = f"🔴 Time Vermelho #{match_id}"
            found = [
                str(ch.id)
                for ch in guild.voice_channels
                if ch.name in (blue_name, red_name)
            ]
            if not found:
                logger.debug("Canais da partida %s não encontrados para limpeza", match_id)
                return 0
            # Garante que temos exatamente os dois canais na ordem certa
            blue_id = next((str(ch.id) for ch in guild.voice_channels if ch.name == blue_name), found[0])
            red_id = next((str(ch.id) for ch in guild.voice_channels if ch.name == red_name), found[-1])
            channels = (blue_id, red_id)

        moved_count = 0
        blue_channel_id, red_channel_id = channels

        for channel_id in (blue_channel_id, red_channel_id):
            channel = guild.get_channel(int(channel_id))
            if not channel or not isinstance(channel, discord.VoiceChannel):
                continue

            for member in list(channel.members):
                if not lobby_channel:
                    logger.warning("Sem canal de lobby — %s não foi movido (match=%s)", member.display_name, match_id)
                    continue
                try:
                    await member.move_to(lobby_channel)
                    moved_count += 1
                    logger.info("Movido %s para lobby após partida %s", member.display_name, match_id)
                except Exception as exc:
                    logger.error("Erro ao mover %s para lobby: %s", member.display_name, exc)

            try:
                await channel.delete(reason=f"Partida #{match_id} encerrada")
                logger.info("Canal %s deletado (match=%s)", channel.name, match_id)
            except Exception as exc:
                logger.error("Erro ao deletar canal %s: %s", channel_id, exc)

        self._match_channels.pop(match_id, None)
        logger.info(
            "Limpeza concluída: match=%s moved=%s",
            match_id,
            moved_count,
        )
        return moved_count

    # ------------------------------------------------------------------------
    # MESSAGING
    # ------------------------------------------------------------------------
    
    async def send_notification(
        self,
        guild_id: str,
        message: str,
        embed: dict | None = None
    ) -> bool:
        """Envia notificação no canal configurado."""
        if not self._bot or self._status != BotStatus.CONNECTED:
            raise DiscordError(BOT_NOT_CONNECTED)
        
        config = self._guild_configs.get(guild_id)
        if not config or not config.notification_channel_id:
            raise DiscordError(f"Canal de notificação não configurado para guild {guild_id}")
        
        bot = self._require_bot()
        guild = bot.get_guild(int(guild_id))
        if not guild:
            raise DiscordError(f"Guild {guild_id} não encontrada")
        
        channel = guild.get_channel(int(config.notification_channel_id))
        if not channel or not isinstance(channel, discord.TextChannel):
            raise DiscordError("Canal de notificação inválido")
        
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
            
            if discord_embed is None:
                await channel.send(content=message)
            else:
                await channel.send(content=message, embed=discord_embed)
            return True
        except Exception as e:
            logger.error(f"Erro ao enviar notificação: {e}")
            raise DiscordError(f"Erro ao enviar: {e}") from e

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

            if discord_embed is None:
                await channel.send(content=message)
            else:
                await channel.send(content=message, embed=discord_embed)
            return True
        except Exception as e:
            logger.error(f"Erro ao enviar mensagem: {e}")
            raise DiscordError(f"Erro ao enviar: {e}") from e
    
    async def notify_match_found(
        self,
        guild_id: str,
        player_names: list[str]
    ) -> bool:
        """Notifica que partida foi encontrada."""
        embed = {
            "title": "🎮 Partida Encontrada!",
            "description": "Aceite a partida no cliente!",
            "color": "#00ff00",
            "fields": [
                {"name": "Jogadores", "value": "\n".join(player_names), "inline": False}
            ]
        }
        return await self.send_notification(guild_id, "**PARTIDA ENCONTRADA**", embed)
    
    async def notify_draft_started(
        self,
        guild_id: str,
        blue_team: list[str],
        red_team: list[str]
    ) -> bool:
        """Notifica início do draft."""
        embed = {
            "title": "📝 Draft Iniciado!",
            "description": "Escolham seus campeões!",
            "color": "#0099ff",
            "fields": [
                {"name": "🔵 Time Azul", "value": "\n".join(blue_team), "inline": True},
                {"name": "🔴 Time Vermelho", "value": "\n".join(red_team), "inline": True}
            ]
        }
        return await self.send_notification(guild_id, "", embed)
    
    # ------------------------------------------------------------------------
    # ACCOUNT LINKING
    # ------------------------------------------------------------------------
    
    def get_link(self, discord_id: str) -> DiscordLolLink | None:
        """Busca vinculação por Discord ID."""
        return self._links.get(discord_id)
    
    def get_link_by_summoner(self, summoner_name: str) -> DiscordLolLink | None:
        """Busca vinculação por nome de invocador."""
        summoner_lower = summoner_name.lower()
        for link in self._links.values():
            if link.summoner_name.lower() == summoner_lower:
                return link
        return None
    
    def add_link(self, link: DiscordLolLink) -> None:
        """Adiciona vinculação."""
        self._links[link.discord_id] = link
    
    def remove_link(self, discord_id: str) -> bool:
        """Remove vinculação."""
        if discord_id in self._links:
            del self._links[discord_id]
            return True
        return False
    
    def verify_link(self, discord_id: str, puuid: str) -> bool:
        """Verifica vinculação com PUUID."""
        link = self._links.get(discord_id)
        if link:
            self._links[discord_id] = DiscordLolLink(
                discord_id=link.discord_id,
                summoner_name=link.summoner_name,
                puuid=puuid,
                linked_at=link.linked_at,
                verified=True
            )
            return True
        return False
    
    # ------------------------------------------------------------------------
    # CONFIGURATION
    # ------------------------------------------------------------------------
    
    def set_guild_config(self, config: DiscordConfig) -> None:
        """Define configuração de um servidor."""
        self._guild_configs[config.guild_id] = config
    
    def get_guild_config(self, guild_id: str) -> DiscordConfig | None:
        """Busca configuração de um servidor."""
        return self._guild_configs.get(guild_id)
    
    def register_event_handler(self, handler: DiscordEventHandler) -> None:
        """Registra handler de eventos."""
        self._event_handlers.append(handler)
    
    def set_queue_callbacks(
        self,
        on_join: Callable[[str, str], Any] | None = None,
        on_leave: Callable[[str], Any] | None = None
    ) -> None:
        """Define callbacks para eventos de fila."""
        self._on_queue_join_callback = on_join
        self._on_queue_leave_callback = on_leave
    
    def set_link_callbacks(
        self,
        on_create: Callable[[str, str, str, bool], Any] | None = None,
        on_delete: Callable[[str], Any] | None = None,
        on_get: Callable[[str], Any] | None = None,
        on_load_all: Callable[[], Any] | None = None
    ) -> None:
        """
        Define callbacks para persistência de vínculos Discord-LoL.
        
        Args:
            on_create: Callback para criar vínculo (discord_id, discord_username, summoner_name, verified)
            on_delete: Callback para deletar vínculo (discord_id)
            on_get: Callback para buscar vínculo (discord_id) -> link ou None
            on_load_all: Callback para carregar todos os vínculos ativos -> lista de links
        """
        self._on_link_create_callback = on_create
        self._on_link_delete_callback = on_delete
        self._on_link_get_callback = on_get
        self._on_links_load_callback = on_load_all
    
    async def load_links_from_db(self) -> int:
        """
        Carrega vínculos do banco de dados para o cache em memória.
        
        Returns:
            Número de vínculos carregados
        """
        if not self._on_links_load_callback:
            logger.warning("Callback on_links_load não configurado, não é possível carregar vínculos")
            return 0
        
        try:
            links = await self._on_links_load_callback()
            count = 0
            for link in links:
                self._links[link.discord_id] = link
                count += 1
            logger.info("✅ Carregados %d vínculos Discord-LoL do banco de dados", count)
            return count
        except Exception as exc:
            logger.error("❌ Erro ao carregar vínculos do banco: %s", exc)
            return 0
    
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
            member = guild.get_member(int(uid))
            if member is None:
                result[uid] = False
            else:
                result[uid] = member.status != discord.Status.offline
        return result


# ============================================================================
# FACTORY / SINGLETON
# ============================================================================

_discord_service: DiscordService | None = None
_service_lock = asyncio.Lock()


async def get_discord_service(
    bot_token: str | None = None,
    guild_configs: dict[str, DiscordConfig] | None = None
) -> DiscordService:
    """
    Factory para obter instância do DiscordService.
    
    Singleton - retorna mesma instância após primeira criação.
    """
    global _discord_service
    
    async with _service_lock:
        if _discord_service is None:
            if not bot_token:
                raise DiscordError("Bot token é necessário para criar DiscordService")
            
            _discord_service = DiscordService(
                bot_token=bot_token,
                guild_configs=guild_configs
            )
        
        return _discord_service


async def shutdown_discord_service() -> None:
    """Desliga o serviço Discord."""
    global _discord_service
    
    async with _service_lock:
        if _discord_service:
            await _discord_service.stop()
            _discord_service = None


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
    
    async def get_lobby_members(self, _guild_id: str) -> list[DiscordUser]:
        return await self._noop_list()
    
    async def move_to_team_channel(self, _guild_id: str, _user_id: str, _team: str) -> bool:
        return await self._noop_bool(False)
    
    async def move_teams_to_channels(
        self,
        _guild_id: str,
        _blue_team_user_ids: list[str],
        _red_team_user_ids: list[str]
    ) -> dict[str, bool]:
        return await self._noop_dict()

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

    async def send_notification(self, _guild_id: str, _message: str, _embed: dict | None = None) -> bool:
        return await self._noop_bool(False)
    
    async def notify_match_found(self, _guild_id: str, _player_names: list[str]) -> bool:
        return await self._noop_bool(False)
    
    async def notify_draft_started(
        self,
        _guild_id: str,
        _blue_team: list[str],
        _red_team: list[str]
    ) -> bool:
        return await self._noop_bool(False)

    async def send_message(
        self,
        _guild_id: str,
        _channel_id: str,
        _message: str,
        _embed: dict | None = None
    ) -> bool:
        return await self._noop_bool(False)
    
    def get_link(self, _discord_id: str) -> DiscordLolLink | None:
        return None
    
    def get_link_by_summoner(self, _summoner_name: str) -> DiscordLolLink | None:
        return None
    
    def add_link(self, _link: DiscordLolLink) -> None:
        return None
    
    def remove_link(self, _discord_id: str) -> bool:
        return False
    
    def verify_link(self, _discord_id: str, _puuid: str) -> bool:
        return False
    
    def set_guild_config(self, _config: DiscordConfig) -> None:
        return None
    
    def get_guild_config(self, _guild_id: str) -> DiscordConfig | None:
        return None
    
    def register_event_handler(self, _handler: DiscordEventHandler) -> None:
        return None
    
    def set_queue_callbacks(
        self,
        _on_join: Callable[[str, str], Any] | None = None,
        _on_leave: Callable[[str], Any] | None = None
    ) -> None:
        return None
    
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
