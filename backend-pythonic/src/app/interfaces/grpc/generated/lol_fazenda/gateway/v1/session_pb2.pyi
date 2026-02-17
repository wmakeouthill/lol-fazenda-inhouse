from lol_fazenda.gateway.v1 import gateway_pb2 as _gateway_pb2
from google.protobuf import descriptor as _descriptor
from google.protobuf import message as _message
from typing import ClassVar as _ClassVar, Optional as _Optional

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
