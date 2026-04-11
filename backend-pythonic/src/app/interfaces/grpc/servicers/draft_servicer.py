
import logging
import grpc
from app.application.services.draft_service import get_draft_service
from app.infrastructure.external.champion_service import get_champion_service
from app.application.services.draft_confirmation_service import DraftConfirmationService
from app.application.services.idempotency_service import IdempotencyService
from app.application.services.match_service import MatchService
from app.application.services.session_ownership_service import is_custom_session_owner
from app.infrastructure.repositories.idempotency_request_repository_impl import SQLAlchemyIdempotencyRequestRepository
from app.infrastructure.repositories.match_repository_impl import SQLAlchemyMatchRepository
from app.infrastructure.repositories.player_repository_impl import SQLAlchemyPlayerRepository
from app.infrastructure.database.session import AsyncSessionLocal
from app.domain.exceptions import (
    DraftNotFoundError,
    InvalidDraftActionError,
    MatchNotFoundError,
    PlayerNotInMatchError,
)
from app.interfaces.grpc.generated.lol_fazenda.gateway.v1 import draft_pb2
from app.interfaces.grpc.generated.lol_fazenda.gateway.v1 import draft_pb2_grpc
from app.interfaces.grpc.session_metadata import get_custom_session_id

logger = logging.getLogger(__name__)




