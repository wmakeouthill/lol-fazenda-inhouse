import os

import pytest

os.environ["DEBUG"] = "false"
COMPLETED_STATUS = "completed"


class _FakeScalars:
    def all(self):
        return []


class _FakeResult:
    def __init__(self, scalar_value=0):
        self._scalar_value = scalar_value

    def scalars(self):
        return _FakeScalars()

    def scalar(self):
        return self._scalar_value


class _FakeSession:
    def __init__(self, scalar_values=None):
        self.statements = []
        self._scalar_values = list(scalar_values or [])

    async def execute(self, statement):
        self.statements.append(statement)
        scalar_value = self._scalar_values.pop(0) if self._scalar_values else 0
        return _FakeResult(scalar_value=scalar_value)


class _FakeMatchService:
    def _to_response(self, match):
        raise AssertionError("No match should be serialized in this test")


def _compiled_sql(statement) -> str:
    return str(statement.compile(compile_kwargs={"literal_binds": True}))


def _get_router_functions():
    from app.interfaces.api.v1.match_router import (  # noqa: PLC0415
        get_custom_matches,
        get_custom_matches_count,
    )

    return get_custom_matches, get_custom_matches_count


@pytest.mark.asyncio
async def test_custom_matches_list_filters_only_completed_matches():
    get_custom_matches, _ = _get_router_functions()
    session = _FakeSession(scalar_values=[0, 1])

    response = await get_custom_matches(
        "FZD Ratoso#fzd",
        offset=0,
        limit=10,
        service=_FakeMatchService(),
        session=session,
    )

    assert response["total"] == 1
    assert response["pagination"]["total"] == 1
    for statement in session.statements:
        assert (
            f"custom_matches.status = '{COMPLETED_STATUS}'"
            in _compiled_sql(statement)
        )


@pytest.mark.asyncio
async def test_custom_matches_count_filters_only_completed_matches():
    _, get_custom_matches_count = _get_router_functions()
    session = _FakeSession(scalar_values=[1])

    response = await get_custom_matches_count("FZD Ratoso#fzd", session=session)

    assert response == {"success": True, "count": 1}
    assert f"custom_matches.status = '{COMPLETED_STATUS}'" in _compiled_sql(
        session.statements[0]
    )
