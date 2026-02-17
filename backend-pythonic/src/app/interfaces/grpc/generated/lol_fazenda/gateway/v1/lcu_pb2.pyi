from google.protobuf import descriptor as _descriptor
from google.protobuf import message as _message
from typing import ClassVar as _ClassVar, Optional as _Optional

DESCRIPTOR: _descriptor.FileDescriptor

class LcuRequest(_message.Message):
    __slots__ = ("method", "endpoint", "body_json")
    METHOD_FIELD_NUMBER: _ClassVar[int]
    ENDPOINT_FIELD_NUMBER: _ClassVar[int]
    BODY_JSON_FIELD_NUMBER: _ClassVar[int]
    method: str
    endpoint: str
    body_json: str
    def __init__(self, method: _Optional[str] = ..., endpoint: _Optional[str] = ..., body_json: _Optional[str] = ...) -> None: ...

class LcuResponse(_message.Message):
    __slots__ = ("status_code", "body_json", "error_message")
    STATUS_CODE_FIELD_NUMBER: _ClassVar[int]
    BODY_JSON_FIELD_NUMBER: _ClassVar[int]
    ERROR_MESSAGE_FIELD_NUMBER: _ClassVar[int]
    status_code: int
    body_json: str
    error_message: str
    def __init__(self, status_code: _Optional[int] = ..., body_json: _Optional[str] = ..., error_message: _Optional[str] = ...) -> None: ...
