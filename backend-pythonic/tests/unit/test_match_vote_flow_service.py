from __future__ import annotations

import asyncio
import json

import pytest

from app.application.services.match_vote_flow_service import MatchVoteFlowService
from app.domain.entities.match import Match
from app.domain.entities.match_vote import MatchVote
from app.infrastructure.cache.concurrency import EventBus
from app.interfaces.grpc.event_emitter import GrpcEventEmitter


class FakeMatchRepository:
    def __init__(self, match: Match) -> None:
        self.match = match
        self.updated = False

    async def get_by_id(self, id: int) -> Match | None:
        return self.match if self.match.id == id else None

    async def get_by_id_for_update(self, id: int) -> Match | None:
        return await self.get_by_id(id)

    async def commit(self) -> None:
        pass

    async def update(self, entity: Match) -> Match:
        self.updated = True
        self.match = entity
        return entity


class FakeVoteRepository:
    def __init__(self, votes: list[MatchVote] | None = None) -> None:
        self.votes = list(votes or [])

    async def get_by_match_id(self, match_id: int) -> list[MatchVote]:
        return [vote for vote in self.votes if vote.match_id == match_id]

    async def get_by_match_and_player(self, match_id: int, player_id: int) -> MatchVote | None:
        return next(
            (v for v in await self.get_by_match_id(match_id) if v.player_id == player_id), None
        )

    async def add(self, entity: MatchVote) -> MatchVote:
        entity.id = len(self.votes) + 1
        self.votes.append(entity)
        return entity

    async def update(self, entity: MatchVote) -> MatchVote:
        return entity


class FakeSpecialUserService:
    def __init__(self, vote_weight: int = 1) -> None:
        self.vote_weight = vote_weight

    async def get_vote_weight(self, summoner_name: str) -> int:
        return self.vote_weight


class FakeMonitoringService:
    def __init__(self) -> None:
        self.linked_games: list[tuple[int, int]] = []

    async def link_lcu_game(self, match_id: int, lcu_game_id: int) -> bool:
        self.linked_games.append((match_id, lcu_game_id))
        return True


class FakeCompletionService:
    def __init__(self, repository: FakeMatchRepository) -> None:
        self.calls: list[dict] = []
        self.repository = repository

    async def complete_match(
        self,
        match_id: int,
        winner,
        *,
        reported_by: str | None = None,
        source: str = "manual",
        lcu_match_data: dict | None = None,
        lcu_game_id: int | None = None,
    ):
        self.calls.append(
            {
                "match_id": match_id,
                "winner": winner,
                "reported_by": reported_by,
                "source": source,
                "lcu_match_data": lcu_match_data,
                "lcu_game_id": lcu_game_id,
            }
        )
        match = self.repository.match
        match.status = "completed"
        match.winner_team = int(winner)
        if lcu_match_data:
            match.lcu_match_data = lcu_match_data
            match.detected_by_lcu = True
        if lcu_game_id is not None:
            match.riot_game_id = str(lcu_game_id)
        return type(
            "Result",
            (),
            {
                "completed": True,
                "already_completed": False,
                "lp_updates": [],
                "winner_team": int(winner),
                "winner_side": winner,
                "source": source,
                "reported_by": reported_by,
                "match": match,
            },
        )()


def _build_match(
    *,
    custom_session_id: str = "session-player1",
    lcu_match_data: dict | None = None,
    riot_game_id: str | None = None,
) -> Match:
    players = [f"Player{i}#BR1" for i in range(1, 11)]
    match = Match(
        status="in_progress",
        team1_players_json=players[:5],
        team2_players_json=players[5:],
        pick_ban_data={
            "teams": {
                "blue": {
                    "players": [
                        {"summonerName": players[0], "championId": 11},
                        {"summonerName": players[1], "championId": 12},
                        {"summonerName": players[2], "championId": 13},
                        {"summonerName": players[3], "championId": 14},
                        {"summonerName": players[4], "championId": 15},
                    ]
                },
                "red": {
                    "players": [
                        {"summonerName": players[5], "championId": 21},
                        {"summonerName": players[6], "championId": 22},
                        {"summonerName": players[7], "championId": 23},
                        {"summonerName": players[8], "championId": 24},
                        {"summonerName": players[9], "championId": 25},
                    ]
                },
            }
        },
        participants_data=[
            {"summonerName": player, "customSessionId": f"session-{index}"}
            for index, player in enumerate(players, 1)
        ],
    )
    match.id = 77
    if custom_session_id:
        match.pick_ban_data["teams"]["blue"]["players"][0]["customSessionId"] = custom_session_id
        match.pick_ban_data["teams"]["blue"]["players"][0]["metadata"] = {
            "customSessionId": custom_session_id
        }
        match.participants_data[0]["customSessionId"] = custom_session_id
    if lcu_match_data is not None:
        match.lcu_match_data = lcu_match_data
    if riot_game_id is not None:
        match.riot_game_id = riot_game_id
    return match


