"""
Unified Match Data DTO

Estrutura unificada para dados de partida em TODAS as fases:
- match_found: Aguardando aceitação
- draft: Pick/Ban em andamento
- in_game: Partida em progresso
- post_game: Partida finalizada (com dados LCU)

Esta estrutura é compatível com o UnifiedMatchDataDTO do Spring Backend
e com os dados retornados pelo LCU para exibição no histórico.
"""

from datetime import datetime
from typing import Any, Optional

from pydantic import BaseModel, Field


class DraftAction(BaseModel):
    """
    Ação individual do draft (ban ou pick).
    
    Cada partida tem 20 ações:
    - 6 bans (ban1): índices 0-5
    - 6 picks (pick1): índices 6-11
    - 4 bans (ban2): índices 12-15
    - 4 picks (pick2): índices 16-19
    """
    
    index: int = Field(..., ge=0, le=19, description="Índice da ação (0-19)")
    type: str = Field(..., description="Tipo: 'ban' ou 'pick'")
    phase: str = Field(..., description="Fase: 'ban1', 'pick1', 'ban2', 'pick2'")
    team: int = Field(..., ge=1, le=2, description="Time: 1 (blue) ou 2 (red)")
    by_player: Optional[str] = Field(None, alias="byPlayer", description="Summoner que fez a ação")
    champion_id: Optional[int] = Field(None, alias="championId", description="ID do campeão")
    champion_name: Optional[str] = Field(None, alias="championName", description="Nome do campeão")
    status: str = Field(default="pending", description="Status: 'pending', 'completed', 'skipped'")
    completed_at: Optional[int] = Field(None, alias="completedAt", description="Timestamp de conclusão (ms)")
    
    model_config = {
        "populate_by_name": True,
        "json_schema_extra": {
            "example": {
                "index": 0,
                "type": "ban",
                "phase": "ban1",
                "team": 1,
                "byPlayer": "Player1#BR1",
                "championId": 157,
                "championName": "Yasuo",
                "status": "completed",
                "completedAt": 1706300000000
            }
        }
    }


class TeamPlayer(BaseModel):
    """
    Jogador em uma partida.
    
    Contém todos os dados do jogador em qualquer fase da partida,
    incluindo dados de draft, in-game e post-game.
    """
    
    # Identificação
    player_id: Optional[int] = Field(None, alias="playerId")
    summoner_name: str = Field(..., alias="summonerName")
    game_name: Optional[str] = Field(None, alias="gameName", description="Nome antes do #")
    tag_line: Optional[str] = Field(None, alias="tagLine", description="Tag após o #")
    puuid: Optional[str] = None
    
    # Stats e ranking
    mmr: Optional[int] = None
    custom_lp: Optional[int] = Field(None, alias="customLp")
    profile_icon_id: Optional[int] = Field(None, alias="profileIconId")
    summoner_level: Optional[int] = Field(None, alias="summonerLevel")
    
    # Posicionamento na partida
    team_index: Optional[int] = Field(None, alias="teamIndex", description="0-4 (blue) ou 5-9 (red)")
    assigned_lane: Optional[str] = Field(None, alias="assignedLane", description="top, jungle, mid, bot, support")
    primary_lane: Optional[str] = Field(None, alias="primaryLane")
    secondary_lane: Optional[str] = Field(None, alias="secondaryLane")
    is_autofill: Optional[bool] = Field(None, alias="isAutofill")
    lane_badge: Optional[str] = Field(None, alias="laneBadge", description="primary, secondary, autofill")
    
    # Estado de aceitação (phase: match_found)
    acceptance_status: Optional[int] = Field(None, alias="acceptanceStatus", description="0=pending, 1=accepted, -1=declined")
    has_accepted: Optional[bool] = Field(None, alias="hasAccepted")
    
    # Dados do draft (phase: draft)
    actions: list[DraftAction] = Field(default_factory=list, description="Ações deste jogador no draft")
    champion_id: Optional[int] = Field(None, alias="championId", description="Campeão selecionado após pick")
    champion_name: Optional[str] = Field(None, alias="championName")
    has_confirmed: Optional[bool] = Field(None, alias="hasConfirmed")
    
    # Dados in-game (phase: in_game) - Compatível com LCU
    spell1_id: Optional[int] = Field(None, alias="spell1Id", description="Flash, Ignite, etc")
    spell2_id: Optional[int] = Field(None, alias="spell2Id")
    game_stats: Optional[dict[str, Any]] = Field(None, alias="gameStats", description="KDA, gold, etc")
    
    # Dados post-game (phase: post_game) - Compatível com LCU
    end_game_stats: Optional[dict[str, Any]] = Field(None, alias="endGameStats")
    mvp_score: Optional[int] = Field(None, alias="mvpScore")
    kills: Optional[int] = None
    deaths: Optional[int] = None
    assists: Optional[int] = None
    total_damage_dealt: Optional[int] = Field(None, alias="totalDamageDealt")
    gold_earned: Optional[int] = Field(None, alias="goldEarned")
    cs: Optional[int] = None
    vision_score: Optional[int] = Field(None, alias="visionScore")
    
    # Metadados flexíveis
    metadata: Optional[dict[str, Any]] = None
    
    model_config = {
        "populate_by_name": True,
    }


