"""End-to-end checks for ``UserClient.mcp_servers`` against a real backend.

Besides ``XAGENT_BASE_URL`` and ``XAGENT_PERSONAL_KEY`` these tests need
``XAGENT_E2E_MCP_URL``: the URL of a streamable_http MCP server the
backend may reach. The tests create a connector pointing at it, with a
unique name, through the raw HTTP API and delete it afterwards; the write
test creates and deletes its own connector through the SDK. Without
the variable they are skipped; with it, a failure to set the connector up
fails the test instead of skipping it.

The share test changes team state, so it needs a second opt-in:
``XAGENT_E2E_TEAM_SHARING=admin``. It requires a server that supports team
sharing and a key holder who is on a team and is its admin. Without the
variable it is skipped before it touches team state; with it, a 403, 404 or
405 fails the test. Once the share is sent, the test tries to stop sharing
the connector before the fixture deletes it, even when an earlier step
failed. If that last unshare fails for any reason other than the connector
being gone, the test fails with that error, because the connector may still
be shared with the team: the fixture's delete removes only the key
holder's own link.
"""

import contextlib
import os
import uuid
from collections.abc import Iterator

import httpx
import pytest

from xagent_sdk import (
    ConnectorNameConflict,
    ConnectorNotFound,
    ConnectorUnavailable,
    UserClient,
)

pytestmark = pytest.mark.e2e


@pytest.fixture
def seeded_connector() -> Iterator[dict[str, object]]:
    mcp_url = os.environ.get("XAGENT_E2E_MCP_URL")
    base_url = os.environ.get("XAGENT_BASE_URL")
    key = os.environ.get("XAGENT_PERSONAL_KEY")
    if not (mcp_url and base_url and key):
        pytest.skip(
            "MCP connector e2e requires XAGENT_E2E_MCP_URL, XAGENT_BASE_URL "
            "and XAGENT_PERSONAL_KEY"
        )
    name = f"sdk-e2e-{uuid.uuid4().hex[:8]}"
    with httpx.Client(
        base_url=base_url, headers={"Authorization": f"Bearer {key}"}, timeout=30.0
    ) as http:
        created = http.post(
            "/v1/mcp-servers",
            json={"name": name, "transport": "streamable_http", "url": mcp_url},
        )
        assert created.status_code == 200, created.text
        body: dict[str, object] = created.json()
        try:
            yield body
        finally:
            http.delete(f"/v1/mcp-servers/{body['id']}")


def test_list_and_get_a_connector(
    user_client: UserClient, seeded_connector: dict[str, object]
) -> None:
    server_id = seeded_connector["id"]
    assert isinstance(server_id, int)

    listed = {s.id: s for s in user_client.mcp_servers.list()}
    assert server_id in listed
    assert listed[server_id].access == "own"

    server = user_client.mcp_servers.get(server_id)
    assert server.name == seeded_connector["name"]
    assert server.enabled is True


def test_list_the_tools_of_a_connector(
    user_client: UserClient, seeded_connector: dict[str, object]
) -> None:
    server_id = seeded_connector["id"]
    assert isinstance(server_id, int)

    result = user_client.mcp_servers.list_tools(server_id)
    assert result.id == server_id
    assert result.tools
    assert all(tool.mcp_name for tool in result.tools)


def test_get_a_connector_that_does_not_exist(user_client: UserClient) -> None:
    with pytest.raises(ConnectorNotFound) as exc:
        user_client.mcp_servers.get(2**31 - 1)
    assert exc.value.http_status == 404


def test_create_update_switch_and_delete_a_connector(user_client: UserClient) -> None:
    mcp_url = os.environ.get("XAGENT_E2E_MCP_URL")
    if not mcp_url:
        pytest.skip("MCP connector e2e requires XAGENT_E2E_MCP_URL")
    name = f"sdk-e2e-{uuid.uuid4().hex[:8]}"
    api = user_client.mcp_servers
    server_id: int | None = None
    try:
        created = api.create(name=name, transport="streamable_http", url=mcp_url)
        server_id = created.id
        assert created.name == name
        assert created.enabled is True

        # A second create with the same name is refused, and the conflict
        # names the connector the first call made.
        with pytest.raises(ConnectorNameConflict) as conflict:
            api.create(name=name, transport="streamable_http", url=mcp_url)
        assert conflict.value.details is not None
        assert conflict.value.details["connector_id"] == server_id

        updated = api.update(server_id, description="sdk e2e")
        assert updated.description == "sdk e2e"
        assert updated.name == name

        off = api.set_enabled(server_id, False)
        assert off.enabled is False
        with pytest.raises(ConnectorUnavailable) as unavailable:
            api.list_tools(server_id)
        assert unavailable.value.details is not None
        assert unavailable.value.details["reason"] == "disabled"

        on = api.set_enabled(server_id, True)
        assert on.enabled is True

        api.delete(server_id)
        with pytest.raises(ConnectorNotFound):
            api.delete(server_id)
        server_id = None
    finally:
        if server_id is not None:
            with contextlib.suppress(Exception):
                api.delete(server_id)


def test_share_and_unshare_a_connector(
    user_client: UserClient, seeded_connector: dict[str, object]
) -> None:
    if os.environ.get("XAGENT_E2E_TEAM_SHARING") != "admin":
        pytest.skip("team sharing e2e requires XAGENT_E2E_TEAM_SHARING=admin")
    server_id = seeded_connector["id"]
    assert isinstance(server_id, int)
    api = user_client.mcp_servers

    try:
        shared = api.share(server_id)
        assert shared.shared_with_team is True

        # Sharing again changes nothing.
        assert api.share(server_id).shared_with_team is True
        assert api.get(server_id).shared_with_team is True
        listed = {s.id: s for s in api.list()}
        assert listed[server_id].shared_with_team is True

        result = api.unshare(server_id)
        # The creator keeps their own link, so the connector is not deleted.
        assert result.id == server_id
        assert result.connector_deleted is False
        assert api.get(server_id).shared_with_team is False

        again = api.unshare(server_id)
        assert again.id == server_id
        assert again.connector_deleted is False
    finally:
        # A connector that no longer exists cannot stay shared, so only that
        # error is ignored. Any other failure fails the test: the fixture then
        # deletes only the key holder's own link, and the team may still
        # share the connector.
        with contextlib.suppress(ConnectorNotFound):
            api.unshare(server_id)
