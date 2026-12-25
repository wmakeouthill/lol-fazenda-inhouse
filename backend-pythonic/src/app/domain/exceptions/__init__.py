"""
Domain Exceptions

Exceções customizadas do domínio para tratamento consistente de erros.
"""

from typing import Optional


class DomainError(Exception):
    """
    Exceção base do domínio.
    
    Todas as exceções de domínio devem herdar desta classe.
    """
    
    def __init__(self, message: str, code: Optional[str] = None):
        self.message = message
        self.code = code or "DOMAIN_ERROR"
        super().__init__(message)


class NotFoundError(DomainError):
    """Recurso não encontrado."""
    
    def __init__(self, message: str = "Recurso não encontrado", code: str = "NOT_FOUND"):
        super().__init__(message, code)


class ValidationError(DomainError):
    """Erro de validação de domínio."""
    
    def __init__(
        self,
        message: str,
        field: Optional[str] = None,
        code: str = "VALIDATION_ERROR"
    ):
        super().__init__(message, code)
        self.field = field


class ConflictError(DomainError):
    """Conflito de estado."""
    
    def __init__(self, message: str, code: str = "CONFLICT"):
        super().__init__(message, code)


class UnauthorizedError(DomainError):
    """Erro de autorização."""
    
    def __init__(self, message: str = "Não autorizado", code: str = "UNAUTHORIZED"):
        super().__init__(message, code)


# === Queue Exceptions ===

class PlayerAlreadyInQueueError(ConflictError):
    """Jogador já está na fila."""
    
    def __init__(self, summoner_name: str):
        super().__init__(
            f"Jogador {summoner_name} já está na fila",
            code="PLAYER_ALREADY_IN_QUEUE"
        )


class PlayerNotInQueueError(NotFoundError):
    """Jogador não está na fila."""
    
    def __init__(self, summoner_name: str):
        super().__init__(
            f"Jogador {summoner_name} não está na fila",
            code="PLAYER_NOT_IN_QUEUE"
        )


class PlayerBusyError(ConflictError):
    """Jogador está ocupado (em partida, draft, etc)."""

    _PHRASES = {
        "accepting_match": "está com uma partida para aceitar",
        "in_draft": "está no draft de uma partida",
        "in_game": "está em jogo",
    }
    
    def __init__(self, summoner_name: str, state: str):
        frase = self._PHRASES.get(str(getattr(state, "value", state)), "está em uma partida")
        super().__init__(
            f"Jogador {summoner_name} {frase}",
            code="PLAYER_BUSY"
        )


class DiscordLinkRequiredError(DomainError):
    """Jogador não tem vínculo Discord ativo."""
    
    def __init__(self, summoner_name: str):
        super().__init__(
            f"Jogador {summoner_name} precisa vincular conta Discord antes de entrar na fila: "
            "entre no canal de voz do lobby e clique em Vincular na sua linha do app",
            code="DISCORD_LINK_REQUIRED",
        )


class DiscordVoiceRequiredError(DiscordLinkRequiredError):
    """A presença no canal de voz da fila não foi confirmada (D3); a mensagem diz o motivo."""

    def __init__(self, message: str):
        DomainError.__init__(self, message, code="DISCORD_VOICE_REQUIRED")


class DiscordLinkRefused(DomainError):
    """O vínculo pedido não pode ser gravado; a mensagem diz por quê, para a pessoa."""

    def __init__(self, message: str):
        super().__init__(message, code="DISCORD_LINK_REFUSED")


# === Match Exceptions ===

class MatchNotFoundError(NotFoundError):
    """Partida não encontrada."""
    
    def __init__(self, match_id: int):
        super().__init__(
            f"Partida {match_id} não encontrada",
            code="MATCH_NOT_FOUND"
        )


class MatchAlreadyStartedError(ConflictError):
    """Partida já iniciou."""
    
    def __init__(self, match_id: int):
        super().__init__(
            f"Partida {match_id} já iniciou",
            code="MATCH_ALREADY_STARTED"
        )


class PlayerNotInMatchError(ValidationError):
    """Jogador não está na partida."""
    
    def __init__(self, summoner_name: str, match_id: int):
        super().__init__(
            f"Jogador {summoner_name} não está na partida {match_id}",
            code="PLAYER_NOT_IN_MATCH"
        )


class SessionNotOwnerError(PlayerNotInMatchError):
    """Outra sessão do app tentando agir pelo jogador (mesmo código e mesmo 403)."""

    def __init__(self, summoner_name: str, match_id: int):
        super().__init__(summoner_name, match_id)
        self.message = f"Esta sessão do app não pode agir por {summoner_name} na partida {match_id}"
        self.args = (self.message,)


class CancelByVoteRequiredError(ConflictError):
    """P24h: partida em andamento não é cancelada por um clique de jogador."""

    def __init__(self) -> None:
        super().__init__(
            "Com a partida em andamento, cancelar é por voto dos jogadores.",
            code="CANCEL_BY_VOTE",
        )


