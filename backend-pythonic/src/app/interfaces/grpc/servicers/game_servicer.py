
import logging
import grpc
from app.application.services.game_monitoring_service import get_game_monitoring_service
from app.application.services.match_service import MatchService
from app.domain.enums.team_side import TeamSide
from app.infrastructure.database.session import AsyncSessionLocal
from app.infrastructure.repositories.match_repository_impl import SQLAlchemyMatchRepository
from app.infrastructure.repositories.player_repository_impl import SQLAlchemyPlayerRepository
from app.domain.exceptions import (
    MatchNotFoundError,
    PlayerNotInMatchError,
)
from app.interfaces.grpc.generated.lol_fazenda.gateway.v1 import game_pb2
from app.interfaces.grpc.generated.lol_fazenda.gateway.v1 import game_pb2_grpc

logger = logging.getLogger(__name__)


class GameServicer(game_pb2_grpc.GameServiceServicer):
    """
    Implementação do serviço de Game gRPC.
    """

    async def VoteWinner(self, request, context):
        """Vota no vencedor da partida."""
        summoner_name = request.summoner_name
        match_id = request.match_id
        winner = request.winner

        if not summoner_name:
            context.set_code(grpc.StatusCode.INVALID_ARGUMENT)
            context.set_details("Nome de invocador não informado")
            return game_pb2.VoteWinnerResponse(success=False)

        if not match_id:
            context.set_code(grpc.StatusCode.INVALID_ARGUMENT)
            context.set_details("ID da partida não informado")
            return game_pb2.VoteWinnerResponse(success=False)

        if winner not in ("blue", "red"):
            context.set_code(grpc.StatusCode.INVALID_ARGUMENT)
            context.set_details("Vencedor inválido (use 'blue' ou 'red')")
            return game_pb2.VoteWinnerResponse(success=False)

        try:
            # Usa a mesma lógica do report_result
            # VoteWinner pode ser usado para votação coletiva antes de finalizar
            # Por enquanto, implementamos como report direto
            monitoring_service = get_game_monitoring_service()
            winner_side = TeamSide.BLUE if winner == "blue" else TeamSide.RED

            # Finaliza o jogo
            await monitoring_service.finalize_game(match_id, winner_side)

            # Atualiza status da partida no banco
            async with AsyncSessionLocal() as session:
                match_service = MatchService(
                    SQLAlchemyMatchRepository(session),
                    SQLAlchemyPlayerRepository(session),
                )
                await match_service.end_match(match_id, 1 if winner == "blue" else 2)
                await session.commit()

            logger.info(f"[gRPC] {summoner_name} votou vencedor '{winner}' para match {match_id}")

            return game_pb2.VoteWinnerResponse(success=True)

        except MatchNotFoundError:
            context.set_code(grpc.StatusCode.NOT_FOUND)
            context.set_details(f"Partida {match_id} não encontrada")
            return game_pb2.VoteWinnerResponse(success=False)
        except Exception as e:
            logger.error(f"Erro ao votar vencedor: {e}", exc_info=True)
            context.set_code(grpc.StatusCode.INTERNAL)
            context.set_details(str(e))
            return game_pb2.VoteWinnerResponse(success=False)

    async def ReportResult(self, request, context):
        """Reporta resultado manual da partida."""
        summoner_name = request.summoner_name
        match_id = request.match_id
        winner = request.winner

        if not summoner_name:
            context.set_code(grpc.StatusCode.INVALID_ARGUMENT)
            context.set_details("Nome de invocador não informado")
            return game_pb2.ReportResultResponse(success=False)

        if not match_id:
            context.set_code(grpc.StatusCode.INVALID_ARGUMENT)
            context.set_details("ID da partida não informado")
            return game_pb2.ReportResultResponse(success=False)

        if winner not in ("blue", "red"):
            context.set_code(grpc.StatusCode.INVALID_ARGUMENT)
            context.set_details("Vencedor inválido (use 'blue' ou 'red')")
            return game_pb2.ReportResultResponse(success=False)

        try:
            monitoring_service = get_game_monitoring_service()
            winner_side = TeamSide.BLUE if winner == "blue" else TeamSide.RED

            # Finaliza o jogo
            await monitoring_service.finalize_game(match_id, winner_side)

            # Atualiza status da partida no banco
            async with AsyncSessionLocal() as session:
                match_service = MatchService(
                    SQLAlchemyMatchRepository(session),
                    SQLAlchemyPlayerRepository(session),
                )
                await match_service.end_match(match_id, 1 if winner == "blue" else 2)
                await session.commit()

            logger.info(f"[gRPC] {summoner_name} reportou vencedor '{winner}' para match {match_id}")

            return game_pb2.ReportResultResponse(success=True)

        except MatchNotFoundError:
            context.set_code(grpc.StatusCode.NOT_FOUND)
            context.set_details(f"Partida {match_id} não encontrada")
            return game_pb2.ReportResultResponse(success=False)
        except Exception as e:
            logger.error(f"Erro ao reportar resultado: {e}", exc_info=True)
            context.set_code(grpc.StatusCode.INTERNAL)
            context.set_details(str(e))
            return game_pb2.ReportResultResponse(success=False)

    async def Surrender(self, request, context):
        """Registra rendição de um jogador."""
        summoner_name = request.summoner_name
        match_id = request.match_id

        if not summoner_name:
            context.set_code(grpc.StatusCode.INVALID_ARGUMENT)
            context.set_details("Nome de invocador não informado")
            return game_pb2.SurrenderResponse(success=False)

        if not match_id:
            context.set_code(grpc.StatusCode.INVALID_ARGUMENT)
            context.set_details("ID da partida não informado")
            return game_pb2.SurrenderResponse(success=False)

        try:
            # TODO: Implementar lógica de surrender quando estiver disponível
            # Por enquanto, apenas registra o log
            logger.info(f"[gRPC] {summoner_name} rendeu-se em match {match_id} (não implementado)")
            
            # Em uma implementação completa, seria necessário:
            # 1. Verificar se o jogador está na partida
            # 2. Registrar a rendição
            # 3. Verificar se todos do time renderam (ou maioria)
            # 4. Finalizar partida se necessário
            
            return game_pb2.SurrenderResponse(success=True)

        except Exception as e:
            logger.error(f"Erro ao processar rendição: {e}", exc_info=True)
            context.set_code(grpc.StatusCode.INTERNAL)
            context.set_details(str(e))
            return game_pb2.SurrenderResponse(success=False)
