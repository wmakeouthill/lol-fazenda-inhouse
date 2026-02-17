from typing import Optional

from app.domain.entities.discord_lol_link import DiscordLolLink
from app.domain.entities.player import Player
from app.domain.entities.queue_player import QueuePlayer
from app.domain.enums.player_state import PlayerState


class MockPlayerRepository:
    """Mock simples de PlayerRepository para cenários gRPC-only/local."""

    def __init__(self) -> None:
        # Armazena jogadores em memória por nome normalizado
        self._players: dict[str, Player] = {}

    def _get_or_create(self, name: str) -> Player:
        key = name.lower()
        if key not in self._players:
            self._players[key] = Player(
                id=len(self._players) + 1,
                puuid="mock-puuid",
                summoner_id="mock-summoner-id",
                summoner_name=name,
                profile_icon_url="http://mock/icon.png",
            )
        return self._players[key]

    async def get_by_name(self, name: str) -> Optional[Player]:
        return self._get_or_create(name)

    async def get_by_summoner_name(self, name: str) -> Optional[Player]:
        return await self.get_by_name(name)

    async def get_by_puuid(self, puuid: str) -> Optional[Player]:
        # Para fins de mock, sempre retorna um player com esse PUUID
        player = self._get_or_create("MockPlayer#0000")
        player.puuid = puuid
        return player

    async def save(self, player: Player) -> Player:
        self._players[player.summoner_name.lower()] = player
        return player

    async def update_state(
        self,
        summoner_name: str,
        new_state: PlayerState,
    ) -> Optional[Player]:
        """Atualiza estado no mock, alinhado ao contrato de PlayerRepository."""
        player = self._get_or_create(summoner_name)
        player.state = new_state.value
        return player

    async def bulk_update_state(
        self,
        summoner_names: list[str],
        new_state: PlayerState,
    ) -> int:
        """Atualiza estado de múltiplos jogadores no mock."""
        if not summoner_names:
            return 0
        for name in summoner_names:
            await self.update_state(name, new_state)
        return len(summoner_names)

class MockQueuePlayerRepository:
    def __init__(self):
        self.players = {}

    async def get_active_by_summoner_name(self, summoner_name: str) -> Optional[QueuePlayer]:
        return await self.get_by_summoner_name(summoner_name, active_only=True)

    async def get_by_summoner_name(self, summoner_name: str, active_only: bool = True) -> Optional[QueuePlayer]:
        p = self.players.get(summoner_name)
        if not p:
            return None
        if active_only and not p.active:
            return None
        return p

    async def add(self, player: QueuePlayer) -> QueuePlayer:
        if not player.id:
            player.id = len(self.players) + 1 # Mock ID assignment
        self.players[player.summoner_name] = player
        return player

    async def remove_by_summoner_name(self, summoner_name: str) -> None:
        if summoner_name in self.players:
            del self.players[summoner_name]
            
    async def delete(self, player_id: int) -> None:
        to_remove = []
        for name, p in self.players.items():
            if p.id == player_id:
                to_remove.append(name)
        for name in to_remove:
            del self.players[name]

    async def get_all_active(self) -> list[QueuePlayer]:
        return [p for p in self.players.values() if p.active]

    async def is_in_queue(self, summoner_name: str) -> bool:
        p = await self.get_active_by_summoner_name(summoner_name)
        return p is not None

    async def get_all_in_queue(self) -> list[QueuePlayer]:
        return await self.get_all_active()

    async def get_average_wait_time_seconds(self) -> float:
        return 0.0

class MockDiscordLolLinkRepository:
    async def get_by_summoner_name(self, summoner_name: str) -> Optional[DiscordLolLink]:
        # Always return a valid link to bypass Discord requirement
        return DiscordLolLink(
            id=1,
            discord_id="mock-discord-id",
            summoner_name=summoner_name,
            discord_username="MockDiscordUser"
        )

# Singleton instance for state persistence
mock_queue_repo = MockQueuePlayerRepository()
