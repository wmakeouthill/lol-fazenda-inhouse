from __future__ import annotations

import re
from pathlib import Path


REVISION_PATTERN = re.compile(
    r"""^revision(?:\s*:\s*str)?\s*=\s*["']([^"']+)["']""",
    re.MULTILINE,
)
MIGRATIONS_DIR = (
    Path(__file__).resolve().parents[2] / "migrations" / "versions"
)


def test_all_migration_revision_ids_fit_alembic_version_column() -> None:
    for migration_path in MIGRATIONS_DIR.glob("*.py"):
        if migration_path.name == "__init__.py":
            continue

        migration_source = migration_path.read_text(encoding="utf-8")
        revision_match = REVISION_PATTERN.search(migration_source)

        assert revision_match is not None, f"revision nao encontrada em {migration_path.name}"

        revision_id = revision_match.group(1)
        assert len(revision_id) <= 32, (
            f"revision '{revision_id}' excede 32 caracteres em {migration_path.name}"
        )
