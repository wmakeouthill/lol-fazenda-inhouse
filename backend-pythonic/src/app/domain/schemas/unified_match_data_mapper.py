"""
Unified Match Data Mapper

Mapper para converter entre entidades e UnifiedMatchData DTO.
Equivalente ao UnifiedMatchDataMapper do Spring Backend.

Responsabilidades:
- Converter Match + players → UnifiedMatchData
- Atualizar pick_ban_data durante draft
- Mesclar dados do LCU no post_game
- Serializar/deserializar JSON
"""

import json
import time
from typing import Any, Optional

from app.domain.names import normalize_identity
from app.domain.entities.match import Match
from app.domain.entities.player import Player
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


class UnifiedMatchDataMapper:
    """
    Mapper para estrutura unificada de dados de partida.
    
    Compatível com:
    - UnifiedMatchDataDTO do Spring Backend
    - Estrutura do LCU para histórico
    - Frontend existente (camelCase)
    """
    
    @staticmethod
    def to_unified_dto(
        match: Match,
        team1_players: list[Player],
        team2_players: list[Player],
        phase: str,
    ) -> UnifiedMatchData:
        """
        Converte Match + players para UnifiedMatchData.
        
        Args:
            match: Entidade da partida
            team1_players: Lista de 5 jogadores do Blue team
            team2_players: Lista de 5 jogadores do Red team
            phase: Fase atual (match_found, draft, in_game, post_game)
        
        Returns:
            UnifiedMatchData preenchido
        """
        # Criar estrutura base
        # type: ignore usado porque Pydantic v2 aceita snake_case via populate_by_name
        dto = UnifiedMatchData(
            match_id=match.id,  # type: ignore[call-arg]
            phase=phase,
            status=match.status,
            created_at=int(match.created_at.timestamp() * 1000) if match.created_at else None,  # type: ignore[call-arg]
            average_mmr_team1=match.average_mmr_team1,  # type: ignore[call-arg]
            average_mmr_team2=match.average_mmr_team2,  # type: ignore[call-arg]
        )
        
        # Criar estrutura de times
        dto.teams = UnifiedMatchDataMapper._build_teams_structure(
            team1_players,
            team2_players,
            phase,
            match.participants_data or None,
        )
        
        # Mesclar dados existentes do pick_ban_data
        if match.pick_ban_data:
            UnifiedMatchDataMapper._merge_existing_data(dto, match.pick_ban_data)  # type: ignore[arg-type]
        
        # Popular dados específicos da fase
        if phase == "match_found":
            UnifiedMatchDataMapper._populate_match_found_data(dto, team1_players, team2_players)
        elif phase == "draft":
            UnifiedMatchDataMapper._populate_draft_data(dto, match)
        elif phase == "in_game":
            UnifiedMatchDataMapper._populate_in_game_data(dto, match)
        elif phase == "post_game":
            UnifiedMatchDataMapper._populate_post_game_data(dto, match)
        
        return dto
    
    @staticmethod
    def _build_teams_structure(
        team1_players: list[Player],
        team2_players: list[Player],
        phase: str,
        participants_data: Optional[list[dict[str, Any]]] = None,
    ) -> Teams:
        """Constrói estrutura hierárquica de times."""
        blue_team = Team(
            name="Blue Team",
            side="blue",
            players=UnifiedMatchDataMapper._build_players_list(
                team1_players, 0, phase, participants_data
            ),
            average_mmr=None,  # type: ignore[call-arg]
            total_kills=None,  # type: ignore[call-arg]
            total_gold=None,  # type: ignore[call-arg]
            towers_destroyed=None,  # type: ignore[call-arg]
            dragons_killed=None,  # type: ignore[call-arg]
            barons_killed=None,  # type: ignore[call-arg]
        )
        
        red_team = Team(
            name="Red Team",
            side="red",
            players=UnifiedMatchDataMapper._build_players_list(
                team2_players, 5, phase, participants_data
            ),
            average_mmr=None,  # type: ignore[call-arg]
            total_kills=None,  # type: ignore[call-arg]
            total_gold=None,  # type: ignore[call-arg]
            towers_destroyed=None,  # type: ignore[call-arg]
            dragons_killed=None,  # type: ignore[call-arg]
            barons_killed=None,  # type: ignore[call-arg]
        )
        
        return Teams(blue=blue_team, red=red_team)
    
    @staticmethod
    def _build_players_list(
        players: list[Player],
        start_index: int,
        phase: str,
        participants_data: Optional[list[dict[str, Any]]] = None,
    ) -> list[TeamPlayer]:
        """Constrói lista de jogadores de um time."""
        if not players:
            return []
        
        participant_by_name = UnifiedMatchDataMapper._index_participants(participants_data)

        result = []
        for i, player in enumerate(players[:5]):
            assigned_lane = LANES[i] if i < len(LANES) else "support"

            participant = participant_by_name.get(normalize_identity(player.summoner_name))
            primary_lane, secondary_lane = UnifiedMatchDataMapper._get_participant_lanes(
                player.summoner_name,
                participant_by_name,
            )

            is_autofill = UnifiedMatchDataMapper._determine_autofill(
                assigned_lane,
                primary_lane=primary_lane,
                secondary_lane=secondary_lane,
            )
            lane_badge = UnifiedMatchDataMapper._determine_lane_badge(
                assigned_lane,
                primary_lane=primary_lane,
                secondary_lane=secondary_lane,
            )
            
            # Separar gameName e tagLine
            summoner_name = player.summoner_name or ""
            name_parts = summoner_name.split("#", 1) if "#" in summoner_name else [summoner_name, ""]
            
            team_player = TeamPlayer(
                player_id=player.id,  # type: ignore[call-arg]
                summoner_name=summoner_name,  # type: ignore[call-arg]
                game_name=name_parts[0],  # type: ignore[call-arg]
                tag_line=name_parts[1] if len(name_parts) > 1 else "",  # type: ignore[call-arg]
                mmr=player.custom_mmr or player.current_mmr,  # type: ignore[call-arg]
                custom_lp=player.custom_lp,  # type: ignore[call-arg]
                profile_icon_id=29,  # Default icon - player não tem esse campo  # type: ignore[call-arg]
                summoner_level=None,  # Player não tem esse campo  # type: ignore[call-arg]
                team_index=start_index + i,  # type: ignore[call-arg]
                assigned_lane=assigned_lane,  # type: ignore[call-arg]
                primary_lane=primary_lane,  # type: ignore[call-arg]
                secondary_lane=secondary_lane,  # type: ignore[call-arg]
                is_autofill=is_autofill,  # type: ignore[call-arg]
                lane_badge=lane_badge,  # type: ignore[call-arg]
                acceptance_status=0,  # Pending por padrão  # type: ignore[call-arg]
                has_accepted=False,  # type: ignore[call-arg]
                metadata=participant.get("metadata") if participant else None,  # type: ignore[call-arg]
            )
            
            result.append(team_player)
        
        return result

    @staticmethod
    def _index_participants(
        participants_data: Optional[list[dict[str, Any]]],
    ) -> dict[str, dict[str, Any]]:
        """Cria índice rápido dos dados de participantes por summoner."""
        participant_by_name: dict[str, dict[str, Any]] = {}
        for participant in participants_data or []:
            name = participant.get("summonerName") or participant.get("summoner_name")
            if name:
                participant_by_name[normalize_identity(name)] = participant
        return participant_by_name

    @staticmethod
    def _get_participant_lanes(
        summoner_name: str,
        participant_by_name: dict[str, dict[str, Any]],
    ) -> tuple[Optional[str], Optional[str]]:
        """Obtém lanes preferidas a partir dos dados do participante."""
        participant = participant_by_name.get(normalize_identity(summoner_name))
        if not participant:
            return None, None
        primary_lane = participant.get("primaryLane") or participant.get("primary_lane")
        secondary_lane = participant.get("secondaryLane") or participant.get("secondary_lane")
        return primary_lane, secondary_lane
    
    @staticmethod
    def _determine_autofill(
        assigned_lane: str,
        primary_lane: str | None = None,
        secondary_lane: str | None = None,
    ) -> bool:
        """
        Determina se jogador está em autofill.
        
        Args:
            assigned_lane: Lane atribuída na partida
            primary_lane: Lane primária preferida (de QueuePlayer)
            secondary_lane: Lane secundária preferida (de QueuePlayer)
        
        Returns:
            True se está em autofill, False caso contrário
        """
        if not assigned_lane or not primary_lane:
            return False
        
        primary = primary_lane.lower()
        secondary = (secondary_lane or "").lower()
        assigned = assigned_lane.lower()
        if assigned == "bot":
            assigned = "adc"
        
        return assigned != primary and assigned != secondary
    
    @staticmethod
    def _determine_lane_badge(
        assigned_lane: str,
        primary_lane: str | None = None,
        secondary_lane: str | None = None,
    ) -> str:
        """
        Determina badge da lane (primary, secondary, autofill).
        
        Args:
            assigned_lane: Lane atribuída na partida
            primary_lane: Lane primária preferida (de QueuePlayer)
            secondary_lane: Lane secundária preferida (de QueuePlayer)
        
        Returns:
            Badge: "primary", "secondary" ou "autofill"
        """
        if not assigned_lane or not primary_lane:
            return "autofill"
        
        primary = primary_lane.lower()
        secondary = (secondary_lane or "").lower()
        assigned = assigned_lane.lower()
        if assigned == "bot":
            assigned = "adc"
        
        if assigned == primary:
            return "primary"
        if assigned == secondary:
            return "secondary"
        return "autofill"
    
    @staticmethod
    def _merge_existing_data(dto: UnifiedMatchData, pick_ban_data: dict) -> None:
        """Mescla dados existentes do pick_ban_data no DTO."""
        if not pick_ban_data:
            return
        
        # Mapeamento de campos simples (source -> attr_name)
        simple_fields = {
            "currentPlayer": "current_player",
            "currentActionType": "current_action_type",
            "currentPhase": "current_phase",
            "currentTeam": "current_team",
            "timeRemaining": "time_remaining",
            "lastActionStartMs": "last_action_start_ms",
            "acceptedCount": "accepted_count",
            "acceptedPlayers": "accepted_players",
            "pendingPlayers": "pending_players",
            "riotGameId": "riot_game_id",
            "lcuGameId": "lcu_game_id",
            "lpChanges": "lp_changes",
        }
        
        for source_key, attr_name in simple_fields.items():
            if source_key in pick_ban_data:
                setattr(dto, attr_name, pick_ban_data[source_key])
        
        # currentIndex precisa atualizar dois campos
        if "currentIndex" in pick_ban_data:
            dto.current_index = pick_ban_data["currentIndex"]
            dto.current_action = dto.current_index
        
        # Actions existentes (requer conversão)
        if "actions" in pick_ban_data and isinstance(pick_ban_data["actions"], list):
            dto.actions = [
                DraftAction.model_validate(action) 
                for action in pick_ban_data["actions"]
            ]
        
        # Vinculação LCU
        if "riotGameId" in pick_ban_data:
            dto.riot_game_id = pick_ban_data["riotGameId"]
        
        if "lcuGameId" in pick_ban_data:
            dto.lcu_game_id = pick_ban_data["lcuGameId"]
        
        # LP changes
        if "lpChanges" in pick_ban_data:
            dto.lp_changes = pick_ban_data["lpChanges"]
    
    @staticmethod
    def _populate_match_found_data(
        dto: UnifiedMatchData,
        team1_players: list[Player],
        team2_players: list[Player],
    ) -> None:
        """Popula dados específicos da fase match_found."""
        dto.timeout_seconds = 30
        dto.total_players = 10
        dto.accepted_count = 0
        dto.accepted_players = []
        dto.pending_players = [
            p.summoner_name for p in (team1_players + team2_players)
        ]
        
        # Criar actions iniciais vazias (20 ações)
        dto.actions = UnifiedMatchDataMapper.create_initial_draft_actions(
            team1_players, team2_players
        )
    
    @staticmethod
    def _populate_draft_data(dto: UnifiedMatchData, match: Match) -> None:
        """Popula dados específicos da fase draft."""
        if dto.current_index is not None:
            dto.current_action = dto.current_index
        
        if dto.actions:
            dto.phases = dto.actions
    
    @staticmethod
    def _populate_in_game_data(dto: UnifiedMatchData, match: Match) -> None:
        """Popula dados específicos da fase in_game."""
        dto.game_state = {}
        
        if match.riot_game_id:
            dto.riot_game_id = match.riot_game_id
    
    @staticmethod
    def _populate_post_game_data(dto: UnifiedMatchData, match: Match) -> None:
        """Popula dados específicos da fase post_game."""
        dto.final_stats = {}
        
        if match.winner_team:
            dto.winning_team = "blue" if match.winner_team == 1 else "red"
        
        if match.lcu_match_data:
            dto.lcu_match_data = match.lcu_match_data
        
        if match.lp_changes:
            dto.lp_changes = match.lp_changes
        
        if match.duration:
            dto.game_duration = match.duration
    
    @staticmethod
    def create_initial_draft_actions(
        team1_players: list[Player],
        team2_players: list[Player],
    ) -> list[DraftAction]:
        """
        Cria as 20 actions iniciais do draft.
        
        Baseado na sequência do draft profissional.
        """
        actions = []
        
        # Criar lista de summoner names na ordem (por lane)
        team1_names = [p.summoner_name for p in team1_players[:5]]
        team2_names = [p.summoner_name for p in team2_players[:5]]
        
        # Preencher com placeholders se necessário
        while len(team1_names) < 5:
            team1_names.append(f"Player{len(team1_names) + 1}")
        while len(team2_names) < 5:
            team2_names.append(f"Player{len(team2_names) + 6}")
        
        for i, seq in enumerate(DRAFT_SEQUENCE):
            # Determinar qual jogador faz esta ação
            lane_index = DRAFT_PLAYER_MAPPING[i]
            team = seq["team"]
            
            if team == 1:
                by_player = team1_names[lane_index]
            else:
                by_player = team2_names[lane_index]
            
            action = DraftAction(
                index=seq["index"],
                type=seq["type"],
                phase=seq["phase"],
                team=team,
                byPlayer=by_player,
                championId=None,
                championName=None,
                status="pending",
                completedAt=None,
            )
            
            actions.append(action)
        
        return actions
    
    @staticmethod
    def update_draft_action(
        pick_ban_data: dict,
        action_index: int,
        champion_id: int,
        champion_name: Optional[str] = None,
        by_player: Optional[str] = None,
    ) -> dict:
        """
        Atualiza uma ação do draft no pick_ban_data.
        
        Args:
            pick_ban_data: Dict atual do pick_ban_data
            action_index: Índice da ação (0-19)
            champion_id: ID do campeão selecionado
            champion_name: Nome do campeão
            by_player: Summoner que fez a ação (opcional, mantém o existente)
        
        Returns:
            pick_ban_data atualizado
        """
        if not pick_ban_data:
            pick_ban_data = {}
        
        # Garantir que actions existe
        if "actions" not in pick_ban_data:
            pick_ban_data["actions"] = []
        
        actions = pick_ban_data["actions"]
        
        # Encontrar ou criar a action
        action_found = False
        for action in actions:
            if action.get("index") == action_index:
                action["championId"] = champion_id
                action["championName"] = champion_name
                action["status"] = "completed"
                action["completedAt"] = int(time.time() * 1000)
                if by_player:
                    action["byPlayer"] = by_player
                action_found = True
                break
        
        if not action_found:
            # Criar nova action baseada na sequência
            if action_index < len(DRAFT_SEQUENCE):
                seq = DRAFT_SEQUENCE[action_index]
                new_action = {
                    "index": action_index,
                    "type": seq["type"],
                    "phase": seq["phase"],
                    "team": seq["team"],
                    "byPlayer": by_player,
                    "championId": champion_id,
                    "championName": champion_name,
                    "status": "completed",
                    "completedAt": int(time.time() * 1000),
                }
                actions.append(new_action)
                actions.sort(key=lambda x: x.get("index", 0))
        
        # Atualizar currentIndex
        pick_ban_data["currentIndex"] = action_index + 1
        pick_ban_data["lastActionStartMs"] = int(time.time() * 1000)
        
        # Atualizar teams.blue/red.allBans e allPicks
        UnifiedMatchDataMapper._update_team_aggregates(pick_ban_data)
        
        # Atualizar players[].actions
        UnifiedMatchDataMapper._update_player_actions(pick_ban_data, action_index, champion_id, champion_name, by_player)
        
        return pick_ban_data
    
    @staticmethod
    def replace_champion(
        pick_ban_data: dict, action: dict, champion_id: int, champion_name: Optional[str]
    ) -> None:
        """Troca o campeão de uma ação já feita em todos os lugares que a tela lê."""
        action["championId"] = champion_id
        action["championName"] = champion_name
        action.pop("automatic", None)  # agora foi o jogador que escolheu
        UnifiedMatchDataMapper._update_team_aggregates(pick_ban_data)
        UnifiedMatchDataMapper._update_player_actions(
            pick_ban_data, action["index"], champion_id, champion_name, action.get("byPlayer")
        )
        pick_ban_data["phases"] = list(pick_ban_data["actions"])

    @staticmethod
    def _categorize_action(action: dict) -> Optional[tuple[str, int, int]]:
        """Categoriza uma ação retornando (tipo, team, champion_id) ou None se inválida."""
        if action.get("status") != "completed" or not action.get("championId"):
            return None
        return (action.get("type", "pick"), action.get("team", 1), action["championId"])
    
    @staticmethod
    def _update_team_aggregates(pick_ban_data: dict) -> None:
        """Atualiza allBans e allPicks nos teams."""
        if "teams" not in pick_ban_data or "actions" not in pick_ban_data:
            return
        
        # Acumuladores por time e tipo
        aggregates = {"blue": {"bans": [], "picks": []}, "red": {"bans": [], "picks": []}}
        
        for action in pick_ban_data["actions"]:
            categorized = UnifiedMatchDataMapper._categorize_action(action)
            if not categorized:
                continue
                
            action_type, team, champion_id = categorized
            team_key = "blue" if team == 1 else "red"
            list_key = "bans" if action_type == "ban" else "picks"
            aggregates[team_key][list_key].append(champion_id)
        
        # Aplicar aos times
        teams = pick_ban_data["teams"]
        for team_key in ["blue", "red"]:
            if team_key in teams:
                teams[team_key]["allBans"] = aggregates[team_key]["bans"]
                teams[team_key]["allPicks"] = aggregates[team_key]["picks"]
    
    @staticmethod
    def _update_player_actions(
        pick_ban_data: dict,
        action_index: int,
        champion_id: int,
        champion_name: Optional[str],
        by_player: Optional[str],
    ) -> None:
        """Atualiza actions no jogador específico."""
        if "teams" not in pick_ban_data or not by_player:
            return
        
        player = UnifiedMatchDataMapper._find_player_by_name(pick_ban_data, by_player)
        if not player:
            return
        
        # Garantir lista de actions
        if "actions" not in player:
            player["actions"] = []
        
        # Atualizar ou criar action
        UnifiedMatchDataMapper._upsert_player_action(
            player, action_index, champion_id, champion_name
        )
        
        # Se for pick, atualizar championId/championName do jogador
        if action_index < len(DRAFT_SEQUENCE) and DRAFT_SEQUENCE[action_index]["type"] == "pick":
            player["championId"] = champion_id
            player["championName"] = champion_name
    
    @staticmethod
    def _find_player_by_name(pick_ban_data: dict, summoner_name: str) -> Optional[dict]:
        """Encontra um jogador pelo summoner name nos times."""
        for team_key in ["blue", "red"]:
            team = pick_ban_data.get("teams", {}).get(team_key, {})
            for player in team.get("players", []):
                if player.get("summonerName") == summoner_name:
                    return player
        return None
    
    @staticmethod
    def _upsert_player_action(
        player: dict, 
        action_index: int, 
        champion_id: int, 
        champion_name: Optional[str]
    ) -> None:
        """Atualiza ou insere uma action para um jogador."""
        completed_at = int(time.time() * 1000)
        
        # Tentar atualizar action existente
        for action in player.get("actions", []):
            if action.get("index") == action_index:
                action.update({
                    "championId": champion_id,
                    "championName": champion_name,
                    "status": "completed",
                    "completedAt": completed_at,
                })
                return
        
        # Criar nova action se não existir
        if action_index < len(DRAFT_SEQUENCE):
            seq = DRAFT_SEQUENCE[action_index]
            player["actions"].append({
                "index": action_index,
                "type": seq["type"],
                "phase": seq["phase"],
                "championId": champion_id,
                "championName": champion_name,
                "status": "completed",
                "completedAt": completed_at,
            })
    
    @staticmethod
    def merge_lcu_data(
        pick_ban_data: dict,
        lcu_match_data: dict,
    ) -> dict:
        """
        Mescla dados do LCU no pick_ban_data após fim da partida.
        
        Args:
            pick_ban_data: Dict atual do pick_ban_data
            lcu_match_data: Dados completos retornados pelo LCU
        
        Returns:
            pick_ban_data atualizado com dados do LCU
        """
        if not pick_ban_data:
            pick_ban_data = {}
        
        if not lcu_match_data:
            return pick_ban_data
        
        # Atualizar fase para post_game
        pick_ban_data["phase"] = "post_game"
        pick_ban_data["status"] = "completed"
        
        # Vincular com LCU
        if "gameId" in lcu_match_data:
            pick_ban_data["lcuGameId"] = lcu_match_data["gameId"]
        
        if "gameCreation" in lcu_match_data:
            pick_ban_data["gameCreation"] = lcu_match_data["gameCreation"]
        
        if "gameDuration" in lcu_match_data:
            pick_ban_data["gameDuration"] = lcu_match_data["gameDuration"]
        
        # Guardar dados completos do LCU
        pick_ban_data["lcuMatchData"] = lcu_match_data
        
        # Extrair stats dos participantes
        participants = lcu_match_data.get("participants", [])
        if participants and "teams" in pick_ban_data:
            UnifiedMatchDataMapper._merge_participant_stats(pick_ban_data, participants)
        
        # Determinar vencedor
        teams_data = lcu_match_data.get("teams", [])
        for team in teams_data:
            if team.get("win") == "Win":
                team_id = team.get("teamId", 0)
                pick_ban_data["winningTeam"] = "blue" if team_id == 100 else "red"
                break
        
        return pick_ban_data
    
    @staticmethod
    def _merge_participant_stats(pick_ban_data: dict, participants: list) -> None:
        """Mescla stats dos participantes do LCU nos players."""
        teams = pick_ban_data.get("teams", {})
        
        # Criar mapeamento por championId para encontrar jogadores
        blue_players = teams.get("blue", {}).get("players", [])
        red_players = teams.get("red", {}).get("players", [])
        
        for participant in participants:
            champion_id = participant.get("championId")
            team_id = participant.get("teamId", 0)
            
            # Encontrar jogador pelo championId
            players = blue_players if team_id == 100 else red_players
            
            for player in players:
                if player.get("championId") == champion_id:
                    # Mesclar stats
                    stats = participant.get("stats", {})
                    
                    player["kills"] = stats.get("kills", 0)
                    player["deaths"] = stats.get("deaths", 0)
                    player["assists"] = stats.get("assists", 0)
                    player["doubleKills"] = stats.get("doubleKills", 0)
                    player["tripleKills"] = stats.get("tripleKills", 0)
                    player["quadraKills"] = stats.get("quadraKills", 0)
                    player["pentaKills"] = stats.get("pentaKills", 0)
                    player["totalDamageDealt"] = stats.get("totalDamageDealt", 0)
                    player["totalDamageDealtToChampions"] = stats.get("totalDamageDealtToChampions", 0)
                    player["totalDamageTaken"] = stats.get("totalDamageTaken", 0)
                    player["goldEarned"] = stats.get("goldEarned", 0)
                    player["totalMinionsKilled"] = stats.get("totalMinionsKilled", 0)
                    player["neutralMinionsKilled"] = stats.get("neutralMinionsKilled", 0)
                    player["cs"] = player["totalMinionsKilled"] + player["neutralMinionsKilled"]
                    player["visionScore"] = stats.get("visionScore", 0)
                    player["champLevel"] = stats.get("champLevel") or stats.get("championLevel", 0)
                    player["championLevel"] = player["champLevel"]
                    player["wardsPlaced"] = stats.get("wardsPlaced", 0)
                    player["wardsKilled"] = stats.get("wardsKilled", 0)
                    player["firstBloodKill"] = bool(stats.get("firstBloodKill"))
                    player["spell1Id"] = participant.get("spell1Id")
                    player["spell2Id"] = participant.get("spell2Id")
                    items = [
                        stats.get(f"item{item_index}", 0) or 0
                        for item_index in range(7)
                    ]
                    player["items"] = items[:6]
                    for item_index, item_id in enumerate(items):
                        player[f"item{item_index}"] = item_id
                    player["endGameStats"] = stats
                    
                    break
    
    @staticmethod
    def to_json(dto: UnifiedMatchData) -> str:
        """Serializa UnifiedMatchData para JSON."""
        return json.dumps(dto.to_json_dict(), ensure_ascii=False)
    
    @staticmethod
    def from_json(json_str: str) -> UnifiedMatchData:
        """Deserializa JSON para UnifiedMatchData."""
        data = json.loads(json_str)
        return UnifiedMatchData.from_json_dict(data)
    
    @staticmethod
    def json_to_dict(json_str: str) -> dict:
        """Deserializa JSON para dict (com compatibilidade legacy)."""
        data = json.loads(json_str)
        
        # Adicionar arrays legados team1/team2 para compatibilidade
        UnifiedMatchDataMapper._add_legacy_team_arrays(data)
        
        return data
    
    @staticmethod
    def _add_legacy_team_arrays(data: dict) -> None:
        """Adiciona arrays team1/team2 para compatibilidade com frontend legado."""
        if "teams" not in data:
            return
        
        teams = data["teams"]
        
        if "blue" in teams and "players" in teams["blue"]:
            data["team1"] = teams["blue"]["players"]
        
        if "red" in teams and "players" in teams["red"]:
            data["team2"] = teams["red"]["players"]
    
    @staticmethod
    def dict_to_json(data: dict) -> str:
        """Serializa dict para JSON."""
        return json.dumps(data, ensure_ascii=False)


# Factory function para dependency injection
_mapper_instance: Optional[UnifiedMatchDataMapper] = None


def get_unified_match_data_mapper() -> UnifiedMatchDataMapper:
    """Retorna instância singleton do mapper."""
    global _mapper_instance
    if _mapper_instance is None:
        _mapper_instance = UnifiedMatchDataMapper()
    return _mapper_instance
