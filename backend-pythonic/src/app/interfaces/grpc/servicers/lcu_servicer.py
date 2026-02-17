
import logging
import grpc
import json
from typing import Dict, Optional
from app.interfaces.grpc.generated.lol_fazenda.gateway.v1 import lcu_pb2
from app.interfaces.grpc.generated.lol_fazenda.gateway.v1 import lcu_pb2_grpc

logger = logging.getLogger(__name__)


class LcuProxyServicer(lcu_pb2_grpc.LcuProxyServiceServicer):
    """
    Implementação do serviço de proxy LCU gRPC.
    
    NOTA: Este serviço é usado pelo Electron para enviar respostas de requisições LCU.
    As requisições LCU são enviadas via eventos no stream (lcu_request).
    O Electron executa a requisição localmente e responde usando este serviço.
    """
    
    def __init__(self):
        # Armazena respostas pendentes por request_id
        self._pending_responses: Dict[str, dict] = {}
        self._lock = None  # Será inicializado se necessário
    
    async def Request(self, request, context):
        """
        Recebe resposta de uma requisição LCU executada pelo Electron.
        
        Este método é chamado pelo Electron após executar uma requisição LCU
        que foi solicitada via evento no stream.
        """
        try:
            # O Electron envia a resposta aqui
            # Por enquanto, apenas logamos e retornamos sucesso
            # Em uma implementação completa, isso seria usado para notificar
            # o serviço que solicitou a requisição LCU
            
            logger.info(
                f"[gRPC] LCU Response recebida: status={request.status_code}, "
                f"error={request.error_message or 'none'}"
            )
            
            # TODO: Notificar o serviço que solicitou a requisição LCU
            # Por enquanto, apenas retornamos sucesso
            
            return lcu_pb2.LcuResponse(
                status_code=200,
                body_json=json.dumps({"received": True}),
                error_message=""
            )
            
        except Exception as e:
            logger.error(f"Erro ao processar resposta LCU: {e}", exc_info=True)
            context.set_code(grpc.StatusCode.INTERNAL)
            context.set_details(str(e))
            return lcu_pb2.LcuResponse(
                status_code=500,
                body_json="",
                error_message=str(e)
            )
