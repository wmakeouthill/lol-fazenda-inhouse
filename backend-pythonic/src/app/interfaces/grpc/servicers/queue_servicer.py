
import logging
import grpc
from app.infrastructure.cache.concurrency import event_bus
from app.infrastructure.database.session import AsyncSessionLocal
from app.infrastructure.repositories.player_repository_impl import SQLAlchemyPlayerRepository
from app.infrastructure.repositories.queue_player_repository_impl import SQLAlchemyQueuePlayerRepository
from app.infrastructure.repositories.discord_lol_link_repository_impl import SQLAlchemyDiscordLolLinkRepository
from app.infrastructure.repositories.mock_repositories import (
    MockPlayerRepository,
    mock_queue_repo,
    MockDiscordLolLinkRepository
)
from app.application.services.queue_service import QueueService
from app.domain.schemas.queue_schema import JoinQueueRequest as DomainJoinQueueRequest
from app.domain.enums.lane import Lane
from app.domain.exceptions import (
    PlayerAlreadyInQueueError,
    PlayerBusyError,
    PlayerNotFoundError,
    DiscordLinkRequiredError,
    PlayerNotInQueueError
)
from app.interfaces.grpc.generated.lol_fazenda.gateway.v1 import queue_pb2
from app.interfaces.grpc.generated.lol_fazenda.gateway.v1 import queue_pb2_grpc

logger = logging.getLogger(__name__)

class QueueServicer(queue_pb2_grpc.QueueServiceServicer):
    """
    Implementação do serviço de Fila gRPC.
    """

    async def JoinQueue(self, request, context):
        """Entra na fila."""
        summoner_name = request.summoner_name
        
        # async with AsyncSessionLocal() as session:
        if True: # Mock context
            # session = None
            service = QueueService(
                MockPlayerRepository(),
                mock_queue_repo,
                MockDiscordLolLinkRepository(),
            )
            
            try:
                # Mapeia enum de lanes (string -> Enum)
                try:
                    primary_lane = Lane(request.primary_lane)
                except ValueError:
                    primary_lane = Lane.FILL

                try:
                    secondary_lane = Lane(request.secondary_lane)
                except ValueError:
                    secondary_lane = Lane.FILL

                domain_request = DomainJoinQueueRequest(
                    summonerName=summoner_name,
                    primaryLane=primary_lane,
                    secondaryLane=secondary_lane,
                    region=request.region or "br1",
                )

                # TODO: Verificar se precisamos passar require_discord=False em ambiente de dev/teste local
                # Por padrão mantemos True, mas o erro será tratado
                print(f"DEBUG: repo attributes: {dir(mock_queue_repo)}")
                result = await service.join_queue(domain_request)
                
                # Obtém estado atualizado para retornar posição
                state = await service.get_queue_state()
                position = next(
                    (idx + 1 for idx, p in enumerate(state.players) if p.summoner_name.lower() == summoner_name.lower()),
                    0
                )

                # await session.commit()
                
                # Publica evento de entrada (para gRPC streams e WS legacy via EventBridge)
                await event_bus.publish("queue.player_joined", {
                    "summonerName": summoner_name,
                    "position": position,
                    "queueSize": state.total_players
                })
                
                # Também força atualização da lista de fila para todos
                players_data = [
                    {
                        "summonerName": p.summoner_name,
                        "primaryLane": p.primary_lane or "fill",
                        "secondaryLane": p.secondary_lane or "fill",
                        "queuePosition": idx + 1,
                        "joinTime": p.join_time.isoformat() if p.join_time else None
                    }
                    for idx, p in enumerate(state.players)
                ]
                # Modificado: Inclui lista de destinatários ("players") para o GrpcEventEmitter saber pra quem mandar
                all_summoners = [p.summoner_name for p in state.players]
                
                await event_bus.publish("queue.queue_update", {
                    "players": state.total_players, # Int para contagem
                    "estimatedTime": state.average_wait_time_seconds,
                    "playersList": players_data, # Dados detalhados
                    "recipients": all_summoners # Lista de str para roteamento do GrpcEventEmitter
                })

                return queue_pb2.JoinQueueResponse(
                    success=True,
                    message="Entrou na fila com sucesso",
                    position=position,
                    total_players=state.total_players
                )

            except PlayerNotFoundError:
                # await session.rollback()
                context.set_code(grpc.StatusCode.NOT_FOUND)
                context.set_details(f"Invocador {summoner_name} não encontrado")
                return queue_pb2.JoinQueueResponse(success=False)
            except PlayerAlreadyInQueueError:
                # await session.rollback()
                context.set_code(grpc.StatusCode.ALREADY_EXISTS)
                context.set_details(f"Invocador {summoner_name} já está na fila")
                return queue_pb2.JoinQueueResponse(success=False)
            except PlayerBusyError:
                # await session.rollback()
                context.set_code(grpc.StatusCode.FAILED_PRECONDITION)
                context.set_details(f"Invocador {summoner_name} está em partida")
                return queue_pb2.JoinQueueResponse(success=False)
            except DiscordLinkRequiredError:
                # await session.rollback()
                context.set_code(grpc.StatusCode.PERMISSION_DENIED)
                context.set_details(f"Invocador {summoner_name} precisa vincular conta Discord")
                return queue_pb2.JoinQueueResponse(success=False)
            except Exception as e:
                # await session.rollback()
                logger.error(f"Erro ao entrar na fila: {e}", exc_info=True)
                context.set_code(grpc.StatusCode.INTERNAL)
                context.set_details(str(e))
                return queue_pb2.JoinQueueResponse(success=False)

    async def LeaveQueue(self, request, context):
        """Sai da fila."""
        summoner_name = request.summoner_name
        
        # async with AsyncSessionLocal() as session:
        if True: # Mock context
            # session = None
            service = QueueService(
                MockPlayerRepository(),
                mock_queue_repo,
                MockDiscordLolLinkRepository(),
            )
            
            try:
                await service.leave_queue(summoner_name)
                
                # Obtém estado pós-saída
                state = await service.get_queue_state()
                
                # await session.commit()
                
                # Publica evento de saída
                await event_bus.publish("queue.player_left", {
                    "summonerName": summoner_name
                })
                
                # Atualiza total
                # Obtem lista de nomes remanescentes para broadcast
                remaining_summoners = [p.summoner_name for p in state.players]
                
                await event_bus.publish("queue.queue_update", {
                    "players": state.total_players,
                    "estimatedTime": state.average_wait_time_seconds,
                    "recipients": remaining_summoners # Roteamento
                })

                return queue_pb2.LeaveQueueResponse(
                    success=True,
                    message="Saiu da fila com sucesso"
                )

            except PlayerNotInQueueError:
                # await session.rollback()
                context.set_code(grpc.StatusCode.FAILED_PRECONDITION)
                context.set_details(f"Invocador {summoner_name} não estava na fila")
                return queue_pb2.LeaveQueueResponse(success=False)
            except Exception as e:
                # await session.rollback()
                logger.error(f"Erro ao sair da fila: {e}", exc_info=True)
                context.set_code(grpc.StatusCode.INTERNAL)
                context.set_details(str(e))
                return queue_pb2.LeaveQueueResponse(success=False)