# Constantes para evitar duplicação de literais
SIDE_DESCRIPTION = "'blue' ou 'red'"


class Team(BaseModel):
    """Time em uma partida."""
    
    name: str = Field(..., description="'Blue Team' ou 'Red Team'")
    side: str = Field(..., description=SIDE_DESCRIPTION)
    average_mmr: Optional[int] = Field(None, alias="averageMmr")
    players: list[TeamPlayer] = Field(default_factory=list)
    
    # Dados agregados do draft
    all_bans: list[int] = Field(default_factory=list, alias="allBans", description="IDs dos campeões banidos")
    all_picks: list[int] = Field(default_factory=list, alias="allPicks", description="IDs dos campeões pickados")
    
    # Dados post-game
    win: Optional[bool] = None
    total_kills: Optional[int] = Field(None, alias="totalKills")
    total_gold: Optional[int] = Field(None, alias="totalGold")
    towers_destroyed: Optional[int] = Field(None, alias="towersDestroyed")
    dragons_killed: Optional[int] = Field(None, alias="dragonsKilled")
    barons_killed: Optional[int] = Field(None, alias="baronsKilled")
    
    # Metadados flexíveis
    metadata: Optional[dict[str, Any]] = None
    
    model_config = {
        "populate_by_name": True,
    }


class Teams(BaseModel):
    """Container para os dois times."""
    
    blue: Team
    red: Team
    
    model_config = {
        "populate_by_name": True,
    }


