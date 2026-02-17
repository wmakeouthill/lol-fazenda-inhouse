from google.protobuf import descriptor as _descriptor
from google.protobuf import message as _message
from typing import ClassVar as _ClassVar, Optional as _Optional

DESCRIPTOR: _descriptor.FileDescriptor

class PickChampionRequest(_message.Message):
    __slots__ = ("summoner_name", "match_id", "champion_id")
    SUMMONER_NAME_FIELD_NUMBER: _ClassVar[int]
    MATCH_ID_FIELD_NUMBER: _ClassVar[int]
    CHAMPION_ID_FIELD_NUMBER: _ClassVar[int]
    summoner_name: str
    match_id: int
    champion_id: int
    def __init__(self, summoner_name: _Optional[str] = ..., match_id: _Optional[int] = ..., champion_id: _Optional[int] = ...) -> None: ...

class PickChampionResponse(_message.Message):
    __slots__ = ("success", "message")
    SUCCESS_FIELD_NUMBER: _ClassVar[int]
    MESSAGE_FIELD_NUMBER: _ClassVar[int]
    success: bool
    message: str
    def __init__(self, success: bool = ..., message: _Optional[str] = ...) -> None: ...

class BanChampionRequest(_message.Message):
    __slots__ = ("summoner_name", "match_id", "champion_id")
    SUMMONER_NAME_FIELD_NUMBER: _ClassVar[int]
    MATCH_ID_FIELD_NUMBER: _ClassVar[int]
    CHAMPION_ID_FIELD_NUMBER: _ClassVar[int]
    summoner_name: str
    match_id: int
    champion_id: int
    def __init__(self, summoner_name: _Optional[str] = ..., match_id: _Optional[int] = ..., champion_id: _Optional[int] = ...) -> None: ...

class BanChampionResponse(_message.Message):
    __slots__ = ("success", "message")
    SUCCESS_FIELD_NUMBER: _ClassVar[int]
    MESSAGE_FIELD_NUMBER: _ClassVar[int]
    success: bool
    message: str
    def __init__(self, success: bool = ..., message: _Optional[str] = ...) -> None: ...

class SelectLaneRequest(_message.Message):
    __slots__ = ("summoner_name", "match_id", "lane")
    SUMMONER_NAME_FIELD_NUMBER: _ClassVar[int]
    MATCH_ID_FIELD_NUMBER: _ClassVar[int]
    LANE_FIELD_NUMBER: _ClassVar[int]
    summoner_name: str
    match_id: int
    lane: str
    def __init__(self, summoner_name: _Optional[str] = ..., match_id: _Optional[int] = ..., lane: _Optional[str] = ...) -> None: ...

class SelectLaneResponse(_message.Message):
    __slots__ = ("success",)
    SUCCESS_FIELD_NUMBER: _ClassVar[int]
    success: bool
    def __init__(self, success: bool = ...) -> None: ...

class ConfirmDraftRequest(_message.Message):
    __slots__ = ("summoner_name", "match_id")
    SUMMONER_NAME_FIELD_NUMBER: _ClassVar[int]
    MATCH_ID_FIELD_NUMBER: _ClassVar[int]
    summoner_name: str
    match_id: int
    def __init__(self, summoner_name: _Optional[str] = ..., match_id: _Optional[int] = ...) -> None: ...

class ConfirmDraftResponse(_message.Message):
    __slots__ = ("success",)
    SUCCESS_FIELD_NUMBER: _ClassVar[int]
    success: bool
    def __init__(self, success: bool = ...) -> None: ...
