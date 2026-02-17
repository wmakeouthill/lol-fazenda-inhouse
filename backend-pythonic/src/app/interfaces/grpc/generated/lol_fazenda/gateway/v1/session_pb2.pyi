from lol_fazenda.gateway.v1 import gateway_pb2 as _gateway_pb2
from google.protobuf.internal import containers as _containers
from google.protobuf import descriptor as _descriptor
from google.protobuf import message as _message
from collections.abc import Iterable as _Iterable, Mapping as _Mapping
from typing import ClassVar as _ClassVar, Optional as _Optional, Union as _Union

DESCRIPTOR: _descriptor.FileDescriptor

class OpenEventStreamRequest(_message.Message):
    __slots__ = ("summoner_name", "custom_session_id")
    SUMMONER_NAME_FIELD_NUMBER: _ClassVar[int]
    CUSTOM_SESSION_ID_FIELD_NUMBER: _ClassVar[int]
    summoner_name: str
    custom_session_id: str
    def __init__(self, summoner_name: _Optional[str] = ..., custom_session_id: _Optional[str] = ...) -> None: ...

class HeartbeatRequest(_message.Message):
    __slots__ = ("timestamp_ms",)
    TIMESTAMP_MS_FIELD_NUMBER: _ClassVar[int]
    timestamp_ms: int
    def __init__(self, timestamp_ms: _Optional[int] = ...) -> None: ...

class HeartbeatResponse(_message.Message):
    __slots__ = ("server_timestamp_ms", "pong")
    SERVER_TIMESTAMP_MS_FIELD_NUMBER: _ClassVar[int]
    PONG_FIELD_NUMBER: _ClassVar[int]
    server_timestamp_ms: int
    pong: bool
    def __init__(self, server_timestamp_ms: _Optional[int] = ..., pong: bool = ...) -> None: ...

class ConfirmIdentityRequest(_message.Message):
    __slots__ = ("summoner_name", "token")
    SUMMONER_NAME_FIELD_NUMBER: _ClassVar[int]
    TOKEN_FIELD_NUMBER: _ClassVar[int]
    summoner_name: str
    token: str
    def __init__(self, summoner_name: _Optional[str] = ..., token: _Optional[str] = ...) -> None: ...

class ConfirmIdentityResponse(_message.Message):
    __slots__ = ("success", "message")
    SUCCESS_FIELD_NUMBER: _ClassVar[int]
    MESSAGE_FIELD_NUMBER: _ClassVar[int]
    success: bool
    message: str
    def __init__(self, success: bool = ..., message: _Optional[str] = ...) -> None: ...

class GetActiveSessionsRequest(_message.Message):
    __slots__ = ()
    def __init__(self) -> None: ...

class GetActiveSessionsResponse(_message.Message):
    __slots__ = ("sessions", "total_count")
    SESSIONS_FIELD_NUMBER: _ClassVar[int]
    TOTAL_COUNT_FIELD_NUMBER: _ClassVar[int]
    sessions: _containers.RepeatedCompositeFieldContainer[SessionInfo]
    total_count: int
    def __init__(self, sessions: _Optional[_Iterable[_Union[SessionInfo, _Mapping]]] = ..., total_count: _Optional[int] = ...) -> None: ...

class SessionInfo(_message.Message):
    __slots__ = ("summoner_name", "custom_session_id", "connected_at_ms", "last_activity_ms")
    SUMMONER_NAME_FIELD_NUMBER: _ClassVar[int]
    CUSTOM_SESSION_ID_FIELD_NUMBER: _ClassVar[int]
    CONNECTED_AT_MS_FIELD_NUMBER: _ClassVar[int]
    LAST_ACTIVITY_MS_FIELD_NUMBER: _ClassVar[int]
    summoner_name: str
    custom_session_id: str
    connected_at_ms: int
    last_activity_ms: int
    def __init__(self, summoner_name: _Optional[str] = ..., custom_session_id: _Optional[str] = ..., connected_at_ms: _Optional[int] = ..., last_activity_ms: _Optional[int] = ...) -> None: ...
