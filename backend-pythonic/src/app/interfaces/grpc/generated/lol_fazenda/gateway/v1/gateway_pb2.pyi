from google.protobuf import descriptor as _descriptor
from google.protobuf import message as _message
from typing import ClassVar as _ClassVar, Optional as _Optional

DESCRIPTOR: _descriptor.FileDescriptor

class GatewayEvent(_message.Message):
    __slots__ = ("event_type", "timestamp_ms", "message_id", "payload_json", "match_id")
    EVENT_TYPE_FIELD_NUMBER: _ClassVar[int]
    TIMESTAMP_MS_FIELD_NUMBER: _ClassVar[int]
    MESSAGE_ID_FIELD_NUMBER: _ClassVar[int]
    PAYLOAD_JSON_FIELD_NUMBER: _ClassVar[int]
    MATCH_ID_FIELD_NUMBER: _ClassVar[int]
    event_type: str
    timestamp_ms: int
    message_id: str
    payload_json: str
    match_id: int
    def __init__(self, event_type: _Optional[str] = ..., timestamp_ms: _Optional[int] = ..., message_id: _Optional[str] = ..., payload_json: _Optional[str] = ..., match_id: _Optional[int] = ...) -> None: ...
