
import logging
import grpc
from app.interfaces.admin_access import AccessDenied, require_special_user
from app.interfaces.grpc.errors import fail
from app.infrastructure.cache.concurrency import event_bus
from app.infrastructure.database.session import AsyncSessionLocal
from app.infrastructure.repositories.match_repository_impl import SQLAlchemyMatchRepository
from app.infrastructure.repositories.player_repository_impl import SQLAlchemyPlayerRepository
from app.application.services.match_service import MatchService
from app.application.services.game_monitoring_service import get_game_monitoring_service
from app.application.services.match_completion_service import MatchCompletionService
from app.application.services.match_vote_flow_service import MatchVoteFlowService
from app.application.services.special_user_service import get_special_user_service
from app.infrastructure.repositories.match_vote_repository_impl import SQLAlchemyMatchVoteRepository
from app.application.services.match_acceptance_service import get_match_acceptance_service, AcceptanceResult
from app.application.services.session_ownership_service import is_custom_session_owner
from app.domain.exceptions import (
    MatchNotFoundError,
    PlayerNotInMatchError,
    AcceptanceExpiredError,
    AcceptanceAlreadyProcessedError,
    CancelByVoteRequiredError,
    CancelVoteRegisteredError,
)
from app.interfaces.grpc.generated.lol_fazenda.gateway.v1 import match_pb2
from app.interfaces.grpc.generated.lol_fazenda.gateway.v1 import match_pb2_grpc
from app.interfaces.grpc.session_metadata import get_custom_session_id

logger = logging.getLogger(__name__)

