import logging

import grpc

from app.application.services.queue_service import QueueService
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
from app.infrastructure.cache.concurrency import event_bus
from app.infrastructure.config.settings import settings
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

logger = logging.getLogger(__name__)


class QueueServicer(queue_pb2_grpc.QueueServiceServicer):
    """Implementacao do servico de fila gRPC usando repositos reais."""

    async def JoinQueue(self, request, context):
        """Entra na fila."""
        summoner_name = request.summoner_name
        custom_session_id = get_custom_session_id(context)
        require_discord = _require_discord_validation()
        if not custom_session_id:
            context.set_code(grpc.StatusCode.INVALID_ARGUMENT)
            context.set_details("custom_session_id required")
            return queue_pb2.JoinQueueResponse(
                success=False,
                message="custom_session_id required",
            )

        try:
            async with AsyncSessionLocal() as session:
                service = QueueService(
                    SQLAlchemyPlayerRepository(session),
                    SQLAlchemyQueuePlayerRepository(session),
                    SQLAlchemyDiscordLolLinkRepository(session),
                )
                await service.join_queue(
                    DomainJoinQueueRequest(
                        summonerName=summoner_name,
                        primaryLane=_parse_lane(request.primary_lane),
                        secondaryLane=_parse_lane(request.secondary_lane),
                        region=request.region or "br1",
                        customSessionId=custom_session_id,
                    ),
                    require_discord=require_discord,
                )
                state = await service.get_queue_state()
                position = next(
                    (
                        index + 1
                        for index, player in enumerate(state.players)
                        if player.summoner_name.lower() == summoner_name.lower()
                    ),
                    0,
                )
                await session.commit()

            await _publish_queue_events(
                summoner_name=summoner_name,
                custom_session_id=custom_session_id,
                state=state,
                player_left=False,
                position=position,
            )

            return queue_pb2.JoinQueueResponse(
                success=True,
                message="Entrou na fila com sucesso",
                position=position,
                total_players=state.total_players,
            )
        except PlayerNotFoundError:
            context.set_code(grpc.StatusCode.NOT_FOUND)
            context.set_details(f"Invocador {summoner_name} nao encontrado")
            return queue_pb2.JoinQueueResponse(success=False)
        except PlayerAlreadyInQueueError:
            context.set_code(grpc.StatusCode.ALREADY_EXISTS)
            context.set_details(f"Invocador {summoner_name} ja esta na fila")
            return queue_pb2.JoinQueueResponse(success=False)
        except PlayerBusyError:
            context.set_code(grpc.StatusCode.FAILED_PRECONDITION)
            context.set_details(f"Invocador {summoner_name} esta em partida")
            return queue_pb2.JoinQueueResponse(success=False)
        except DiscordLinkRequiredError:
            context.set_code(grpc.StatusCode.PERMISSION_DENIED)
            context.set_details(
                f"Invocador {summoner_name} precisa vincular conta Discord"
            )
            return queue_pb2.JoinQueueResponse(success=False)
        except Exception as exc:
            logger.error("Erro ao entrar na fila: %s", exc, exc_info=True)
            context.set_code(grpc.StatusCode.INTERNAL)
            context.set_details(str(exc))
            return queue_pb2.JoinQueueResponse(success=False)

    async def LeaveQueue(self, request, context):
        """Sai da fila."""
        summoner_name = request.summoner_name
        custom_session_id = get_custom_session_id(context)
        if not custom_session_id:
            context.set_code(grpc.StatusCode.INVALID_ARGUMENT)
            context.set_details("custom_session_id required")
            return queue_pb2.LeaveQueueResponse(
                success=False,
                message="custom_session_id required",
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

            await _publish_queue_events(
                summoner_name=summoner_name,
                custom_session_id=custom_session_id,
                state=state,
                player_left=True,
            )

            return queue_pb2.LeaveQueueResponse(
                success=True,
                message="Saiu da fila com sucesso",
            )
        except PlayerNotInQueueError:
            context.set_code(grpc.StatusCode.FAILED_PRECONDITION)
            context.set_details(f"Invocador {summoner_name} nao estava na fila")
            return queue_pb2.LeaveQueueResponse(success=False)
        except Exception as exc:
            logger.error("Erro ao sair da fila: %s", exc, exc_info=True)
            context.set_code(grpc.StatusCode.INTERNAL)
            context.set_details(str(exc))
            return queue_pb2.LeaveQueueResponse(success=False)


def _parse_lane(raw_lane: str) -> Lane:
    try:
        return Lane(raw_lane)
    except ValueError:
        return Lane.FILL


def _require_discord_validation() -> bool:
    return bool(
        settings.DISCORD_BOT_TOKEN
        or settings.DISCORD_GUILD_ID
        or settings.DISCORD_QUEUE_CHANNEL_ID
    )


def _build_queue_players_payload(state: QueueStateResponse) -> list[dict]:
    players_data: list[dict] = []
    for index, player in enumerate(state.players, start=1):
        players_data.append(
            {
                "summonerName": player.summoner_name,
                "customSessionId": player.custom_session_id,
                "primaryLane": player.primary_lane.value,
                "secondaryLane": player.secondary_lane.value,
                "queuePosition": index,
                "joinTime": player.joined_at.isoformat(),
                "waitTimeSeconds": player.wait_time_seconds,
                "isCurrentPlayer": False,
            }
        )
    return players_data


async def _publish_queue_events(
    *,
    summoner_name: str,
    custom_session_id: str = "",
    state: QueueStateResponse,
    player_left: bool,
    position: int | None = None,
) -> None:
    queue_event = "queue.player_left" if player_left else "queue.player_joined"
    players_payload = _build_queue_players_payload(state)
    recipients = [player.summoner_name for player in state.players]
    event_recipients = sorted({summoner_name, *recipients})

    event_payload = {
        "summonerName": summoner_name,
        "queueSize": state.total_players,
        "recipients": event_recipients,
    }
    if custom_session_id:
        event_payload["customSessionId"] = custom_session_id
        event_payload["targetCustomSessionId"] = custom_session_id
    if position is not None:
        event_payload["position"] = position

    custom_session_ids = [
        player.custom_session_id
        for player in state.players
        if player.custom_session_id
    ]
    await event_bus.publish(queue_event, event_payload)
    await event_bus.publish(
        "queue.queue_update",
        {
            "players": state.total_players,
            "playersInQueue": state.total_players,
            "estimatedTime": state.average_wait_time_seconds,
            "playersList": players_payload,
            "playersInQueueList": players_payload,
            "data": players_payload,
            "isActive": True,
            "recipients": event_recipients,
            "customSessionIds": custom_session_ids,
        },
    )