class CancelVoteRegisteredError(ConflictError):
    """O clique em cancelar virou um voto que ainda não basta (o app antigo mostra o texto)."""

    def __init__(self, votes: int, required: int) -> None:
        super().__init__(
            f"Seu voto para cancelar foi registrado: {votes} de {required}.",
            code="CANCEL_VOTE_REGISTERED",
        )


class InvalidMatchStatusError(ConflictError):
    """Status da partida não permite a operação."""
    
    def __init__(self, match_id: int, current_status: str, expected_status: str):
        super().__init__(
            "Essa ação não vale na etapa atual da partida.",
            code="INVALID_MATCH_STATUS"
        )


# === Draft Exceptions ===

class NotYourTurnError(ValidationError):
    """Não é a vez do jogador."""
    
    def __init__(self, summoner_name: str):
        super().__init__(
            f"Não é a vez de {summoner_name}",
            code="NOT_YOUR_TURN"
        )


class ChampionUnavailableError(ValidationError):
    """Campeão não está disponível."""
    
    def __init__(self, champion_name: str):
        super().__init__(
            f"Campeão {champion_name} não está disponível",
            code="CHAMPION_UNAVAILABLE"
        )


class DraftAlreadyCompleteError(ConflictError):
    """Draft já foi concluído."""
    
    def __init__(self, match_id: int):
        super().__init__(
            f"Draft da partida {match_id} já foi concluído",
            code="DRAFT_ALREADY_COMPLETE"
        )


# === Player Exceptions ===

class PlayerNotFoundError(NotFoundError):
    """Jogador não encontrado."""
    
    def __init__(self, identifier: str):
        super().__init__(
            f"Jogador não encontrado: {identifier}",
            code="PLAYER_NOT_FOUND"
        )


class PlayerAlreadyExistsError(ConflictError):
    """Jogador já existe."""
    
    def __init__(self, summoner_name: str):
        super().__init__(
            f"Jogador {summoner_name} já existe",
            code="PLAYER_ALREADY_EXISTS"
        )


# === Acceptance Exceptions ===

class AcceptanceExpiredError(ConflictError):
    """Tempo de aceitação expirou."""
    
    def __init__(self, match_id: int):
        super().__init__(
            f"Tempo de aceitação da partida {match_id} expirou",
            code="ACCEPTANCE_EXPIRED"
        )


class AcceptanceAlreadyProcessedError(ConflictError):
    """Jogador já processou sua aceitação."""
    
    def __init__(self, summoner_name: str, action: str):
        super().__init__(
            f"Jogador {summoner_name} já "
            f"{ {'accepted': 'aceitou', 'declined': 'recusou'}.get(action, action) } a partida",
            code="ACCEPTANCE_ALREADY_PROCESSED"
        )


# === Draft Exceptions (Additional) ===

class DraftNotFoundError(NotFoundError):
    """Draft não encontrado."""
    
    def __init__(self, match_id: int):
        super().__init__(
            f"Draft da partida {match_id} não encontrado",
            code="DRAFT_NOT_FOUND"
        )


class InvalidDraftActionError(ValidationError):
    """Ação de draft inválida."""
    
    def __init__(self, message: str):
        super().__init__(message, code="INVALID_DRAFT_ACTION")


class ChampionNotAvailableError(ValidationError):
    """Campeão não está disponível para seleção."""
    
    def __init__(self, champion_id: int):
        super().__init__(
            "Esse campeão já foi escolhido ou banido.",
            code="CHAMPION_NOT_AVAILABLE"
        )


# === Game Exceptions ===

class GameNotFoundError(NotFoundError):
    """Jogo não encontrado."""
    
    def __init__(self, game_id: int):
        super().__init__(
            f"Jogo {game_id} não encontrado",
            code="GAME_NOT_FOUND"
        )


class GameAlreadyFinishedError(ConflictError):
    """Jogo já foi finalizado."""
    
    def __init__(self, match_id: int):
        super().__init__(
            f"Jogo da partida {match_id} já foi finalizado",
            code="GAME_ALREADY_FINISHED"
        )


# === External Service Exceptions ===

class LcuConnectionError(DomainError):
    """Erro de conexão com LCU."""
    
    def __init__(self, message: str = "Não foi possível conectar ao cliente do LoL"):
        super().__init__(message, code="LCU_CONNECTION_ERROR")


class RiotApiError(DomainError):
    """Erro na API da Riot."""
    
    def __init__(self, message: str, status_code: int | None = None):
        super().__init__(message, code="RIOT_API_ERROR")
        self.status_code = status_code


class DiscordError(DomainError):
    """Erro no Discord."""
    
    def __init__(self, message: str):
        super().__init__(message, code="DISCORD_ERROR")
