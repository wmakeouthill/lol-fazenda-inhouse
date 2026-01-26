"""
Domain Entities

Entidades SQLAlchemy do domínio com comportamento rico (Rich Domain Model).
"""

from .player import Player
from .match import Match
from .queue_player import QueuePlayer
from .match_vote import MatchVote
from .discord_config import DiscordConfig
from .discord_lol_link import DiscordLolLink
from .setting import Setting
from .event_inbox import EventInbox

__all__ = [
    "Player",
    "Match",
    "QueuePlayer",
    "MatchVote",
    "DiscordConfig",
    "DiscordLolLink",
    "Setting",
    "EventInbox",
]
