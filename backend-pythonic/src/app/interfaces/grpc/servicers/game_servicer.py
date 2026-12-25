import grpc

from app.interfaces.grpc.generated.lol_fazenda.gateway.v1 import game_pb2
from app.interfaces.grpc.generated.lol_fazenda.gateway.v1 import game_pb2_grpc

class GameServicer(game_pb2_grpc.GameServiceServicer):
    """Implementacao do servico de jogo via gRPC."""

    async def VoteWinner(self, request, context):
        """Recusado: encerrava a partida com um jogador só (E351)."""
        self._refuse(context)
        return game_pb2.VoteWinnerResponse(success=False)

    async def ReportResult(self, request, context):
        """Recusado: encerrava a partida com um jogador só (E351)."""
        self._refuse(context)
        return game_pb2.ReportResultResponse(success=False)

    @staticmethod
    def _refuse(context) -> None:
        context.set_code(grpc.StatusCode.UNIMPLEMENTED)
        context.set_details(
            "A partida encerra pelo resultado lido no LoL ou pela votação no histórico."
        )

    async def Surrender(self, request, context):
        """RPC legado sem uso no fluxo atual."""
        context.set_code(grpc.StatusCode.UNIMPLEMENTED)
        context.set_details(
            "Surrender não faz parte do fluxo atual; use cancelamento de partida em progresso"
        )
        return game_pb2.SurrenderResponse(success=False)
