import logging
import grpc
from app.interfaces.grpc.errors import fail
from app.interfaces.grpc.generated.lol_fazenda.gateway.v1 import lcu_pb2
from app.interfaces.grpc.generated.lol_fazenda.gateway.v1 import lcu_pb2_grpc

logger = logging.getLogger(__name__)


class LcuProxyServicer(lcu_pb2_grpc.LcuProxyServiceServicer):
    """
    Serviço de proxy LCU gRPC, mantido só para o app antigo.

    O servidor não envia lcu_request, e o app novo não o atende (E314).
    """

    async def Request(self, request, context):
        """Legado: não usado; respostas LCU vêm via SendLcuResponse."""
        context.set_code(grpc.StatusCode.UNIMPLEMENTED)
        context.set_details("Use SendLcuResponse para enviar respostas LCU.")
        return lcu_pb2.LcuResponse()

    async def SendLcuResponse(self, request, context):
        """
        Recebe a resposta que o app antigo mandaria a um lcu_request; só registra.
        """
        try:
            logger.info(
                f"[gRPC] LCU Response recebida: request_id={request.request_id}, "
                f"status={request.status_code}, error={request.error_message or 'none'}"
            )
            # TODO: correlacionar request_id e notificar quem solicitou a requisição LCU
            return lcu_pb2.SendLcuResponseResponse(received=True)
        except Exception as e:
            logger.error("Erro ao processar SendLcuResponse: %s", e, exc_info=True)
            fail(context, e)
            return lcu_pb2.SendLcuResponseResponse(received=False)
