import logging
from functools import partial

import grpc

from app.interfaces.grpc.errors import fail
from app.domain.names import normalize_identity
from app.application.services.queue_service import QueueService, publish_queue_events
from app.domain.enums.lane import Lane
from app.domain.exceptions import (
    DiscordLinkRequiredError,
    PlayerAlreadyInQueueError,
    PlayerBusyError,
    PlayerNotFoundError,
    PlayerNotInQueueError,
)
from app.domain.schemas.queue_schema import (
    JoinQueueRequest as DomainJoinQueueRequest,
    QueueStateResponse,
)
from app.infrastructure.external.discord_setup import discord_is_configured
from app.infrastructure.database.session import AsyncSessionLocal
from app.infrastructure.repositories.discord_lol_link_repository_impl import (
    SQLAlchemyDiscordLolLinkRepository,
)
from app.infrastructure.repositories.player_repository_impl import (
    SQLAlchemyPlayerRepository,
)
from app.infrastructure.repositories.queue_player_repository_impl import (
    SQLAlchemyQueuePlayerRepository,
)
from app.interfaces.grpc.generated.lol_fazenda.gateway.v1 import queue_pb2
from app.interfaces.grpc.generated.lol_fazenda.gateway.v1 import queue_pb2_grpc
from app.interfaces.grpc.session_metadata import get_custom_session_id
from app.interfaces.discord import runtime

logger = logging.getLogger(__name__)


class QueueServicer(queue_pb2_grpc.QueueServiceServicer):
    """Implementacao do servico de fila gRPC usando repositos reais."""

    async def JoinQueue(self, request, context):
        """Entra na fila."""
        summoner_name = request.summoner_name
        custom_session_id = get_custom_session_id(context)
        if not custom_session_id:
            context.set_code(grpc.StatusCode.INVALID_ARGUMENT)
            context.set_details("Reabra o aplicativo: a sessão dele não foi enviada.")
            return queue_pb2.JoinQueueResponse(
                success=False,
                message="Reabra o aplicativo: a sessão dele não foi enviada.",
            )

        try:
            primary_lane = Lane.parse(request.primary_lane)
            secondary_lane = Lane.parse(request.secondary_lane)
        except ValueError as exc:  # nunca trocar em silêncio o que a pessoa pediu (E333)
            context.set_code(grpc.StatusCode.INVALID_ARGUMENT)
            context.set_details(str(exc))
            return queue_pb2.JoinQueueResponse(success=False, message=str(exc))

        try:
            async with AsyncSessionLocal() as session:
                service = QueueService(
                    SQLAlchemyPlayerRepository(session),
                    SQLAlchemyQueuePlayerRepository(session),
                    SQLAlchemyDiscordLolLinkRepository(session),
                    partial(discord_is_configured, session),
                    runtime.in_queue_channel,
                )
                await service.join_queue(
                    DomainJoinQueueRequest(
                        summonerName=summoner_name,
                        primaryLane=primary_lane,
                        secondaryLane=secondary_lane,
                        region=request.region or "br1",
                        customSessionId=custom_session_id,
                    )
                )
                state = await service.get_queue_state()
                position = next(
                    (
                        index + 1
                        for index, player in enumerate(state.players)
                        if normalize_identity(player.summoner_name) == normalize_identity(summoner_name)
                    ),
                    0,
                )
                await session.commit()

            await publish_queue_events(
                summoner_name=summoner_name,
                state=state,
            )

            return queue_pb2.JoinQueueResponse(
                success=True,
                message="Entrou na fila com sucesso",
                position=position,
                total_players=state.total_players,
            )
        except PlayerNotFoundError:
            context.set_code(grpc.StatusCode.NOT_FOUND)
            context.set_details(f"Invocador {summoner_name} não encontrado")
            return queue_pb2.JoinQueueResponse(success=False)
        except PlayerAlreadyInQueueError:
            context.set_code(grpc.StatusCode.ALREADY_EXISTS)
            context.set_details(f"Invocador {summoner_name} já está na fila")
            return queue_pb2.JoinQueueResponse(success=False)
        except PlayerBusyError:
            context.set_code(grpc.StatusCode.FAILED_PRECONDITION)
            context.set_details(f"Invocador {summoner_name} está em partida")
            return queue_pb2.JoinQueueResponse(success=False)
        except DiscordLinkRequiredError as exc:
            context.set_code(grpc.StatusCode.PERMISSION_DENIED)
            context.set_details(str(exc))  # o app mostra: sem vínculo, fora do canal ou bot fora
            return queue_pb2.JoinQueueResponse(success=False)
        except Exception as exc:
            logger.error("Erro ao entrar na fila: %s", exc, exc_info=True)
            fail(context, exc)
            return queue_pb2.JoinQueueResponse(success=False)

    async def LeaveQueue(self, request, context):
        """Sai da fila."""
        summoner_name = request.summoner_name
        custom_session_id = get_custom_session_id(context)
        if not custom_session_id:
            context.set_code(grpc.StatusCode.INVALID_ARGUMENT)
            context.set_details("Reabra o aplicativo: a sessão dele não foi enviada.")
            return queue_pb2.LeaveQueueResponse(
                success=False,
                message="Reabra o aplicativo: a sessão dele não foi enviada.",
            )

        try:
            async with AsyncSessionLocal() as session:
                service = QueueService(
                    SQLAlchemyPlayerRepository(session),
                    SQLAlchemyQueuePlayerRepository(session),
                    SQLAlchemyDiscordLolLinkRepository(session),
                )
                await service.leave_queue(
                    summoner_name,
                    custom_session_id=custom_session_id,
                )
                state = await service.get_queue_state()
                await session.commit()

            await publish_queue_events(
                summoner_name=summoner_name,
                state=state,
            )

            return queue_pb2.LeaveQueueResponse(
                success=True,
                message="Saiu da fila com sucesso",
            )
        except PlayerNotInQueueError:
            context.set_code(grpc.StatusCode.FAILED_PRECONDITION)
            context.set_details(f"Invocador {summoner_name} não estava na fila")
            return queue_pb2.LeaveQueueResponse(success=False)
        except Exception as exc:
            logger.error("Erro ao sair da fila: %s", exc, exc_info=True)
            fail(context, exc)
            return queue_pb2.LeaveQueueResponse(success=False)