class DraftServicer(draft_pb2_grpc.DraftServiceServicer):
    """
    Implementação do serviço de Draft gRPC.
    """

    async def PickChampion(self, request, context):
        """Escolhe um campeão no draft."""
        summoner_name = request.summoner_name
        match_id = request.match_id
        champion_id = request.champion_id
        custom_session_id = get_custom_session_id(context)

        if not summoner_name:
            context.set_code(grpc.StatusCode.INVALID_ARGUMENT)
            context.set_details("Nome de invocador não informado")
            return draft_pb2.PickChampionResponse(success=False, message="Nome de invocador não informado")

        if not match_id:
            context.set_code(grpc.StatusCode.INVALID_ARGUMENT)
            context.set_details("ID da partida não informado")
            return draft_pb2.PickChampionResponse(success=False, message="ID da partida não informado")

        if not champion_id:
            context.set_code(grpc.StatusCode.INVALID_ARGUMENT)
            context.set_details("ID do campeão não informado")
            return draft_pb2.PickChampionResponse(success=False, message="ID do campeão não informado")

        if not custom_session_id:
            context.set_code(grpc.StatusCode.INVALID_ARGUMENT)
            context.set_details("custom_session_id required")
            return draft_pb2.PickChampionResponse(success=False, message="custom_session_id required")

        try:
            await self._ensure_player_session_owner(
                match_id,
                summoner_name,
                custom_session_id,
            )
            draft_service = get_draft_service()
            champion_service = get_champion_service()
            
            # Busca nome do campeão
            champion = await champion_service.get_by_id(int(champion_id))
            champion_name = champion.name if champion else f"Champion_{champion_id}"

            # Processa pick
            result = await draft_service.process_pick(
                match_id=match_id,
                summoner_name=summoner_name,
                champion_id=int(champion_id),
                champion_name=champion_name,
                custom_session_id=custom_session_id,
            )

            logger.info(f"[gRPC] {summoner_name} picou campeão {champion_id} ({champion_name}) em match {match_id}")

            return draft_pb2.PickChampionResponse(
                success=True,
                message=f"Campeão {champion_name} escolhido com sucesso"
            )

        except DraftNotFoundError:
            context.set_code(grpc.StatusCode.NOT_FOUND)
            context.set_details(f"Draft não encontrado para partida {match_id}")
            return draft_pb2.PickChampionResponse(success=False, message="Draft não encontrado")
        except MatchNotFoundError:
            context.set_code(grpc.StatusCode.NOT_FOUND)
            context.set_details(f"Partida {match_id} nao encontrada")
            return draft_pb2.PickChampionResponse(success=False, message="Partida nao encontrada")
        except PlayerNotInMatchError:
            context.set_code(grpc.StatusCode.PERMISSION_DENIED)
            context.set_details("custom_session_id nao pertence ao jogador da partida")
            return draft_pb2.PickChampionResponse(success=False, message="custom_session_id invalido")
        except InvalidDraftActionError as e:
            context.set_code(grpc.StatusCode.FAILED_PRECONDITION)
            context.set_details(str(e))
            return draft_pb2.PickChampionResponse(success=False, message=str(e))
        except Exception as e:
            logger.error(f"Erro ao escolher campeão: {e}", exc_info=True)
            context.set_code(grpc.StatusCode.INTERNAL)
            context.set_details(str(e))
            return draft_pb2.PickChampionResponse(success=False, message=f"Erro interno: {str(e)}")

    async def BanChampion(self, request, context):
        """Bane um campeão no draft."""
        summoner_name = request.summoner_name
        match_id = request.match_id
        champion_id = request.champion_id
        custom_session_id = get_custom_session_id(context)

        if not summoner_name:
            context.set_code(grpc.StatusCode.INVALID_ARGUMENT)
            context.set_details("Nome de invocador não informado")
            return draft_pb2.BanChampionResponse(success=False, message="Nome de invocador não informado")

        if not match_id:
            context.set_code(grpc.StatusCode.INVALID_ARGUMENT)
            context.set_details("ID da partida não informado")
            return draft_pb2.BanChampionResponse(success=False, message="ID da partida não informado")

        if not champion_id:
            context.set_code(grpc.StatusCode.INVALID_ARGUMENT)
            context.set_details("ID do campeão não informado")
            return draft_pb2.BanChampionResponse(success=False, message="ID do campeão não informado")

        if not custom_session_id:
            context.set_code(grpc.StatusCode.INVALID_ARGUMENT)
            context.set_details("custom_session_id required")
            return draft_pb2.BanChampionResponse(success=False, message="custom_session_id required")

        try:
            await self._ensure_player_session_owner(
                match_id,
                summoner_name,
                custom_session_id,
            )
            draft_service = get_draft_service()
            champion_service = get_champion_service()
            
            # Busca nome do campeão
            champion = await champion_service.get_by_id(int(champion_id))
            champion_name = champion.name if champion else f"Champion_{champion_id}"

            # Processa ban
            result = await draft_service.process_ban(
                match_id=match_id,
                summoner_name=summoner_name,
                champion_id=int(champion_id),
                champion_name=champion_name,
                custom_session_id=custom_session_id,
            )

            logger.info(f"[gRPC] {summoner_name} baniu campeão {champion_id} ({champion_name}) em match {match_id}")

            return draft_pb2.BanChampionResponse(
                success=True,
                message=f"Campeão {champion_name} banido com sucesso"
            )

        except DraftNotFoundError:
            context.set_code(grpc.StatusCode.NOT_FOUND)
            context.set_details(f"Draft não encontrado para partida {match_id}")
            return draft_pb2.BanChampionResponse(success=False, message="Draft não encontrado")
        except MatchNotFoundError:
            context.set_code(grpc.StatusCode.NOT_FOUND)
            context.set_details(f"Partida {match_id} não encontrada")
            return draft_pb2.BanChampionResponse(success=False, message="Partida não encontrada")
        except PlayerNotInMatchError:
            context.set_code(grpc.StatusCode.PERMISSION_DENIED)
            context.set_details("custom_session_id não pertence ao jogador da partida")
            return draft_pb2.BanChampionResponse(success=False, message="custom_session_id inválido")
        except InvalidDraftActionError as e:
            context.set_code(grpc.StatusCode.FAILED_PRECONDITION)
            context.set_details(str(e))
            return draft_pb2.BanChampionResponse(success=False, message=str(e))
        except Exception as e:
            logger.error(f"Erro ao banir campeão: {e}", exc_info=True)
            context.set_code(grpc.StatusCode.INTERNAL)
            context.set_details(str(e))
            return draft_pb2.BanChampionResponse(success=False, message=f"Erro interno: {str(e)}")

    async def SelectLane(self, request, context):
        """RPC legado sem uso no fluxo atual."""
        context.set_code(grpc.StatusCode.UNIMPLEMENTED)
        context.set_details(
            "SelectLane nao faz parte do fluxo atual; as lanes sao escolhidas antes da fila"
        )
        return draft_pb2.SelectLaneResponse(success=False)

    async def ConfirmDraft(self, request, context):
        """Confirma o draft final para um jogador."""
        summoner_name = request.summoner_name
        match_id = request.match_id
        custom_session_id = get_custom_session_id(context)

        if not summoner_name:
            context.set_code(grpc.StatusCode.INVALID_ARGUMENT)
            context.set_details("Nome de invocador não informado")
            return draft_pb2.ConfirmDraftResponse(success=False)

        if not match_id:
            context.set_code(grpc.StatusCode.INVALID_ARGUMENT)
            context.set_details("ID da partida não informado")
            return draft_pb2.ConfirmDraftResponse(success=False)

        if not custom_session_id:
            context.set_code(grpc.StatusCode.INVALID_ARGUMENT)
            context.set_details("custom_session_id required")
            return draft_pb2.ConfirmDraftResponse(success=False)

        try:
            await self._ensure_player_session_owner(
                match_id,
                summoner_name,
                custom_session_id,
            )
            # Cria serviços necessários diretamente
            async with AsyncSessionLocal() as session:
                idempotency_repo = SQLAlchemyIdempotencyRequestRepository(session)
                idempotency_service = IdempotencyService(idempotency_repo)
                
                match_repo = SQLAlchemyMatchRepository(session)
                player_repo = SQLAlchemyPlayerRepository(session)
                match_service = MatchService(match_repo, player_repo)
                
                confirmation_service = DraftConfirmationService(idempotency_service, match_service)
                
                # Confirma draft
                result = await confirmation_service.confirm(
                    match_id=match_id,
                    summoner_name=summoner_name,
                    custom_session_id=custom_session_id,
                )

            logger.info(f"[gRPC] {summoner_name} confirmou draft em match {match_id} ({result.confirmed_count}/{result.total_players})")

            return draft_pb2.ConfirmDraftResponse(success=True)

        except MatchNotFoundError:
            context.set_code(grpc.StatusCode.NOT_FOUND)
            context.set_details(f"Partida {match_id} não encontrada")
            return draft_pb2.ConfirmDraftResponse(success=False)
        except PlayerNotInMatchError:
            context.set_code(grpc.StatusCode.PERMISSION_DENIED)
            context.set_details("custom_session_id não pertence ao jogador da partida")
            return draft_pb2.ConfirmDraftResponse(success=False)
        except Exception as e:
            logger.error(f"Erro ao confirmar draft: {e}", exc_info=True)
            context.set_code(grpc.StatusCode.INTERNAL)
            context.set_details(str(e))
            return draft_pb2.ConfirmDraftResponse(success=False)

    async def _ensure_player_session_owner(
        self,
        match_id: int,
        summoner_name: str,
        custom_session_id: str,
    ) -> None:
        async with AsyncSessionLocal() as session:
            match = await SQLAlchemyMatchRepository(session).get_by_id(match_id)
            if not match:
                raise MatchNotFoundError(match_id)

        if not is_custom_session_owner(match, summoner_name, custom_session_id):
            raise PlayerNotInMatchError(summoner_name, match_id)