def _game(game_id: int) -> dict:
    """O jogo do histórico do LoL com os dez desta partida: azul venceu."""
    players = [f"Player{i}#BR1" for i in range(1, 11)]
    return {
        "gameId": game_id,
        "gameCreation": 1,
        "gameMode": "CLASSIC",
        "gameDuration": 2100,
        "teams": [{"teamId": 100, "win": "Win"}, {"teamId": 200, "win": "Fail"}],
        "participants": [
            {
                "participantId": i,
                "teamId": 100 if i <= 5 else 200,
                "championId": (10 if i <= 5 else 15) + i,
                "stats": {"kills": 5},
            }
            for i in range(1, 11)
        ],
        "participantIdentities": [
            {"participantId": i, "player": {"gameName": f"Player{i}", "tagLine": "BR1"}}
            for i in range(1, 11)
        ],
    }


def _other_votes(game_id: int, quantity: int, *, report: bool) -> list[MatchVote]:
    """Votos já gravados dos jogadores 2 em diante."""
    stored = []
    for i in range(2, 2 + quantity):
        result = {"automatic": True, "game": _game(game_id), "closes": True} if report else None
        stored.append(
            MatchVote(
                id=i, match_id=77, player_id=-i, lcu_game_id=game_id,
                weight=1, winner_team=1 if report else None, result=result,
            )
        )
    return stored


@pytest.mark.asyncio
async def test_consensus_links_match_and_emits_match_linked(monkeypatch) -> None:
    match = _build_match()
    repository = FakeMatchRepository(match)
    vote_repository = FakeVoteRepository(_other_votes(555, 5, report=True))
    special_user_service = FakeSpecialUserService(vote_weight=1)
    monitoring_service = FakeMonitoringService()
    completion_service = FakeCompletionService(repository)
    emitted_events: list[tuple[str, dict]] = []

    async def fake_publish(event_type: str, payload: dict) -> None:
        emitted_events.append((event_type, payload))

    monkeypatch.setattr(
        "app.application.services.match_vote_flow_service.event_bus.publish",
        fake_publish,
    )

    service = MatchVoteFlowService(
        match_repository=repository,
        vote_repository=vote_repository,
        special_user_service=special_user_service,
        monitoring_service=monitoring_service,
        completion_service=completion_service,
        player_repository=None,
    )

    result = await service.submit_vote(
        77,
        "Player1#BR1",
        555,
        custom_session_id="session-player1",
        game=_game(555),
    )

    assert result.linked is True
    assert result.should_link is True
    assert result.linked_winner == "blue"
    assert repository.updated is True
    assert match.status == "completed"
    assert match.riot_game_id == "555"
    assert match.detected_by_lcu is True
    assert match.actual_winner == 1
    assert monitoring_service.linked_games == [(77, 555)]
    assert completion_service.calls == [
        {
            "match_id": 77,
            "winner": 1,
            "reported_by": "Player1#BR1",
            "source": "match_vote_consensus",
            "lcu_match_data": completion_service.calls[0]["lcu_match_data"],
            "lcu_game_id": 555,
        }
    ]
    assert [name for name, _ in emitted_events] == [
        "match_vote_update",
        "match_vote_progress",
        "match_linked",
    ]
    assert completion_service.calls[0]["lcu_match_data"]["gameId"] == 555
    vote_update_payload = emitted_events[0][1]
    assert vote_update_payload["status"] == "voted"
    assert vote_update_payload["votedCount"] == 6
    assert vote_update_payload["totalPlayers"] == 10
    assert vote_update_payload["winnerTeam"] == "blue"
    assert vote_update_payload["votedFor"] == "blue"


@pytest.mark.asyncio
async def test_special_user_weight_six_completes_simulated_match_with_persisted_lcu_data(
    monkeypatch,
) -> None:
    lcu_match_data = {
        "gameId": 555,
        "gameMode": "CLASSIC",
        "gameDuration": 2100,
        "teams": [
            {"teamId": 100, "win": "Win"},
            {"teamId": 200, "win": "Fail"},
        ],
    }
    match = _build_match(lcu_match_data=lcu_match_data, riot_game_id="555")
    repository = FakeMatchRepository(match)
    vote_repository = FakeVoteRepository()
    special_user_service = FakeSpecialUserService(vote_weight=6)
    completion_service = FakeCompletionService(repository)
    emitted_events: list[tuple[str, dict]] = []

    async def fake_publish(event_type: str, payload: dict) -> None:
        emitted_events.append((event_type, payload))

    monkeypatch.setattr(
        "app.application.services.match_vote_flow_service.event_bus.publish",
        fake_publish,
    )

    service = MatchVoteFlowService(
        match_repository=repository,
        vote_repository=vote_repository,
        special_user_service=special_user_service,
        monitoring_service=FakeMonitoringService(),
        completion_service=completion_service,
        player_repository=None,
    )

    result = await service.submit_vote(
        77,
        "Player1#BR1",
        555,
        custom_session_id="session-player1",
    )

    assert result.vote_weight == 6
    assert result.vote_result.current_weighted_votes == 6
    assert result.vote_result.required_votes == 6
    assert result.vote_result.has_consensus is True
    assert result.linked is True
    assert result.should_link is True
    assert match.status == "completed"
    assert match.riot_game_id == "555"
    assert match.detected_by_lcu is True
    assert match.lcu_match_data == lcu_match_data
    assert completion_service.calls[0]["lcu_match_data"] == lcu_match_data
    assert completion_service.calls[0]["lcu_game_id"] == 555
    assert [(v.lcu_game_id, v.weight) for v in vote_repository.votes] == [(555, 6)]
    assert emitted_events[-1][0] == "match_linked"


