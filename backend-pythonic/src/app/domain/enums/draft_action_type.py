"""
Draft Action Type Enum

Tipos de ações durante a fase de draft (pick/ban).
"""

from enum import Enum


class DraftActionType(str, Enum):
    """
    Tipos de ações no draft.
    
    Ordem do draft (snake order):
    1. BANS: Team1 bans, Team2 bans (3 cada)
    2. PICKS: T1-T2-T2-T1-T1-T2-T2-T1-T1-T2 (10 picks)
    3. BANS: Team1 bans, Team2 bans (2 cada)
    4. PICKS: Restantes
    """
    
    # Banimento de campeão
    BAN = "ban"
    
    # Seleção de campeão
    PICK = "pick"
    
    # Confirmação de seleção
    CONFIRM = "confirm"
    
    # Troca de campeão (pós-draft)
    SWAP = "swap"
    
    @property
    def is_champion_selection(self) -> bool:
        """Verifica se é uma ação que seleciona campeão."""
        return self in [DraftActionType.BAN, DraftActionType.PICK]


class DraftPhase(str, Enum):
    """
    Fases do draft.
    """
    
    # Primeira fase de bans (6 bans total)
    BAN_PHASE_1 = "ban_phase_1"
    
    # Primeira fase de picks (6 picks total)
    PICK_PHASE_1 = "pick_phase_1"
    
    # Segunda fase de bans (4 bans total)
    BAN_PHASE_2 = "ban_phase_2"
    
    # Segunda fase de picks (4 picks total)
    PICK_PHASE_2 = "pick_phase_2"
    
    # Confirmação final
    FINALIZATION = "finalization"
    
    # Draft completo
    COMPLETED = "completed"


class TeamSide(int, Enum):
    """
    Lado do time (1 = azul, 2 = vermelho).
    """
    
    BLUE = 1
    RED = 2
    
    @property
    def opposite(self) -> "TeamSide":
        """Retorna o time oposto."""
        return TeamSide.RED if self == TeamSide.BLUE else TeamSide.BLUE
