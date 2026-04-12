"""
Player Stats Service

Recalcula estatísticas de todos os jogadores baseado nas custom_matches.
Espelha a lógica do Spring PlayerService.updateAllPlayersCustomStats():

  - Lê lp_changes já calculados por partida (não refaz ELO do zero)
  - Recalcula W/L/Games, KDA médio e campeão favorito
  - custom_mmr = current_mmr (Riot) + totalLp acumulado

Estratégia de query: busca todas as partidas completadas de uma vez
e constrói índice em memória por summoner_name, evitando N queries.
Partidas são ordenadas por ID (cronológico) para streak atual correto.
"""

from __future__ import annotations

import logging
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.entities.match import Match
from app.domain.entities.player import Player
from app.domain.enums.match_status import MatchStatus

logger = logging.getLogger(__name__)


class PlayerStatsService:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def update_all_players_custom_stats(self) -> int:
        """
        Relê todas as custom_matches completadas, recalcula LP acumulado,
        W/L, KDA, streaks e campeão favorito de cada jogador e salva.

        Returns:
            Quantidade de jogadores atualizados.
        """
        # 1. Buscar todos os jogadores ativos
        players_result = await self._session.execute(
            select(Player).where(Player.deleted_at.is_(None))
        )
        players: list[Player] = list(players_result.scalars().all())

        if not players:
            return 0

        # 2. Buscar todas as partidas completadas de uma vez, ordenadas por ID
        #    (cronológico) para que os streaks finais reflitam o estado atual.
        # NOTE: Match.match_status é uma @property — não funciona em where().
        # Filtramos pela coluna mapeada Match.status com o valor string do enum.
        matches_result = await self._session.execute(
            select(Match)
            .where(
                Match.status == MatchStatus.COMPLETED.value,
                Match.winner_team.isnot(None),
            )
            .order_by(Match.id.asc())
        )
        all_matches: list[Match] = list(matches_result.scalars().all())

        # 3. Construir índice: summoner_name.lower() -> list[Match] (já em ordem)
        index: dict[str, list[Match]] = {}
        for match in all_matches:
            for summoner in match.all_players:
                key = summoner.lower()
                index.setdefault(key, []).append(match)

        # 4. Calcular e aplicar stats para cada jogador
        updated = 0
        for player in players:
            try:
                player_matches = index.get(player.summoner_name.lower(), [])
                if player_matches:
                    acc = self._accumulate(player.summoner_name, player_matches)
                    self._apply_stats(player, acc)
                else:
                    logger.info(
                        "[PlayerStats] Nenhuma partida para %s — zerando",
                        player.summoner_name,
                    )
                    self._apply_zero_stats(player)
                updated += 1
            except Exception:
                logger.exception(
                    "[PlayerStats] Erro ao atualizar %s", player.summoner_name
                )

        await self._session.flush()
        logger.info("[PlayerStats] %d jogadores atualizados", updated)
        return updated

    # ------------------------------------------------------------------

    def _accumulate(self, summoner: str, matches: list[Match]) -> "_StatsAccumulator":
        """
        Processa partidas em ordem cronológica (matches já chegam ordenados por ID).
        Calcula LP acumulado, W/L, streak atual, KDA e top 5 campeões.
        """
        acc = _StatsAccumulator()
        lower = summoner.lower()

        for match in matches:
            team1 = [p.lower() for p in (match.team1_players or [])]
            team2 = [p.lower() for p in (match.team2_players or [])]

            if lower in team1:
                player_team = 1
            elif lower in team2:
                player_team = 2
            else:
                continue

            acc.games_played += 1
            won = player_team == match.winner_team

            if won:
                acc.wins += 1
                acc.current_win_streak += 1
                acc.current_loss_streak = 0
            else:
                acc.losses += 1
                acc.current_loss_streak += 1
                acc.current_win_streak = 0

            # LP: lê o valor já calculado em lp_changes — não refaz ELO
            lp_changes: dict[str, Any] = match.lp_changes or {}
            lp_change = _find_ci(lp_changes, summoner)
            acc.total_lp += int(lp_change) if lp_change is not None else 0

            # KDA e campeão de participants_data
            for participant in match.participants_data or []:
                p_name = str(participant.get("summonerName", "")).lower()
                if p_name != lower:
                    continue

                acc.total_kills += float(participant.get("kills", 0) or 0)
                acc.total_deaths += float(participant.get("deaths", 0) or 0)
                acc.total_assists += float(participant.get("assists", 0) or 0)

                champ = participant.get("championName") or ""
                if not champ:
                    champ_id = participant.get("championId")
                    if champ_id:
                        champ = str(champ_id)
                if champ:
                    entry = acc.champion_stats.setdefault(
                        champ,
                        {"championName": champ, "gamesPlayed": 0, "wins": 0, "losses": 0},
                    )
                    entry["gamesPlayed"] += 1
                    if won:
                        entry["wins"] += 1
                    else:
                        entry["losses"] += 1
                break

        return acc

    # ------------------------------------------------------------------

    @staticmethod
    def _apply_stats(player: Player, acc: "_StatsAccumulator") -> None:
        player.custom_lp = acc.total_lp  # pode ser negativo (Spring não clampava)
        player.custom_games_played = acc.games_played
        player.custom_wins = acc.wins
        player.custom_losses = acc.losses
        player.custom_win_streak = acc.current_win_streak
        player.custom_loss_streak = acc.current_loss_streak
        # Espelha Spring: custom_mmr = current_mmr (Riot) + LP acumulado
        player.custom_mmr = (player.current_mmr or 1000) + acc.total_lp

        if acc.games_played > 0:
            player.avg_kills = round(acc.total_kills / acc.games_played, 2)
            player.avg_deaths = round(acc.total_deaths / acc.games_played, 2)
            player.avg_assists = round(acc.total_assists / acc.games_played, 2)
            deaths_safe = max(player.avg_deaths, 1.0)
            player.kda_ratio = round(
                (player.avg_kills + player.avg_assists) / deaths_safe, 2
            )
        else:
            _zero_kda(player)

        # Campeão favorito = mais jogado; player_stats_draft = top 5
        if acc.champion_stats:
            sorted_champs = sorted(
                acc.champion_stats.values(),
                key=lambda c: c["gamesPlayed"],
                reverse=True,
            )
            fav = sorted_champs[0]
            player.favorite_champion = fav["championName"]

            # Top 5 com winRate calculado — equivale ao Spring extractTop5CustomChampions()
            top5 = []
            for c in sorted_champs[:5]:
                gp = c["gamesPlayed"]
                top5.append({
                    "championName": c["championName"],
                    "gamesPlayed": gp,
                    "wins": c["wins"],
                    "losses": c["losses"],
                    "winRate": round(c["wins"] / gp * 100, 1) if gp > 0 else 0.0,
                })
            player.player_stats_draft = top5
        else:
            player.favorite_champion = None
            player.player_stats_draft = None

        if player.custom_mmr > (player.custom_peak_mmr or 0):
            player.custom_peak_mmr = player.custom_mmr

    @staticmethod
    def _apply_zero_stats(player: Player) -> None:
        player.custom_lp = 0
        player.custom_games_played = 0
        player.custom_wins = 0
        player.custom_losses = 0
        player.custom_win_streak = 0
        player.custom_loss_streak = 0
        player.custom_mmr = player.current_mmr or 1000
        player.favorite_champion = None
        player.player_stats_draft = None
        _zero_kda(player)


# ------------------------------------------------------------------
# Helpers


def _zero_kda(player: Player) -> None:
    player.avg_kills = 0.0
    player.avg_deaths = 0.0
    player.avg_assists = 0.0
    player.kda_ratio = 0.0


def _find_ci(d: dict[str, Any], key: str) -> Any:
    """Busca case-insensitive no dict."""
    lower = key.lower()
    for k, v in d.items():
        if k.lower() == lower:
            return v
    return None


class _StatsAccumulator:
    __slots__ = (
        "total_lp", "games_played", "wins", "losses",
        "current_win_streak", "current_loss_streak",
        "total_kills", "total_deaths", "total_assists",
        "champion_stats",
    )

    def __init__(self) -> None:
        self.total_lp = 0
        self.games_played = 0
        self.wins = 0
        self.losses = 0
        self.current_win_streak = 0
        self.current_loss_streak = 0
        self.total_kills = 0.0
        self.total_deaths = 0.0
        self.total_assists = 0.0
        # champion_stats: { championName -> {championName, gamesPlayed, wins, losses} }
        self.champion_stats: dict[str, dict[str, Any]] = {}
