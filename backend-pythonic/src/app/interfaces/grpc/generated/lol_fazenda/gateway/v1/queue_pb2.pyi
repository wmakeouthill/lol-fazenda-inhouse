from google.protobuf import descriptor as _descriptor
from google.protobuf import message as _message
from typing import ClassVar as _ClassVar, Optional as _Optional

DESCRIPTOR: _descriptor.FileDescriptor

class JoinQueueRequest(_message.Message):
    __slots__ = ("summoner_name", "primary_lane", "secondary_lane", "region")
    SUMMONER_NAME_FIELD_NUMBER: _ClassVar[int]
    PRIMARY_LANE_FIELD_NUMBER: _ClassVar[int]
    SECONDARY_LANE_FIELD_NUMBER: _ClassVar[int]
    REGION_FIELD_NUMBER: _ClassVar[int]
    summoner_name: str
    primary_lane: str
    secondary_lane: str
    region: str
    def __init__(self, summoner_name: _Optional[str] = ..., primary_lane: _Optional[str] = ..., secondary_lane: _Optional[str] = ..., region: _Optional[str] = ...) -> None: ...

class JoinQueueResponse(_message.Message):
    __slots__ = ("success", "message", "position", "total_players")
    SUCCESS_FIELD_NUMBER: _ClassVar[int]
    MESSAGE_FIELD_NUMBER: _ClassVar[int]
    POSITION_FIELD_NUMBER: _ClassVar[int]
    TOTAL_PLAYERS_FIELD_NUMBER: _ClassVar[int]
    success: bool
    message: str
    position: int
    total_players: int
    def __init__(self, success: bool = ..., message: _Optional[str] = ..., position: _Optional[int] = ..., total_players: _Optional[int] = ...) -> None: ...

class LeaveQueueRequest(_message.Message):
    __slots__ = ("summoner_name",)
    SUMMONER_NAME_FIELD_NUMBER: _ClassVar[int]
    summoner_name: str
    def __init__(self, summoner_name: _Optional[str] = ...) -> None: ...

class LeaveQueueResponse(_message.Message):
    __slots__ = ("success", "message")
    SUCCESS_FIELD_NUMBER: _ClassVar[int]
    MESSAGE_FIELD_NUMBER: _ClassVar[int]
    success: bool
    message: str
    def __init__(self, success: bool = ..., message: _Optional[str] = ...) -> None: ...
