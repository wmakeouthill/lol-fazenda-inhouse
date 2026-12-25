"""
Custom rank resolution based on custom MMR.
"""

from dataclasses import dataclass
from typing import Final


DEFAULT_CUSTOM_RANK_MMR = 1000


@dataclass(frozen=True)
class CustomRankInfo:
    """Resolved custom rank metadata."""

    key: str
    name: str
    short_name: str
    order: int
    color: str
    badge_variant: str

    def to_snake_case_dict(self) -> dict[str, str | int]:
        return {
            "custom_rank_key": self.key,
            "custom_rank_name": self.name,
            "custom_rank_short_name": self.short_name,
            "custom_rank_color": self.color,
            "custom_rank_order": self.order,
            "custom_rank_badge_variant": self.badge_variant,
        }

    def to_camel_case_dict(self) -> dict[str, str | int]:
        return {
            "customRankKey": self.key,
            "customRankName": self.name,
            "customRankShortName": self.short_name,
            "customRankColor": self.color,
            "customRankOrder": self.order,
            "customRankBadgeVariant": self.badge_variant,
        }


@dataclass(frozen=True)
class _CustomRankTier:
    min_mmr: int
    max_mmr: int | None
    info: CustomRankInfo

    def matches(self, custom_mmr: int) -> bool:
        if custom_mmr < self.min_mmr:
            return False
        if self.max_mmr is None:
            return True
        return custom_mmr <= self.max_mmr


_CUSTOM_RANK_TIERS: Final[tuple[_CustomRankTier, ...]] = (
    _CustomRankTier(
        min_mmr=0,
        max_mmr=2099,
        info=CustomRankInfo(
            key="fazendeiro_bagre",
            name="Fazendeiro Bagre",
            short_name="Bagre",
            order=1,
            color="#7C8A99",
            badge_variant="low",
        ),
    ),
    _CustomRankTier(
        min_mmr=2100,
        max_mmr=2399,
        info=CustomRankInfo(
            key="peao_do_curral",
            name="Peao do Curral",
            short_name="Peao",
            order=2,
            color="#A06A3B",
            badge_variant="warm",
        ),
    ),
    _CustomRankTier(
        min_mmr=2400,
        max_mmr=2699,
        info=CustomRankInfo(
            key="fazendeiro_medio",
            name="Fazendeiro Medio",
            short_name="Medio",
            order=3,
            color="#C28C4C",
            badge_variant="warm",
        ),
    ),
    _CustomRankTier(
        min_mmr=2700,
        max_mmr=2999,
        info=CustomRankInfo(
            key="capataz_do_pasto",
            name="Capataz do Pasto",
            short_name="Capataz",
            order=4,
            color="#5E9C67",
            badge_variant="field",
        ),
    ),
    _CustomRankTier(
        min_mmr=3000,
        max_mmr=3299,
        info=CustomRankInfo(
            key="barao_da_roca",
            name="Barao da Roca",
            short_name="Barao",
            order=5,
            color="#3E8A5A",
            badge_variant="field",
        ),
    ),
    _CustomRankTier(
        min_mmr=3300,
        max_mmr=3599,
        info=CustomRankInfo(
            key="coronel_do_curral",
            name="Coronel do Curral",
            short_name="Coronel",
            order=6,
            color="#B07832",
            badge_variant="high",
        ),
    ),
    _CustomRankTier(
        min_mmr=3600,
        max_mmr=3899,
        info=CustomRankInfo(
            key="rei_do_gado",
            name="Rei do Gado",
            short_name="Rei do Gado",
            order=7,
            color="#D4AF37",
            badge_variant="elite",
        ),
    ),
    _CustomRankTier(
        min_mmr=3900,
        max_mmr=4199,
        info=CustomRankInfo(
            key="fazendeiro_leao",
            name="Fazendeiro Leao",
            short_name="Leao",
            order=8,
            color="#D86C3F",
            badge_variant="elite",
        ),
    ),
    _CustomRankTier(
        min_mmr=4200,
        max_mmr=None,
        info=CustomRankInfo(
            key="lenda_da_fazenda",
            name="Lenda da Fazenda",
            short_name="Lenda",
            order=9,
            color="#F3D27A",
            badge_variant="legend",
        ),
    ),
)


def normalize_custom_mmr(custom_mmr: int | None) -> int:
    """Normalizes nullable MMR values into a safe integer."""
    return int(custom_mmr or DEFAULT_CUSTOM_RANK_MMR)


def resolve_custom_rank(custom_mmr: int | None) -> CustomRankInfo:
    """Resolves the themed farm rank for a given custom MMR."""
    normalized_mmr = normalize_custom_mmr(custom_mmr)
    for tier in _CUSTOM_RANK_TIERS:
        if tier.matches(normalized_mmr):
            return tier.info
    below = normalized_mmr < _CUSTOM_RANK_TIERS[0].min_mmr
    return _CUSTOM_RANK_TIERS[0 if below else -1].info


def resolve_custom_rank_fields(custom_mmr: int | None) -> dict[str, str | int]:
    """Returns flat snake_case rank fields for API payloads."""
    return resolve_custom_rank(custom_mmr).to_snake_case_dict()


def resolve_custom_rank_camel_case_fields(
    custom_mmr: int | None,
) -> dict[str, str | int]:
    """Returns flat camelCase rank fields for legacy frontend payloads."""
    return resolve_custom_rank(custom_mmr).to_camel_case_dict()
