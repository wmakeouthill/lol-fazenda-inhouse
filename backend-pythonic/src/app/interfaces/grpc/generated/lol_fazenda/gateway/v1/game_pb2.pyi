from google.protobuf import descriptor as _descriptor
from google.protobuf import message as _message
from typing import ClassVar as _ClassVar, Optional as _Optional

DESCRIPTOR: _descriptor.FileDescriptor

class VoteWinnerRequest(_message.Message):
    __slots__ = ("summoner_name", "match_id", "winner")
    SUMMONER_NAME_FIELD_NUMBER: _ClassVar[int]
    MATCH_ID_FIELD_NUMBER: _ClassVar[int]
    WINNER_FIELD_NUMBER: _ClassVar[int]
    summoner_name: str
    match_id: int
    winner: str
    def __init__(self, summoner_name: _Optional[str] = ..., match_id: _Optional[int] = ..., winner: _Optional[str] = ...) -> None: ...

class VoteWinnerResponse(_message.Message):
    __slots__ = ("success",)
    SUCCESS_FIELD_NUMBER: _ClassVar[int]
    success: bool
    def __init__(self, success: bool = ...) -> None: ...

class ReportResultRequest(_message.Message):
    __slots__ = ("summoner_name", "match_id", "winner")
    SUMMONER_NAME_FIELD_NUMBER: _ClassVar[int]
    MATCH_ID_FIELD_NUMBER: _ClassVar[int]
    WINNER_FIELD_NUMBER: _ClassVar[int]
    summoner_name: str
    match_id: int
    winner: str
    def __init__(self, summoner_name: _Optional[str] = ..., match_id: _Optional[int] = ..., winner: _Optional[str] = ...) -> None: ...

class ReportResultResponse(_message.Message):
    __slots__ = ("success",)
    SUCCESS_FIELD_NUMBER: _ClassVar[int]
    success: bool
    def __init__(self, success: bool = ...) -> None: ...

class SurrenderRequest(_message.Message):
    __slots__ = ("summoner_name", "match_id")
    SUMMONER_NAME_FIELD_NUMBER: _ClassVar[int]
    MATCH_ID_FIELD_NUMBER: _ClassVar[int]
    summoner_name: str
    match_id: int
    def __init__(self, summoner_name: _Optional[str] = ..., match_id: _Optional[int] = ...) -> None: ...

class SurrenderResponse(_message.Message):
    __slots__ = ("success",)
    SUCCESS_FIELD_NUMBER: _ClassVar[int]
    success: bool
    def __init__(self, success: bool = ...) -> None: ...