class MatchServicer(match_pb2_grpc.MatchServiceServicer):
    """
    Implementação do serviço de Match gRPC.
    """

    async def AcceptMatch(self, request, context):
        """Aceita uma partida encontrada."""
        match_id = request.match_id
        summoner_name = request.summoner_name
        custom_session_id = get_custom_session_id(context)
        if not custom_session_id:
            context.set_code(grpc.StatusCode.INVALID_ARGUMENT)
            context.set_details("Reabra o aplicativo: a sessão dele não foi enviada.")
            return match_pb2.AcceptMatchResponse(success=False)
        
        try:
            service = get_match_acceptance_service()
            result: AcceptanceResult = await service.accept(
                match_id,
                summoner_name,
                custom_session_id=custom_session_id,
            )
            
            return match_pb2.AcceptMatchResponse(
                success=result.success,
                accepted_count=result.accepted_count,
                total_players=result.total_count
            )

        except MatchNotFoundError:
            context.set_code(grpc.StatusCode.NOT_FOUND)
            context.set_details(f"Partida {match_id} não encontrada ou expirada")
            return match_pb2.AcceptMatchResponse(success=False)
        except PlayerNotInMatchError:
            context.set_code(grpc.StatusCode.PERMISSION_DENIED)
            context.set_details(f"Invocador {summoner_name} não está nesta partida")
            return match_pb2.AcceptMatchResponse(success=False)
        except AcceptanceExpiredError:
            context.set_code(grpc.StatusCode.DEADLINE_EXCEEDED)
            context.set_details("Tempo de aceitação expirado")
            return match_pb2.AcceptMatchResponse(success=False)
        except AcceptanceAlreadyProcessedError:
             context.set_code(grpc.StatusCode.ALREADY_EXISTS)
             context.set_details("Aceitação já processada para este jogador")
             return match_pb2.AcceptMatchResponse(success=False)
        except Exception as e:
            logger.error(f"Erro ao aceitar partida: {e}", exc_info=True)
            fail(context, e)
            return match_pb2.AcceptMatchResponse(success=False)

    async def DeclineMatch(self, request, context):
        """Recusa uma partida encontrada."""
        match_id = request.match_id
        summoner_name = request.summoner_name
        custom_session_id = get_custom_session_id(context)
        if not custom_session_id:
            context.set_code(grpc.StatusCode.INVALID_ARGUMENT)
            context.set_details("Reabra o aplicativo: a sessão dele não foi enviada.")
            return match_pb2.DeclineMatchResponse(success=False)
        
        try:
            service = get_match_acceptance_service()
            await service.decline(
                match_id,
                summoner_name,
                custom_session_id=custom_session_id,
            )
            
            return match_pb2.DeclineMatchResponse(success=True)

        except MatchNotFoundError:
            context.set_code(grpc.StatusCode.NOT_FOUND)
            context.set_details(f"Partida {match_id} não encontrada ou expirada")
            return match_pb2.DeclineMatchResponse(success=False)
        except PlayerNotInMatchError:
             context.set_code(grpc.StatusCode.PERMISSION_DENIED)
             context.set_details(f"Invocador {summoner_name} não está nesta partida")
             return match_pb2.DeclineMatchResponse(success=False)
        except Exception as e:
            logger.error(f"Erro ao recusar partida: {e}", exc_info=True)
            fail(context, e)
            return match_pb2.DeclineMatchResponse(success=False)

    async def CancelMatch(self, request, context):
        """Cancela uma partida: um dos 10 dela ou quem está na lista."""
        match_id = request.match_id
        summoner_name = request.summoner_name
        reason = request.reason or "Cancelado via gRPC"
        custom_session_id = get_custom_session_id(context)
        if not custom_session_id:
            context.set_code(grpc.StatusCode.INVALID_ARGUMENT)
            context.set_details("Reabra o aplicativo: a sessão dele não foi enviada.")
            return match_pb2.CancelMatchResponse(success=False)

        async with AsyncSessionLocal() as session:
            match_repository = SQLAlchemyMatchRepository(session)
            match = await match_repository.get_by_id(match_id)
            if not match:
                context.set_code(grpc.StatusCode.NOT_FOUND)
                context.set_details(f"Partida {match_id} não encontrada")
                return match_pb2.CancelMatchResponse(success=False)
            playing = is_custom_session_owner(match, summoner_name, custom_session_id)
            await session.commit()  # solta a conexão antes de abrir a da lista (E268)
            by_admin = True
            try:
                await require_special_user(custom_session_id, summoner_name)
            except AccessDenied:
                by_admin = False
                if not playing:
                    context.set_code(grpc.StatusCode.PERMISSION_DENIED)
                    context.set_details(
                        "Só um jogador da partida ou da lista de special users pode cancelá-la."
                    )
                    return match_pb2.CancelMatchResponse(success=False)

            player_repository = SQLAlchemyPlayerRepository(session)
            service = MatchService(match_repository, player_repository)
            try:
                try:
                    await service.cancel(match_id, reason, by_admin=by_admin)
                except CancelByVoteRequiredError:
                    # em andamento o clique é um voto: app antigo e clique atrasado do draft
                    monitoring = get_game_monitoring_service()
                    vote_flow = MatchVoteFlowService(
                        match_repository=match_repository,
                        vote_repository=SQLAlchemyMatchVoteRepository(session),
                        special_user_service=get_special_user_service(session),
                        monitoring_service=monitoring,
                        player_repository=player_repository,
                        completion_service=MatchCompletionService(
                            match_repository=match_repository,
                            player_repository=player_repository,
                            monitoring_service=monitoring,
                        ),
                    )
                    await vote_flow.vote_to_cancel(match_id, summoner_name, custom_session_id)
                await session.commit()
                return match_pb2.CancelMatchResponse(success=True)
            
            except CancelVoteRegisteredError as e:  # voto já gravado: não é erro do servidor
                fail(context, e)
                return match_pb2.CancelMatchResponse(success=False)
            except MatchNotFoundError:
                await session.rollback()
                context.set_code(grpc.StatusCode.NOT_FOUND)
                context.set_details(f"Partida {match_id} não encontrada")
                return match_pb2.CancelMatchResponse(success=False)
            except Exception as e:
                await session.rollback()
                logger.error(f"Erro ao cancelar partida: {e}", exc_info=True)
                fail(context, e)
                return match_pb2.CancelMatchResponse(success=False)

    async def VoteGameId(self, request, context):
        """Recusado: `game_id` é int32 e o número do jogo do BR não cabe. O voto é por HTTP."""
        context.set_code(grpc.StatusCode.UNIMPLEMENTED)
        context.set_details("Atualize a tela do aplicativo: o voto agora vai pelo servidor web.")
        return match_pb2.VoteGameIdResponse(success=False)
