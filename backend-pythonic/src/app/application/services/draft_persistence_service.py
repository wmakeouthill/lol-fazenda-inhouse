"""
Draft Persistence Service

Serviço para persistir e recuperar dados de draft usando a estrutura unificada.
Atualiza pick_ban_data na tabela custom_matches.
"""

import logging
import time
from typing import Any, Optional

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.entities.match import Match
from app.domain.schemas.unified_match_data import (
    DRAFT_PLAYER_MAPPING,
    DRAFT_SEQUENCE,
    LANES,
    DraftAction,
    Team,
    TeamPlayer,
    Teams,
    UnifiedMatchData,
)
from app.domain.schemas.unified_match_data_mapper import UnifiedMatchDataMapper
from app.infrastructure.config.settings import settings

logger = logging.getLogger(__name__)

DRAFT_TIMEOUT_SECONDS = settings.DRAFT_ACTION_TIMEOUT_SECONDS


def _parse_summoner_name(name: str) -> tuple[str, str]:
    """Extrai gameName e tagLine de um summoner name."""
    if "#" in name:
        parts = name.split("#", 1)
        return parts[0], parts[1]
    return name, ""


def _create_team_player(name: str, index: int, is_red_team: bool = False) -> dict[str, Any]:
    """Cria estrutura de jogador para um time."""
    game_name, tag_line = _parse_summoner_name(name)
    team_index = (5 + index) if is_red_team else index
    
    return {
        "summonerName": name,
        "gameName": game_name,
        "tagLine": tag_line,
        "teamIndex": team_index,
        "assignedLane": LANES[index],
        "acceptanceStatus": 0,
        "hasAccepted": False,
        "actions": [],
        "championId": None,
        "championName": None,
    }


def _create_draft_actions(team1_summoners: list[str], team2_summoners: list[str]) -> list[dict[str, Any]]:
    """Cria lista de 20 ações do draft."""
    actions = []
    for i, seq in enumerate(DRAFT_SEQUENCE):
        lane_index = DRAFT_PLAYER_MAPPING[i]
        team = seq["team"]
        by_player = team1_summoners[lane_index] if team == 1 else team2_summoners[lane_index]
        
        actions.append({
            "index": seq["index"],
            "type": seq["type"],
            "phase": seq["phase"],
            "team": team,
            "byPlayer": by_player,
            "championId": None,
            "championName": None,
            "status": "pending",
            "completedAt": None,
        })
    return actions