class UnifiedMatchData(BaseModel):
    """
    DTO unificado para dados de partida em TODAS as fases.
    
    Equivalente ao UnifiedMatchDataDTO do Spring Backend.
    Compatível com estrutura do LCU para histórico.
    
    Fases:
    - match_found: Aguardando aceitação dos 10 jogadores
    - accepted: Todos aceitaram, aguardando draft
    - draft: Pick/Ban em andamento
    - in_game: Partida iniciada no cliente LoL
    - post_game: Partida finalizada, dados do LCU disponíveis
    """
    
    # Identificação
    match_id: int = Field(..., alias="matchId")
    phase: str = Field(..., description="match_found, accepted, draft, in_game, post_game")
    status: Optional[str] = None
    created_at: Optional[int] = Field(None, alias="createdAt", description="Timestamp em ms")
    
    # MMR médio dos times
    average_mmr_team1: Optional[int] = Field(None, alias="averageMmrTeam1")
    average_mmr_team2: Optional[int] = Field(None, alias="averageMmrTeam2")
    
    # Estrutura de times (hierárquica)
    teams: Optional[Teams] = None
    
    # ========================================
    # DADOS DO DRAFT (phase: draft)
    # ========================================
    
    # Lista de todas as 20 ações do draft
    actions: list[DraftAction] = Field(default_factory=list, description="Todas as 20 ações do draft")
    phases: Optional[list[DraftAction]] = Field(None, description="Alias para actions (compatibilidade)")
    
    # Estado atual do draft
    current_action: Optional[int] = Field(None, alias="currentAction", description="Índice da ação atual (0-19)")
    current_index: Optional[int] = Field(None, alias="currentIndex", description="Alias para currentAction")
    current_player: Optional[str] = Field(None, alias="currentPlayer", description="Summoner da vez")
    current_action_type: Optional[str] = Field(None, alias="currentActionType", description="'ban' ou 'pick'")
    current_phase: Optional[str] = Field(None, alias="currentPhase", description="ban1, pick1, ban2, pick2")
    current_team: Optional[str] = Field(None, alias="currentTeam", description=SIDE_DESCRIPTION)
    
    # Timer do draft
    time_remaining: Optional[int] = Field(None, alias="timeRemaining", description="Segundos restantes")
    last_action_start_ms: Optional[int] = Field(None, alias="lastActionStartMs", description="Timestamp da última ação (ms)")
    
    # Confirmações de picks
    confirmations: Optional[dict[str, Any]] = None
    
    # ========================================
    # DADOS DE ACEITAÇÃO (phase: match_found)
    # ========================================
    
    timeout_seconds: Optional[int] = Field(None, alias="timeoutSeconds")
    accepted_count: Optional[int] = Field(None, alias="acceptedCount")
    total_players: Optional[int] = Field(None, alias="totalPlayers")
    accepted_players: Optional[list[str]] = Field(None, alias="acceptedPlayers")
    pending_players: Optional[list[str]] = Field(None, alias="pendingPlayers")
    
    # ========================================
    # DADOS IN-GAME (phase: in_game)
    # ========================================
    
    game_state: Optional[dict[str, Any]] = Field(None, alias="gameState")
    game_time: Optional[int] = Field(None, alias="gameTime", description="Tempo de jogo em segundos")
    winner: Optional[str] = Field(None, description="'blue', 'red', ou null")
    
    # Vinculação com LCU
    riot_game_id: Optional[str] = Field(None, alias="riotGameId")
    lcu_game_id: Optional[int] = Field(None, alias="lcuGameId")
    
    # ========================================
    # DADOS POST-GAME (phase: post_game)
    # ========================================
    
    winning_team: Optional[str] = Field(None, alias="winningTeam", description=SIDE_DESCRIPTION)
    final_stats: Optional[dict[str, Any]] = Field(None, alias="finalStats")
    mvp_player: Optional[str] = Field(None, alias="mvpPlayer")
    game_duration: Optional[int] = Field(None, alias="gameDuration", description="Duração em segundos")
    
    # Dados completos do LCU (histórico)
    lcu_match_data: Optional[dict[str, Any]] = Field(None, alias="lcuMatchData")
    
    # ========================================
    # LP/MMR CHANGES
    # ========================================
    
    lp_changes: Optional[dict[str, int]] = Field(None, alias="lpChanges", description="{summoner: lp_delta}")
    mmr_changes: Optional[dict[str, int]] = Field(None, alias="mmrChanges")
    
    # ========================================
    # METADADOS FLEXÍVEIS
    # ========================================
    
    metadata: Optional[dict[str, Any]] = None
    
    model_config = {
        "populate_by_name": True,
        "json_schema_extra": {
            "example": {
                "matchId": 123,
                "phase": "draft",
                "status": "draft",
                "currentIndex": 5,
                "currentPlayer": "Player1#BR1",
                "currentActionType": "ban",
                "timeRemaining": 25,
                "teams": {
                    "blue": {
                        "name": "Blue Team",
                        "side": "blue",
                        "players": []
                    },
                    "red": {
                        "name": "Red Team", 
                        "side": "red",
                        "players": []
                    }
                },
                "actions": []
            }
        }
    }
    
    def to_json_dict(self) -> dict[str, Any]:
        """Converte para dict compatível com JSON (camelCase)."""
        return self.model_dump(by_alias=True, exclude_none=True)
    
    @classmethod
    def from_json_dict(cls, data: dict[str, Any]) -> "UnifiedMatchData":
        """Cria instância a partir de dict JSON (camelCase)."""
        return cls.model_validate(data)


