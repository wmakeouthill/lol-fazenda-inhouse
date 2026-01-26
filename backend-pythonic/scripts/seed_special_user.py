"""
Seed Special User

Adiciona um summoner ao setting system.special_users.
Uso:
  python scripts/seed_special_user.py "FZD Ratoso#fzd"
"""

import asyncio
import sys

from app.infrastructure.database.session import AsyncSessionLocal
from app.infrastructure.repositories.setting_repository_impl import SQLAlchemySettingRepository

DEFAULT_SUMMONER = "FZD Ratoso#fzd"
SETTING_KEY = "system.special_users"
LEGACY_KEY = "special_users"


def _normalize_list(value: str) -> list[str]:
    return [item.strip() for item in value.split(",") if item.strip()]


async def seed_special_user(summoner_name: str) -> None:
    async with AsyncSessionLocal() as session:
        repo = SQLAlchemySettingRepository(session)

        current = await repo.get_value(SETTING_KEY, "")
        if not current:
            current = await repo.get_value(LEGACY_KEY, "")

        users = set(_normalize_list(current))
        if summoner_name not in users:
            users.add(summoner_name)
            await repo.set_value(SETTING_KEY, ",".join(sorted(users)))
            await session.commit()
        else:
            await session.commit()


def main() -> None:
    summoner_name = DEFAULT_SUMMONER
    if len(sys.argv) > 1:
        summoner_name = sys.argv[1]
    asyncio.run(seed_special_user(summoner_name))


if __name__ == "__main__":
    main()
