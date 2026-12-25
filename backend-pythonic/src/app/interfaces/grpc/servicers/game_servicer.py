import logging

import grpc

from app.interfaces.grpc.errors import fail
from app.application.services.game_monitoring_service import get_game_monitoring_service
from app.application.services.match_completion_service import MatchCompletionService
from app.application.services.session_ownership_service import is_custom_session_owner
from app.domain.exceptions import (
    InvalidMatchStatusError,
    MatchNotFoundError,
    PlayerNotInMatchError,
    ValidationError,
)
from app.infrastructure.database.session import AsyncSessionLocal
from app.infrastructure.repositories.match_repository_impl import SQLAlchemyMatchRepository
from app.infrastructure.repositories.player_repository_impl import SQLAlchemyPlayerRepository
from app.interfaces.grpc.generated.lol_fazenda.gateway.v1 import game_pb2
from app.interfaces.grpc.generated.lol_fazenda.gateway.v1 import game_pb2_grpc
from app.interfaces.grpc.session_metadata import get_custom_session_id

logger = logging.getLogger(__name__)


class GameServicer(game_pb2_grpc.GameServiceServicer):
    """Implementacao do servico de jogo via gRPC."""

    async def VoteWinner(self, request, context):
        """Finaliza a partida a partir do vencedor informado."""
        return await self._complete_match(
            request=request,
            context=context,
            response_type=game_pb2.VoteWinnerResponse,
            source="grpc.vote_winner",
        )

    async def ReportResult(self, request, context):
        """Reporta resultado manual da partida."""
        return await self._complete_match(
            request=request,
            context=context,
            response_type=game_pb2.ReportResultResponse,
            source="grpc.report_result",
        )

    async def Surrender(self, request, context):
        """RPC legado sem uso no fluxo atual."""
        context.set_code(grpc.StatusCode.UNIMPLEMENTED)
        context.set_details(
            "Surrender não faz parte do fluxo atual; use cancelamento de partida em progresso"
        )
        return game_pb2.SurrenderResponse(success=False)

    async def _complete_match(self, request, context, response_type, source: str):
        summoner_name = request.summoner_name
        match_id = request.match_id
        winner = request.winner
        custom_session_id = get_custom_session_id(context)

        if not summoner_name:
            context.set_code(grpc.StatusCode.INVALID_ARGUMENT)
            context.set_details("Nome de invocador não informado")
            return response_type(success=False)

        if not match_id:
            context.set_code(grpc.StatusCode.INVALID_ARGUMENT)
            context.set_details("ID da partida não informado")
            return response_type(success=False)

        if winner not in ("blue", "red"):
            context.set_code(grpc.StatusCode.INVALID_ARGUMENT)
            context.set_details("Vencedor invalido (use 'blue' ou 'red')")
            return response_type(success=False)

        if not custom_session_id:
            context.set_code(grpc.StatusCode.INVALID_ARGUMENT)
            context.set_details("Reabra o aplicativo: a sessão dele não foi enviada.")
            return response_type(success=False)

        try:
            async with AsyncSessionLocal() as session:
                match_repository = SQLAlchemyMatchRepository(session)
                match = await match_repository.get_by_id(match_id)
                if not match:
                    raise MatchNotFoundError(match_id)
                if not is_custom_session_owner(match, summoner_name, custom_session_id):
                    raise PlayerNotInMatchError(summoner_name, match_id)

                completion_service = MatchCompletionService(
                    match_repository=match_repository,
                    player_repository=SQLAlchemyPlayerRepository(session),
                    monitoring_service=get_game_monitoring_service(),
                )
                await completion_service.complete_match(
                    match_id=match_id,
                    winner=winner,
                    reported_by=summoner_name,
                    source=source,
                )
                await session.commit()

            logger.info(
                "[gRPC] %s concluiu match %s com vencedor '%s' via %s",
                summoner_name,
                match_id,
                winner,
                source,
            )
            return response_type(success=True)
        except MatchNotFoundError:
            context.set_code(grpc.StatusCode.NOT_FOUND)
            context.set_details(f"Partida {match_id} não encontrada")
            return response_type(success=False)
        except PlayerNotInMatchError:
            context.set_code(grpc.StatusCode.PERMISSION_DENIED)
            context.set_details("Esta sessão do app não é de um jogador da partida.")
            return response_type(success=False)
        except InvalidMatchStatusError as exc:
            context.set_code(grpc.StatusCode.FAILED_PRECONDITION)
            context.set_details(str(exc))
            return response_type(success=False)
        except ValidationError as exc:
            context.set_code(grpc.StatusCode.INVALID_ARGUMENT)
            context.set_details(str(exc))
            return response_type(success=False)
        except Exception as exc:
            logger.error("Erro ao concluir partida: %s", exc, exc_info=True)
            fail(context, exc)
            return response_type(success=False)
