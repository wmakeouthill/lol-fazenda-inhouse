from google.protobuf.internal import containers as _containers
from google.protobuf import descriptor as _descriptor
from google.protobuf import message as _message
from collections.abc import Iterable as _Iterable, Mapping as _Mapping
from typing import ClassVar as _ClassVar, Optional as _Optional, Union as _Union

DESCRIPTOR: _descriptor.FileDescriptor

class GetDiscordStatusRequest(_message.Message):
    __slots__ = ()
    def __init__(self) -> None: ...

class GetDiscordStatusResponse(_message.Message):
    __slots__ = ("ready", "bot_name")
    READY_FIELD_NUMBER: _ClassVar[int]
    BOT_NAME_FIELD_NUMBER: _ClassVar[int]
    ready: bool
    bot_name: str
    def __init__(self, ready: bool = ..., bot_name: _Optional[str] = ...) -> None: ...

class GetDiscordOnlineUsersRequest(_message.Message):
    __slots__ = ()
    def __init__(self) -> None: ...

class GetDiscordOnlineUsersResponse(_message.Message):
    __slots__ = ("users",)
    USERS_FIELD_NUMBER: _ClassVar[int]
    users: _containers.RepeatedCompositeFieldContainer[DiscordUser]
    def __init__(self, users: _Optional[_Iterable[_Union[DiscordUser, _Mapping]]] = ...) -> None: ...

class DiscordUser(_message.Message):
    __slots__ = ("id", "username", "status")
    ID_FIELD_NUMBER: _ClassVar[int]
    USERNAME_FIELD_NUMBER: _ClassVar[int]
    STATUS_FIELD_NUMBER: _ClassVar[int]
    id: str
    username: str
    status: str
    def __init__(self, id: _Optional[str] = ..., username: _Optional[str] = ..., status: _Optional[str] = ...) -> None: ...

class MoveDiscordToTeamsRequest(_message.Message):
    __slots__ = ("match_id",)
    MATCH_ID_FIELD_NUMBER: _ClassVar[int]
    match_id: int
    def __init__(self, match_id: _Optional[int] = ...) -> None: ...

class MoveDiscordToTeamsResponse(_message.Message):
    __slots__ = ("success", "moved_count")
    SUCCESS_FIELD_NUMBER: _ClassVar[int]
    MOVED_COUNT_FIELD_NUMBER: _ClassVar[int]
    success: bool
    moved_count: int
    def __init__(self, success: bool = ..., moved_count: _Optional[int] = ...) -> None: ...

class MoveDiscordToLobbyRequest(_message.Message):
    __slots__ = ("match_id",)
    MATCH_ID_FIELD_NUMBER: _ClassVar[int]
    match_id: int
    def __init__(self, match_id: _Optional[int] = ...) -> None: ...

class MoveDiscordToLobbyResponse(_message.Message):
    __slots__ = ("success", "moved_count")
    SUCCESS_FIELD_NUMBER: _ClassVar[int]
    MOVED_COUNT_FIELD_NUMBER: _ClassVar[int]
    success: bool
    moved_count: int
    def __init__(self, success: bool = ..., moved_count: _Optional[int] = ...) -> None: ...

class GetVoiceChannelsRequest(_message.Message):
    __slots__ = ()
    def __init__(self) -> None: ...

class GetVoiceChannelsResponse(_message.Message):
    __slots__ = ("channels",)
    CHANNELS_FIELD_NUMBER: _ClassVar[int]
    channels: _containers.RepeatedCompositeFieldContainer[VoiceChannel]
    def __init__(self, channels: _Optional[_Iterable[_Union[VoiceChannel, _Mapping]]] = ...) -> None: ...

class VoiceChannel(_message.Message):
    __slots__ = ("id", "name", "members")
    ID_FIELD_NUMBER: _ClassVar[int]
    NAME_FIELD_NUMBER: _ClassVar[int]
    MEMBERS_FIELD_NUMBER: _ClassVar[int]
    id: str
    name: str
    members: _containers.RepeatedScalarFieldContainer[str]
    def __init__(self, id: _Optional[str] = ..., name: _Optional[str] = ..., members: _Optional[_Iterable[str]] = ...) -> None: ...