# ========================================
# CONSTANTES DO DRAFT
# ========================================

LANES = ["top", "jungle", "mid", "bot", "support"]

# Sequência do draft profissional (20 ações)
# team: 1=Blue, 2=Red
DRAFT_SEQUENCE = [
    # Ban Phase 1 (0-5)
    {"index": 0, "type": "ban", "phase": "ban1", "team": 1},   # Blue ban
    {"index": 1, "type": "ban", "phase": "ban1", "team": 2},   # Red ban
    {"index": 2, "type": "ban", "phase": "ban1", "team": 1},   # Blue ban
    {"index": 3, "type": "ban", "phase": "ban1", "team": 2},   # Red ban
    {"index": 4, "type": "ban", "phase": "ban1", "team": 1},   # Blue ban
    {"index": 5, "type": "ban", "phase": "ban1", "team": 2},   # Red ban
    # Pick Phase 1 (6-11)
    {"index": 6, "type": "pick", "phase": "pick1", "team": 1},  # Blue pick
    {"index": 7, "type": "pick", "phase": "pick1", "team": 2},  # Red pick
    {"index": 8, "type": "pick", "phase": "pick1", "team": 2},  # Red pick
    {"index": 9, "type": "pick", "phase": "pick1", "team": 1},  # Blue pick
    {"index": 10, "type": "pick", "phase": "pick1", "team": 1}, # Blue pick
    {"index": 11, "type": "pick", "phase": "pick1", "team": 2}, # Red pick
    # Ban Phase 2 (12-15)
    {"index": 12, "type": "ban", "phase": "ban2", "team": 2},  # Red ban
    {"index": 13, "type": "ban", "phase": "ban2", "team": 1},  # Blue ban
    {"index": 14, "type": "ban", "phase": "ban2", "team": 2},  # Red ban
    {"index": 15, "type": "ban", "phase": "ban2", "team": 1},  # Blue ban
    # Pick Phase 2 (16-19)
    {"index": 16, "type": "pick", "phase": "pick2", "team": 2}, # Red pick
    {"index": 17, "type": "pick", "phase": "pick2", "team": 1}, # Blue pick
    {"index": 18, "type": "pick", "phase": "pick2", "team": 1}, # Blue pick
    {"index": 19, "type": "pick", "phase": "pick2", "team": 2}, # Red pick
]

# Mapeamento de index → lane (qual jogador do time faz cada ação)
# Ordem: Top(0), Jungle(1), Mid(2), Bot(3), Support(4)
DRAFT_PLAYER_MAPPING = [
    # Ban Phase 1: Top, Jungle, Mid de cada time
    0, 0,  # index 0-1: Top ban
    1, 1,  # index 2-3: Jungle ban  
    2, 2,  # index 4-5: Mid ban
    # Pick Phase 1: Top, Jungle, Mid
    0, 0,  # index 6-7: Top pick
    1, 1,  # index 8-9: Jungle pick (Red-Blue invertido)
    2, 2,  # index 10-11: Mid pick
    # Ban Phase 2: Bot, Support
    3, 3,  # index 12-13: Bot ban (Red-Blue invertido)
    4, 4,  # index 14-15: Support ban
    # Pick Phase 2: Bot, Support
    3, 3,  # index 16-17: Bot pick (Red-Blue invertido)
    4, 4,  # index 18-19: Support pick
]
