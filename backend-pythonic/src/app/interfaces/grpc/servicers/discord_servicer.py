
import logging
import grpc
from typing import cast, Optional
from app.interfaces.admin_access import deny_grpc_non_admin
from app.interfaces.grpc.errors import fail
from app.infrastructure.database.session import AsyncSessionLocal
from app.infrastructure.external.discord_setup import load_discord_setup
from app.interfaces.discord import runtime
from app.infrastructure.repositories import (
    SQLAlchemyDiscordLolLinkRepository,
)
from app.application.services.match_service import MatchService
from app.infrastructure.repositories.match_repository_impl import SQLAlchemyMatchRepository
from app.infrastructure.repositories.player_repository_impl import SQLAlchemyPlayerRepository
from app.domain.exceptions import DiscordError, MatchNotFoundError
from app.interfaces.grpc.generated.lol_fazenda.gateway.v1 import discord_pb2
from app.interfaces.grpc.generated.lol_fazenda.gateway.v1 import discord_pb2_grpc

logger = logging.getLogger(__name__)


async def _resolve_guild_id() -> Optional[str]:
    async with AsyncSessionLocal() as session:
        return (await load_discord_setup(session)).guild_id


class DiscordServicer(discord_pb2_grpc.DiscordServiceServicer):
    """
    Implementação do serviço de Discord gRPC.
    """

    async def GetStatus(self, request, context):
        """Retorna status do bot Discord."""
        try:
            service = runtime.current()
            
            if service.is_connected:
                info = await service.get_bot_info()
                return discord_pb2.GetDiscordStatusResponse(
                    ready=True,
                    bot_name=info.get("username", "")
                )
            else:
                return discord_pb2.GetDiscordStatusResponse(
                    ready=False,
                    bot_name=""
                )
        except Exception as e:
            logger.error(f"Erro ao obter status Discord: {e}", exc_info=True)
            return discord_pb2.GetDiscordStatusResponse(ready=False, bot_name="")

    async def GetOnlineUsers(self, request, context):
        """Retorna lista de usuários online no Discord."""
        try:
            guild_id = await _resolve_guild_id()
            if not guild_id:
                return discord_pb2.GetDiscordOnlineUsersResponse(users=[])
            
            service = runtime.current()
            if not service.is_connected:
                return discord_pb2.GetDiscordOnlineUsersResponse(users=[])
            
            users = await service.get_online_users(guild_id)
            
            # Converte para formato gRPC
            grpc_users = [
                discord_pb2.DiscordUser(
                    id=str(user.id),
                    username=user.username,
                    status="online"  # Simplificado
                )
                for user in users
            ]
            
            return discord_pb2.GetDiscordOnlineUsersResponse(users=grpc_users)
            
        except Exception as e:
            logger.error(f"Erro ao obter usuários online Discord: {e}", exc_info=True)
            fail(context, e)
            return discord_pb2.GetDiscordOnlineUsersResponse(users=[])

    async def MoveToTeams(self, request, context):
        """Move jogadores para canais de voz dos times."""
        if await deny_grpc_non_admin(context):
            return discord_pb2.MoveDiscordToTeamsResponse(success=False, moved_count=0)

        match_id = request.match_id
        
        if not match_id:
            context.set_code(grpc.StatusCode.INVALID_ARGUMENT)
            context.set_details("ID da partida não informado")
            return discord_pb2.MoveDiscordToTeamsResponse(success=False, moved_count=0)
        
        try:
            guild_id = await _resolve_guild_id()
            if not guild_id:
                context.set_code(grpc.StatusCode.FAILED_PRECONDITION)
                context.set_details("guild_id não configurado")
                return discord_pb2.MoveDiscordToTeamsResponse(success=False, moved_count=0)
            
            # Busca partida
            async with AsyncSessionLocal() as session:
                match_repo = SQLAlchemyMatchRepository(session)
                player_repo = SQLAlchemyPlayerRepository(session)
                match_service = MatchService(match_repo, player_repo)
                
                match = await match_service.get_by_id(match_id)
                if not match:
                    raise MatchNotFoundError(match_id)
                
                # Busca links Discord
                link_repo = SQLAlchemyDiscordLolLinkRepository(session)
                
                blue_ids: list[str] = []
                red_ids: list[str] = []
                
                for summoner_name in match.team1_players:
                    link = await link_repo.get_by_summoner_name(summoner_name)
                    if link and cast(bool, link.active):
                        blue_ids.append(cast(str, link.discord_id))
                
                for summoner_name in match.team2_players:
                    link = await link_repo.get_by_summoner_name(summoner_name)
                    if link and cast(bool, link.active):
                        red_ids.append(cast(str, link.discord_id))
            
            # Move jogadores
            service = runtime.current()
            
            results = await service.move_teams_to_channels(guild_id, blue_ids, red_ids)
            moved_count = sum(1 for success in results.values() if success)
            
            logger.info(f"[gRPC] Moveu {moved_count} jogadores para canais dos times em match {match_id}")
            
            return discord_pb2.MoveDiscordToTeamsResponse(
                success=moved_count > 0,
                moved_count=moved_count
            )
            
        except MatchNotFoundError:
            context.set_code(grpc.StatusCode.NOT_FOUND)
            context.set_details(f"Partida {match_id} não encontrada")
            return discord_pb2.MoveDiscordToTeamsResponse(success=False, moved_count=0)
        except DiscordError as e:
            context.set_code(grpc.StatusCode.FAILED_PRECONDITION)
            context.set_details(str(e))
            return discord_pb2.MoveDiscordToTeamsResponse(success=False, moved_count=0)
        except Exception as e:
            logger.error(f"Erro ao mover jogadores para times: {e}", exc_info=True)
            fail(context, e)
            return discord_pb2.MoveDiscordToTeamsResponse(success=False, moved_count=0)

    async def MoveToLobby(self, request, context):
        """Move jogadores de volta para o lobby."""
        if await deny_grpc_non_admin(context):
            return discord_pb2.MoveDiscordToLobbyResponse(success=False, moved_count=0)

        match_id = request.match_id
        
        if not match_id:
            context.set_code(grpc.StatusCode.INVALID_ARGUMENT)
            context.set_details("ID da partida não informado")
            return discord_pb2.MoveDiscordToLobbyResponse(success=False, moved_count=0)
        
        try:
            guild_id = await _resolve_guild_id()
            if not guild_id:
                context.set_code(grpc.StatusCode.FAILED_PRECONDITION)
                context.set_details("guild_id não configurado")
                return discord_pb2.MoveDiscordToLobbyResponse(success=False, moved_count=0)
            
            # Busca partida
            async with AsyncSessionLocal() as session:
                match_repo = SQLAlchemyMatchRepository(session)
                player_repo = SQLAlchemyPlayerRepository(session)
                match_service = MatchService(match_repo, player_repo)
                
                match = await match_service.get_by_id(match_id)
                if not match:
                    raise MatchNotFoundError(match_id)
                
                # Busca links Discord
                link_repo = SQLAlchemyDiscordLolLinkRepository(session)
                
                moved_count = 0
                service = runtime.current()
                
                # Move cada jogador para o lobby
                for summoner_name in match.team1_players + match.team2_players:
                    link = await link_repo.get_by_summoner_name(summoner_name)
                    if link and cast(bool, link.active):
                        discord_id = cast(str, link.discord_id)
                        try:
                            success = await service.move_to_lobby(guild_id, discord_id)
                            if success:
                                moved_count += 1
                        except DiscordError:
                            pass  # Ignora erros individuais
            
            logger.info(f"[gRPC] Moveu {moved_count} jogadores para o lobby em match {match_id}")
            
            return discord_pb2.MoveDiscordToLobbyResponse(
                success=moved_count > 0,
                moved_count=moved_count
            )
            
        except MatchNotFoundError:
            context.set_code(grpc.StatusCode.NOT_FOUND)
            context.set_details(f"Partida {match_id} não encontrada")
            return discord_pb2.MoveDiscordToLobbyResponse(success=False, moved_count=0)
        except Exception as e:
            logger.error(f"Erro ao mover jogadores para lobby: {e}", exc_info=True)
            fail(context, e)
            return discord_pb2.MoveDiscordToLobbyResponse(success=False, moved_count=0)

    async def GetVoiceChannels(self, request, context):
        """Lista canais de voz disponíveis."""
        try:
            guild_id = await _resolve_guild_id()
            if not guild_id:
                return discord_pb2.GetVoiceChannelsResponse(channels=[])
            
            service = runtime.current()
            
            channels = await service.get_voice_channels(guild_id)
            
            # Converte para formato gRPC
            grpc_channels = [
                discord_pb2.VoiceChannel(
                    id=str(channel.id),
                    name=channel.name,
                    members=[str(member.id) for member in channel.members]
                )
                for channel in channels
            ]
            
            return discord_pb2.GetVoiceChannelsResponse(channels=grpc_channels)
            
        except Exception as e:
            logger.error(f"Erro ao obter canais de voz: {e}", exc_info=True)
            fail(context, e)
            return discord_pb2.GetVoiceChannelsResponse(channels=[])
