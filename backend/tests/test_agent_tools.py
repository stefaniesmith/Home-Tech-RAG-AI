from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4

import pytest
from pydantic import ValidationError

from hometech.agent.tools import (
    DeviceArguments,
    SearchArguments,
    refresh_auth,
    search_manual,
    tool_json,
)
from hometech.models.retrieval import ToolFailure
from hometech.services.auth import AuthContext
from hometech.services.errors import ApplicationError


def test_strict_tool_arguments_and_scoped_search():
    with pytest.raises(ValidationError):
        DeviceArguments.model_validate({"user_id": str(uuid4())})
    with pytest.raises(ValidationError):
        SearchArguments.model_validate({"query": "question", "household_id": str(uuid4())})
    selected = uuid4()
    result = search_manual(
        None,
        SearchArguments(query="question", device_id=uuid4()),
        SimpleNamespace(device_id=selected),
        {},
    )
    assert isinstance(result, ToolFailure)
    assert "different device" in result.error
    assert "error" in tool_json(result)


def test_auth_refresh_uses_live_membership_and_rejects_expiration():
    auth = AuthContext(uuid4(), uuid4(), "session-hash", "csrf-token")
    household = uuid4()
    session = SimpleNamespace(expires_at=datetime.now(UTC) + timedelta(hours=1))
    member = SimpleNamespace(household_id=household)

    class Database:
        def get(self, model, key):
            return session if key == auth.session_hash else member

    refreshed = refresh_auth(Database(), auth)
    assert refreshed.household_id == household
    assert refreshed.user_id == auth.user_id
    session.expires_at = datetime.now(UTC) - timedelta(seconds=1)
    with pytest.raises(ApplicationError) as caught:
        refresh_auth(Database(), auth)
    assert caught.value.status_code == 401