@pytest.mark.asyncio
async def test_consensus_without_lcu_data_does_not_enable_should_link(monkeypatch) -> None:
    match = _build_match()
    repository = FakeMatchRepository(match)
    vote_repository = FakeVoteRepository(_other_votes(999, 5, report=False))
    special_user_service = FakeSpecialUserService()
    emitted_events: list[tuple[str, dict]] = []

    async def fake_publish(event_type: str, payload: dict) -> None:
        emitted_events.append((event_type, payload))

    monkeypatch.setattr(
        "app.application.services.match_vote_flow_service.event_bus.publish",
        fake_publish,
    )

    service = MatchVoteFlowService(
        match_repository=repository,
        vote_repository=vote_repository,
        special_user_service=special_user_service,
        monitoring_service=FakeMonitoringService(),
        completion_service=FakeCompletionService(repository),
        player_repository=None,
    )

    result = await service.submit_vote(
        77,
        "Player1#BR1",
        999,
        custom_session_id="session-player1",
    )

    assert result.vote_result.has_consensus is True
    assert result.should_link is False
    assert result.linked is False
    assert "relato" in result.link_reason
    assert match.riot_game_id is None
    assert [name for name, _ in emitted_events] == [
        "match_vote_update",
        "match_vote_progress",
    ]
    vote_update_payload = emitted_events[0][1]
    assert vote_update_payload["status"] == "voted"
    assert vote_update_payload["votedCount"] == 6
    assert vote_update_payload["totalPlayers"] == 10


class LockedMatchRepository(FakeMatchRepository):
    """A linha fica presa até o commit, como no banco."""

    def __init__(self, match: Match) -> None:
        super().__init__(match)
        self.row = asyncio.Lock()

    async def get_by_id_for_update(self, id: int) -> Match | None:
        await self.row.acquire()
        return await self.get_by_id(id)

    async def commit(self) -> None:
        await asyncio.sleep(0)
        self.row.release()


@pytest.mark.asyncio
@pytest.mark.parametrize("delays", [(0.05, 0.05, 0.05), (0.08, 0.08, 0.0)])
async def test_relatos_juntos_nunca_fazem_a_contagem_voltar_atras(monkeypatch, delays) -> None:
    """E513: entre os dois avisos de um voto, a ponte consulta o banco e o voto seguinte passava."""
    match = _build_match(custom_session_id="")  # sessão session-<n> para todos
    bus, emitter = EventBus(), GrpcEventEmitter()
    screen: asyncio.Queue = asyncio.Queue()
    await emitter.register_listener("Player1#BR1", screen, "session-1")

    async def normalize(event_type, payload):  # sem banco: só quem recebe
        return event_type, {**payload, "customSessionIds": ["session-1"]}

    monkeypatch.setattr(emitter, "_normalize_event", normalize)
    pending = iter(delays)

    async def slow_bridge(data):  # a ponte do WebSocket vem depois do emissor e busca no banco
        await asyncio.sleep(next(pending, 0))

    for event_type in ("match_vote_update", "match_vote_progress"):
        bus.subscribe(event_type, emitter._create_handler(event_type))
        bus.subscribe(event_type, slow_bridge)
    monkeypatch.setattr("app.application.services.match_vote_flow_service.event_bus", bus)

    service = MatchVoteFlowService(
        match_repository=LockedMatchRepository(match),
        vote_repository=FakeVoteRepository(),
        special_user_service=FakeSpecialUserService(),
        monitoring_service=FakeMonitoringService(),
        completion_service=None,
        player_repository=None,
    )
    await asyncio.gather(*[
        service.submit_vote(
            77, f"Player{i}#BR1", 555,
            custom_session_id=f"session-{i}", game=_game(555), automatic=True,
        )
        for i in (1, 2, 3)
    ])

    counts = [json.loads(screen.get_nowait().payload_json)["votedCount"] for _ in range(screen.qsize())]
    assert counts == sorted(counts) and counts[-1] == 3, counts
