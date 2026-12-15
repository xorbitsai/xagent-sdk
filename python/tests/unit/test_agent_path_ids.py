"""Agent and runtime key ids that reach a URL path are checked first.

``quote()`` leaves ``"."`` and ``".."`` alone and the HTTP client folds them
away, so an unchecked string id could send a request to another route. Every
method below refuses an id that is not an integer, or is a ``bool``, with
``TypeError`` before a request is sent.
"""

from collections.abc import Callable
from typing import Any

import httpx
import pytest

from xagent_sdk import UserClient
from xagent_sdk.cloud import WorkspaceClient

from ._fixtures import response

_INTEGER_MESSAGE = "integer"

_USER_CALLS: dict[str, Callable[[Any, Any], Any]] = {
    "rotate_key": lambda a, i: a.rotate_key(i),
    "list_keys": lambda a, i: a.list_keys(i),
    "revoke_key": lambda a, i: a.revoke_key(i, 3),
    "get_skills": lambda a, i: a.get_skills(i),
    "replace_skills": lambda a, i: a.replace_skills(i, []),
}
_WORKSPACE_CALLS: dict[str, Callable[[Any, Any], Any]] = {
    "rotate_key": lambda a, i: a.rotate_key(i),
    "list_keys": lambda a, i: a.list_keys(i),
    "revoke_key": lambda a, i: a.revoke_key(i, 3),
}
_KEY_ID_CALLS: dict[str, Callable[[Any, Any], Any]] = {
    "user": lambda a, k: a.revoke_key(7, k),
    "workspace": lambda a, k: a.revoke_key(7, k),
}

# (client kind, method, HTTP method, expected raw path, fixture name)
_POSITIVE = [
    ("user", "rotate_key", "POST", b"/v1/agents/7/api-key", "rotate_key"),
    ("user", "list_keys", "GET", b"/v1/agents/7/api-keys", "runtime_keys_list"),
    (
        "user",
        "revoke_key",
        "DELETE",
        b"/v1/agents/7/api-keys/3",
        "runtime_key_revoke",
    ),
    ("user", "get_skills", "GET", b"/v1/agents/7/skills", "agent_skills"),
    (
        "user",
        "replace_skills",
        "PUT",
        b"/v1/agents/7/skills",
        "agent_skills_update",
    ),
    (
        "workspace",
        "rotate_key",
        "POST",
        b"/v1/workspace/agents/7/api-key",
        "rotate_key",
    ),
    (
        "workspace",
        "list_keys",
        "GET",
        b"/v1/workspace/agents/7/api-keys",
        "runtime_keys_list",
    ),
    (
        "workspace",
        "revoke_key",
        "DELETE",
        b"/v1/workspace/agents/7/api-keys/3",
        "runtime_key_revoke",
    ),
]


def _recording(
    calls: list[httpx.Request], body: dict[str, Any] | list[Any] | None = None
) -> Callable[[httpx.Request], httpx.Response]:
    def handler(req: httpx.Request) -> httpx.Response:
        calls.append(req)
        return httpx.Response(200, json={} if body is None else body)

    return handler


def _user(handler: Callable[[httpx.Request], httpx.Response]) -> UserClient:
    return UserClient(
        personal_key="xag_personal_p_s",
        base_url="https://test.example",
        transport=httpx.MockTransport(handler),
    )


def _workspace(handler: Callable[[httpx.Request], httpx.Response]) -> WorkspaceClient:
    return WorkspaceClient(
        workspace_key="xag_workspace_p_s",
        base_url="https://test.example",
        transport=httpx.MockTransport(handler),
    )


def _client(kind: str, handler: Callable[[httpx.Request], httpx.Response]) -> Any:
    return _user(handler) if kind == "user" else _workspace(handler)


class TestAgentIdIsChecked:
    @pytest.mark.parametrize("agent_id", [True, False, "7", "..", 7.0])
    @pytest.mark.parametrize("method", list(_USER_CALLS))
    def test_user_methods(self, method: str, agent_id: Any) -> None:
        calls: list[httpx.Request] = []
        with (
            _user(_recording(calls)) as c,
            pytest.raises(TypeError, match=_INTEGER_MESSAGE),
        ):
            _USER_CALLS[method](c.agents, agent_id)
        assert calls == []

    @pytest.mark.parametrize("agent_id", [True, False, "7", "..", 7.0])
    @pytest.mark.parametrize("method", list(_WORKSPACE_CALLS))
    def test_workspace_methods(self, method: str, agent_id: Any) -> None:
        calls: list[httpx.Request] = []
        with (
            _workspace(_recording(calls)) as c,
            pytest.raises(TypeError, match=_INTEGER_MESSAGE),
        ):
            _WORKSPACE_CALLS[method](c.agents, agent_id)
        assert calls == []


class TestKeyIdIsChecked:
    @pytest.mark.parametrize("key_id", [True, "..", "3"])
    @pytest.mark.parametrize("kind", ["user", "workspace"])
    def test_revoke_key(self, kind: str, key_id: Any) -> None:
        calls: list[httpx.Request] = []
        with (
            _client(kind, _recording(calls)) as c,
            pytest.raises(TypeError, match=_INTEGER_MESSAGE),
        ):
            _KEY_ID_CALLS[kind](c.agents, key_id)
        assert calls == []


class TestIntegerIdsReachTheExpectedPath:
    @pytest.mark.parametrize(
        ("kind", "method", "http_method", "raw_path", "fixture"), _POSITIVE
    )
    def test_path(
        self, kind: str, method: str, http_method: str, raw_path: bytes, fixture: str
    ) -> None:
        calls: list[httpx.Request] = []
        calls_table = _USER_CALLS if kind == "user" else _WORKSPACE_CALLS
        with _client(kind, _recording(calls, response(fixture))) as c:
            calls_table[method](c.agents, 7)

        assert len(calls) == 1
        assert calls[0].method == http_method
        assert calls[0].url.raw_path == raw_path
