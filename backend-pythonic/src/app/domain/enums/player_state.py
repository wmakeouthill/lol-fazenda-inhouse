"""
Player State Enum

Estados possíveis de um jogador no sistema.
Importante para controlar o que cada jogador pode fazer.
"""

from enum import Enum


class PlayerState(str, Enum):
    """
    Estados de um jogador no sistema.
    
    Transições permitidas:
    - IDLE → IN_QUEUE
    - IN_QUEUE → IDLE (saiu da fila)
    - IN_QUEUE → ACCEPTING_MATCH (partida encontrada)
    - ACCEPTING_MATCH → IN_QUEUE (partida cancelada)
    - ACCEPTING_MATCH → IN_DRAFT (todos aceitaram)
    - IN_DRAFT → IN_GAME (draft concluído)
    - IN_GAME → IDLE (partida finalizada)
    """
    
    # Jogador ocioso, pode entrar na fila
    IDLE = "idle"
    
    # Na fila de matchmaking
    IN_QUEUE = "in_queue"
    
    # Aguardando aceitar/recusar partida
    ACCEPTING_MATCH = "accepting_match"
    
    # Na fase de draft (pick/ban)
    IN_DRAFT = "in_draft"
    
    # Em partida (jogo rodando)
    IN_GAME = "in_game"
    
    # Desconectado temporariamente
    DISCONNECTED = "disconnected"
    
    @classmethod
    def get_busy_states(cls) -> list["PlayerState"]:
        """Retorna estados em que o jogador está ocupado."""
        return [cls.ACCEPTING_MATCH, cls.IN_DRAFT, cls.IN_GAME]
    
    @property
    def can_join_queue(self) -> bool:
        """Verifica se jogador pode entrar na fila."""
        return self == PlayerState.IDLE
    
    @property
    def can_leave_queue(self) -> bool:
        """Verifica se jogador pode sair da fila."""
        return self == PlayerState.IN_QUEUE
    
    @property
    def can_accept_match(self) -> bool:
        """Verifica se jogador pode aceitar partida."""
        return self == PlayerState.ACCEPTING_MATCH
    
    @property
    def can_draft(self) -> bool:
        """Verifica se jogador pode fazer ações de draft."""
        return self == PlayerState.IN_DRAFT
    
    @property
    def is_busy(self) -> bool:
        """Verifica se jogador está ocupado (não pode entrar em fila)."""
        return self in self.get_busy_states()
    
    def can_transition_to(self, new_state: "PlayerState") -> bool:
        """
        Verifica se a transição de estado é válida.
        
        Args:
            new_state: Novo estado desejado
            
        Returns:
            True se a transição é permitida
        """
        valid_transitions = {
            PlayerState.IDLE: [PlayerState.IN_QUEUE, PlayerState.DISCONNECTED],
            PlayerState.IN_QUEUE: [PlayerState.IDLE, PlayerState.ACCEPTING_MATCH, PlayerState.DISCONNECTED],
            PlayerState.ACCEPTING_MATCH: [PlayerState.IN_QUEUE, PlayerState.IN_DRAFT, PlayerState.IDLE],
            PlayerState.IN_DRAFT: [PlayerState.IN_GAME, PlayerState.IDLE],
            PlayerState.IN_GAME: [PlayerState.IDLE, PlayerState.DISCONNECTED],
            PlayerState.DISCONNECTED: [PlayerState.IDLE, PlayerState.IN_QUEUE, PlayerState.IN_GAME],
        }
        
        return new_state in valid_transitions.get(self, [])
