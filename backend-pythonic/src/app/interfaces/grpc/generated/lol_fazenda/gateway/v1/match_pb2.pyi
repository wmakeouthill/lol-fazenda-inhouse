from google.protobuf import descriptor as _descriptor
from google.protobuf import message as _message
from typing import ClassVar as _ClassVar, Optional as _Optional

DESCRIPTOR: _descriptor.FileDescriptor

class AcceptMatchRequest(_message.Message):
    __slots__ = ("summoner_name", "match_id")
    SUMMONER_NAME_FIELD_NUMBER: _ClassVar[int]
    MATCH_ID_FIELD_NUMBER: _ClassVar[int]
    summoner_name: str
    match_id: int
    def __init__(self, summoner_name: _Optional[str] = ..., match_id: _Optional[int] = ...) -> None: ...

class AcceptMatchResponse(_message.Message):
    __slots__ = ("success", "accepted_count", "total_players")
    SUCCESS_FIELD_NUMBER: _ClassVar[int]
    ACCEPTED_COUNT_FIELD_NUMBER: _ClassVar[int]
    TOTAL_PLAYERS_FIELD_NUMBER: _ClassVar[int]
    success: bool
    accepted_count: int
    total_players: int
    def __init__(self, success: bool = ..., accepted_count: _Optional[int] = ..., total_players: _Optional[int] = ...) -> None: ...

class DeclineMatchRequest(_message.Message):
    __slots__ = ("summoner_name", "match_id")
    SUMMONER_NAME_FIELD_NUMBER: _ClassVar[int]
    MATCH_ID_FIELD_NUMBER: _ClassVar[int]
    summoner_name: str
    match_id: int
    def __init__(self, summoner_name: _Optional[str] = ..., match_id: _Optional[int] = ...) -> None: ...

class DeclineMatchResponse(_message.Message):
    __slots__ = ("success",)
    SUCCESS_FIELD_NUMBER: _ClassVar[int]
    success: bool
    def __init__(self, success: bool = ...) -> None: ...

class CancelMatchRequest(_message.Message):
    __slots__ = ("summoner_name", "match_id", "reason")
    SUMMONER_NAME_FIELD_NUMBER: _ClassVar[int]
    MATCH_ID_FIELD_NUMBER: _ClassVar[int]
    REASON_FIELD_NUMBER: _ClassVar[int]
    summoner_name: str
    match_id: int
    reason: str
    def __init__(self, summoner_name: _Optional[str] = ..., match_id: _Optional[int] = ..., reason: _Optional[str] = ...) -> None: ...

class CancelMatchResponse(_message.Message):
    __slots__ = ("success",)
    SUCCESS_FIELD_NUMBER: _ClassVar[int]
    success: bool
    def __init__(self, success: bool = ...) -> None: ...

class VoteGameIdRequest(_message.Message):
    __slots__ = ("summoner_name", "match_id", "game_id")
    SUMMONER_NAME_FIELD_NUMBER: _ClassVar[int]
    MATCH_ID_FIELD_NUMBER: _ClassVar[int]
    GAME_ID_FIELD_NUMBER: _ClassVar[int]
    summoner_name: str
    match_id: int
    game_id: int
    def __init__(self, summoner_name: _Optional[str] = ..., match_id: _Optional[int] = ..., game_id: _Optional[int] = ...) -> None: ...

class VoteGameIdResponse(_message.Message):
    __slots__ = ("success", "current_votes", "required_votes", "has_consensus")
    SUCCESS_FIELD_NUMBER: _ClassVar[int]
    CURRENT_VOTES_FIELD_NUMBER: _ClassVar[int]
    REQUIRED_VOTES_FIELD_NUMBER: _ClassVar[int]
    HAS_CONSENSUS_FIELD_NUMBER: _ClassVar[int]
    success: bool
    current_votes: int
    required_votes: int
    has_consensus: bool
    def __init__(self, success: bool = ..., current_votes: _Optional[int] = ..., required_votes: _Optional[int] = ..., has_consensus: bool = ...) -> None: ...