class DraftPersistenceService:
    """
    Serviço para persistir dados do draft no banco de dados.
    
    Responsabilidades:
    - Criar pick_ban_data inicial quando match é criado
    - Atualizar pick_ban_data durante o draft
    - Mesclar dados do LCU após fim da partida
    - Recuperar pick_ban_data para exibição no histórico
    """
    
    def __init__(self, session: AsyncSession):
        self._session = session
    
    @staticmethod
    def _ensure_five_players(summoners: list[str], start_index: int) -> list[str]:
        """Garante que a lista tenha exatamente 5 jogadores."""
        result = list(summoners)
        while len(result) < 5:
            result.append(f"Player{start_index + len(result)}")
        return result[:5]
    
    async def create_initial_pick_ban_data(
        self,
        match_id: int,
        team1_summoners: list[str],
        team2_summoners: list[str],
        phase: str = "match_found",
    ) -> dict[str, Any]:
        """
        Cria estrutura inicial do pick_ban_data quando partida é encontrada.
        
        Args:
            match_id: ID da partida
            team1_summoners: Lista de summoner names do Blue team (5)
            team2_summoners: Lista de summoner names do Red team (5)
            phase: Fase inicial (match_found, draft)
        
        Returns:
            pick_ban_data dict criado
        """
        # Garantir 5 jogadores por time
        team1_summoners = self._ensure_five_players(team1_summoners, start_index=1)
        team2_summoners = self._ensure_five_players(team2_summoners, start_index=6)
        
        # Criar estrutura de times usando helpers
        blue_players = [_create_team_player(name, i, is_red_team=False) for i, name in enumerate(team1_summoners[:5])]
        red_players = [_create_team_player(name, i, is_red_team=True) for i, name in enumerate(team2_summoners[:5])]
        
        # Criar actions iniciais (20 ações)
        actions = _create_draft_actions(team1_summoners, team2_summoners)
        
        # Montar pick_ban_data completo
        pick_ban_data = {
            "matchId": match_id,
            "phase": phase,
            "status": phase,
            "createdAt": int(time.time() * 1000),
            "currentIndex": 0,
            "currentAction": 0,
            "currentPlayer": actions[0]["byPlayer"] if actions else None,
            "currentActionType": "ban",
            "currentPhase": "ban1",
            "currentTeam": "blue",
            "timeRemaining": DRAFT_TIMEOUT_SECONDS,
            "lastActionStartMs": int(time.time() * 1000),
            "timeoutSeconds": DRAFT_TIMEOUT_SECONDS,
            "totalPlayers": 10,
            "acceptedCount": 0,
            "acceptedPlayers": [],
            "pendingPlayers": team1_summoners[:5] + team2_summoners[:5],
            "teams": {
                "blue": {
                    "name": "Blue Team",
                    "side": "blue",
                    "players": blue_players,
                    "allBans": [],
                    "allPicks": [],
                },
                "red": {
                    "name": "Red Team",
                    "side": "red",
                    "players": red_players,
                    "allBans": [],
                    "allPicks": [],
                },
            },
            "actions": actions,
            "phases": actions,  # CRÍTICO: Frontend espera 'phases', não apenas 'actions'
        }
        
        # Salvar no banco
        await self._update_pick_ban_data(match_id, pick_ban_data)

        return pick_ban_data
    
    async def update_draft_action(
        self,
        match_id: int,
        action_index: int,
        champion_id: int,
        champion_name: Optional[str] = None,
        by_player: Optional[str] = None,
        *,
        automatic: bool = False,
    ) -> dict[str, Any]:
        """
        Atualiza uma ação do draft (pick ou ban).
        
        Args:
            match_id: ID da partida
            action_index: Índice da ação (0-19)
            champion_id: ID do campeão selecionado
            champion_name: Nome do campeão
            by_player: Summoner que fez a ação
        
        Returns:
            pick_ban_data atualizado
        """
        # Buscar pick_ban_data atual
        pick_ban_data = await self.get_pick_ban_data(match_id)
        if not pick_ban_data:
            raise ValueError(f"Match {match_id} não tem pick_ban_data")
        
        # Usar o mapper para atualizar
        pick_ban_data = UnifiedMatchDataMapper.update_draft_action(
            pick_ban_data=pick_ban_data,
            action_index=action_index,
            champion_id=champion_id,
            champion_name=champion_name,
            by_player=by_player,
        )
        
        if automatic:
            next(a for a in pick_ban_data["actions"] if a.get("index") == action_index)[
                "automatic"
            ] = True
        
        # CRÍTICO: Garantir que 'phases' está sincronizado com 'actions' (frontend espera 'phases')
        if "actions" in pick_ban_data and pick_ban_data["actions"]:
            pick_ban_data["phases"] = list(pick_ban_data["actions"])
        elif "phases" not in pick_ban_data:
            pick_ban_data["phases"] = []
        
        # Atualizar campos de estado
        pick_ban_data["currentIndex"] = action_index + 1
        pick_ban_data["currentAction"] = action_index + 1
        
        # CRÍTICO: Resetar timer para próxima ação
        pick_ban_data["timeRemaining"] = DRAFT_TIMEOUT_SECONDS
        pick_ban_data["timeoutSeconds"] = DRAFT_TIMEOUT_SECONDS
        pick_ban_data["lastActionStartMs"] = int(time.time() * 1000)
        pick_ban_data["isComplete"] = action_index + 1 >= len(DRAFT_SEQUENCE)

        if action_index + 1 < len(DRAFT_SEQUENCE):
            next_action = DRAFT_SEQUENCE[action_index + 1]
            next_lane_index = DRAFT_PLAYER_MAPPING[action_index + 1]

            # Determinar próximo jogador
            if next_action["team"] == 1:
                next_players = [p["summonerName"] for p in pick_ban_data["teams"]["blue"]["players"]]
            else:
                next_players = [p["summonerName"] for p in pick_ban_data["teams"]["red"]["players"]]

            pick_ban_data["currentPlayer"] = next_players[next_lane_index] if next_lane_index < len(next_players) else None
            pick_ban_data["currentActionType"] = next_action["type"]
            pick_ban_data["currentPhase"] = next_action["phase"]
            pick_ban_data["currentTeam"] = "blue" if next_action["team"] == 1 else "red"
        else:
            # Draft completo
            pick_ban_data["phase"] = "draft_complete"
            pick_ban_data["status"] = "draft_complete"
            pick_ban_data["currentPlayer"] = None
            pick_ban_data["currentActionType"] = None
            pick_ban_data["currentPhase"] = "completed"
            pick_ban_data["currentTeam"] = None

        # Salvar no banco
        await self._update_pick_ban_data(match_id, pick_ban_data)

        logger.info(
            "[Draft] Persistência atualizada: match_id=%s action_index=%s currentAction=%s currentPlayer=%s",
            match_id,
            action_index,
            pick_ban_data.get("currentAction"),
            pick_ban_data.get("currentPlayer"),
        )
        
        return pick_ban_data
    
    @staticmethod
    def _update_player_acceptance(pick_ban_data: dict, summoner_name: str, accepted: bool) -> None:
        """Atualiza status de aceitação de um jogador específico nos times."""
        for team_key in ["blue", "red"]:
            team = pick_ban_data.get("teams", {}).get(team_key, {})
            for player in team.get("players", []):
                if player.get("summonerName") == summoner_name:
                    player["acceptanceStatus"] = 1 if accepted else -1
                    player["hasAccepted"] = accepted
                    return
    
    @staticmethod
    def _update_acceptance_lists(pick_ban_data: dict, summoner_name: str, accepted: bool) -> None:
        """Atualiza listas de aceitos e pendentes."""
        accepted_players = pick_ban_data.get("acceptedPlayers", [])
        pending_players = pick_ban_data.get("pendingPlayers", [])
        
        if summoner_name in pending_players:
            pending_players.remove(summoner_name)
        
        if accepted and summoner_name not in accepted_players:
            accepted_players.append(summoner_name)
        
        pick_ban_data["acceptedPlayers"] = accepted_players
        pick_ban_data["pendingPlayers"] = pending_players
        pick_ban_data["acceptedCount"] = len(accepted_players)
        
        # Se todos aceitaram, mudar fase
        if len(accepted_players) >= 10:
            pick_ban_data["phase"] = "accepted"
            pick_ban_data["status"] = "accepted"
    
    async def update_acceptance(
        self,
        match_id: int,
        summoner_name: str,
        accepted: bool,
    ) -> dict[str, Any]:
        """
        Atualiza status de aceitação de um jogador.
        
        Args:
            match_id: ID da partida
            summoner_name: Nome do jogador
            accepted: Se aceitou ou recusou
        
        Returns:
            pick_ban_data atualizado
        """
        pick_ban_data = await self.get_pick_ban_data(match_id)
        if not pick_ban_data:
            raise ValueError(f"Match {match_id} não tem pick_ban_data")
        
        # Delegar para métodos auxiliares
        self._update_player_acceptance(pick_ban_data, summoner_name, accepted)
        self._update_acceptance_lists(pick_ban_data, summoner_name, accepted)
        
        # Salvar no banco
        await self._update_pick_ban_data(match_id, pick_ban_data)
        
        return pick_ban_data
    
    async def update_phase(
        self,
        match_id: int,
        new_phase: str,
    ) -> dict[str, Any]:
        """
        Atualiza a fase da partida.
        
        Args:
            match_id: ID da partida
            new_phase: Nova fase (draft, in_game, post_game)
        
        Returns:
            pick_ban_data atualizado
        """
        pick_ban_data = await self.get_pick_ban_data(match_id)
        if not pick_ban_data:
            raise ValueError(f"Match {match_id} não tem pick_ban_data")
        
        pick_ban_data["phase"] = new_phase
        pick_ban_data["status"] = new_phase
        
        if new_phase == "draft":
            pick_ban_data["lastActionStartMs"] = int(time.time() * 1000)
        
        await self._update_pick_ban_data(match_id, pick_ban_data)
        
        return pick_ban_data
    
    async def merge_lcu_data(
        self,
        match_id: int,
        lcu_match_data: dict[str, Any],
    ) -> dict[str, Any]:
        """
        Mescla dados do LCU no pick_ban_data após fim da partida.
        
        Args:
            match_id: ID da partida
            lcu_match_data: Dados completos retornados pelo LCU
        
        Returns:
            pick_ban_data atualizado com dados do LCU
        """
        pick_ban_data = await self.get_pick_ban_data(match_id)
        if not pick_ban_data:
            pick_ban_data = {}
        
        # Usar o mapper para mesclar
        pick_ban_data = UnifiedMatchDataMapper.merge_lcu_data(
            pick_ban_data=pick_ban_data,
            lcu_match_data=lcu_match_data,
        )
        
        # Salvar no banco
        await self._update_pick_ban_data(match_id, pick_ban_data)
        
        return pick_ban_data
    
    async def lock_match(self, match_id: int) -> Optional[tuple[str, dict[str, Any]]]:
        """Trava a linha da partida até o commit e devolve (status, pick_ban_data)."""
        stmt = (
            select(Match.status, Match.pick_ban_data)
            .where(Match.id == match_id)
            .with_for_update()
        )
        row = (await self._session.execute(stmt)).one_or_none()
        if row is None:
            return None
        return row[0], row[1] if isinstance(row[1], dict) else {}
    
    async def get_pick_ban_data(
        self, match_id: int, *, for_update: bool = False
    ) -> Optional[dict[str, Any]]:
        """
        Recupera pick_ban_data de uma partida.
        
        Args:
            match_id: ID da partida
        
        Returns:
            pick_ban_data dict ou None
        """
        stmt = select(Match.pick_ban_data).where(Match.id == match_id)
        if for_update:
            stmt = stmt.with_for_update()
        result = await self._session.execute(stmt)
        row = result.scalar_one_or_none()
        
        if row is None:
            return None
        
        return row if isinstance(row, dict) else None
    
    async def get_unified_match_data(self, match_id: int) -> Optional[UnifiedMatchData]:
        """
        Recupera pick_ban_data como UnifiedMatchData DTO.
        
        Args:
            match_id: ID da partida
        
        Returns:
            UnifiedMatchData ou None
        """
        pick_ban_data = await self.get_pick_ban_data(match_id)
        if not pick_ban_data:
            return None
        
        return UnifiedMatchData.from_json_dict(pick_ban_data)
    
    async def update_confirmations(
        self,
        match_id: int,
        summoner_name: str,
    ) -> dict[str, Any]:
        """
        Atualiza confirmações do draft.
        
        Args:
            match_id: ID da partida
            summoner_name: Nome do invocador que confirmou
            
        Returns:
            pick_ban_data atualizado
        """
        pick_ban_data = await self.get_pick_ban_data(match_id)
        if not pick_ban_data:
            raise ValueError(f"Match {match_id} não tem pick_ban_data")
        
        # Inicializa estrutura de confirmações se não existir
        if "confirmations" not in pick_ban_data:
            pick_ban_data["confirmations"] = []
        
        # Adiciona confirmação se ainda não confirmou
        if summoner_name not in pick_ban_data["confirmations"]:
            pick_ban_data["confirmations"].append(summoner_name)
        
        # Atualiza contadores
        confirmed_count = len(pick_ban_data["confirmations"])
        pick_ban_data["confirmedCount"] = confirmed_count
        pick_ban_data["totalPlayers"] = 10
        pick_ban_data["allConfirmed"] = confirmed_count >= 10
        
        await self._update_pick_ban_data(match_id, pick_ban_data)
        return pick_ban_data
    
    async def build_draft_results(
        self,
        match_id: int,
    ) -> dict[str, Any]:
        """
        Constrói estrutura completa de resultados do draft.
        
        Args:
            match_id: ID da partida
            
        Returns:
            Dict com team1 e team2 contendo picks completos (championId, championName, lane)
        """
        pick_ban_data = await self.get_pick_ban_data(match_id)
        if not pick_ban_data:
            raise ValueError(f"Match {match_id} não tem pick_ban_data")
        
        teams = pick_ban_data.get("teams", {})
        blue_team = teams.get("blue", {})
        red_team = teams.get("red", {})
        
        # Monta resultados do time azul
        team1_results = []
        for player in blue_team.get("players", []):
            team1_results.append({
                "summonerName": player.get("summonerName"),
                "championId": player.get("championId"),
                "championName": player.get("championName"),
                "lane": player.get("assignedLane"),
            })
        
        # Monta resultados do time vermelho
        team2_results = []
        for player in red_team.get("players", []):
            team2_results.append({
                "summonerName": player.get("summonerName"),
                "championId": player.get("championId"),
                "championName": player.get("championName"),
                "lane": player.get("assignedLane"),
            })
        
        return {
            "team1": team1_results,
            "team2": team2_results,
        }
    
    async def _update_pick_ban_data(
        self,
        match_id: int,
        pick_ban_data: dict[str, Any],
    ) -> None:
        """Atualiza pick_ban_data no banco; cada gravação soma 1 em `version`."""
        atual = await self.get_pick_ban_data(match_id, for_update=True)
        pick_ban_data["version"] = int((atual or {}).get("version") or 0) + 1
        stmt = (
            update(Match)
            .where(Match.id == match_id)
            .values(pick_ban_data=pick_ban_data)
        )
        await self._session.execute(stmt)
        await self._session.commit()


# Factory function para dependency injection
def get_draft_persistence_service(session: AsyncSession) -> DraftPersistenceService:
    """Cria instância do DraftPersistenceService."""
    return DraftPersistenceService(session)
