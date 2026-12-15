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

# Values an agent or key id must never reach a URL path as.
_BAD_IDS: list[Any] = [True, False, "7", ".", "..", "7/../8", "7?x=1", 7.0, None]
_BOOL_MESSAGE = "^an id must be an integer, not bool$"


def _refused(value: Any) -> Any:
    """``pytest.raises`` for a refused id: exact for a bool, which
    ``_integer_id`` refuses itself, and loose otherwise, where the message
    comes from ``operator.index``."""
    return pytest.raises(
        TypeError, match=_BOOL_MESSAGE if isinstance(value, bool) else "integer"
    )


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
_METHODS = [("user", m) for m in _USER_CALLS] + [
    ("workspace", m) for m in _WORKSPACE_CALLS
]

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
    @pytest.mark.parametrize("agent_id", _BAD_IDS)
    @pytest.mark.parametrize(("kind", "method"), _METHODS)
    def test_bad_agent_id_is_refused(
        self, kind: str, method: str, agent_id: Any
    ) -> None:
        table = _USER_CALLS if kind == "user" else _WORKSPACE_CALLS
        calls: list[httpx.Request] = []
        with _client(kind, _recording(calls)) as c, _refused(agent_id):
            table[method](c.agents, agent_id)
        assert calls == []


class TestKeyIdIsChecked:
    @pytest.mark.parametrize("key_id", _BAD_IDS)
    @pytest.mark.parametrize("kind", ["user", "workspace"])
    def test_revoke_key(self, kind: str, key_id: Any) -> None:
        calls: list[httpx.Request] = []
        with _client(kind, _recording(calls)) as c, _refused(key_id):
            c.agents.revoke_key(7, key_id)
        assert calls == []


class _Index:
    def __init__(self, value: int) -> None:
        self._value = value

    def __index__(self) -> int:
        return self._value


class TestIndexObjectsAreAccepted:
    """Objects that implement ``__index__``, such as numpy integers, are accepted."""

    @pytest.mark.parametrize(
        ("kind", "raw_path"),
        [
            ("user", b"/v1/agents/7/api-key"),
            ("workspace", b"/v1/workspace/agents/7/api-key"),
        ],
    )
    def test_rotate_key(self, kind: str, raw_path: bytes) -> None:
        calls: list[httpx.Request] = []
        with _client(kind, _recording(calls, response("rotate_key"))) as c:
            c.agents.rotate_key(_Index(7))
        assert len(calls) == 1
        assert calls[0].url.raw_path == raw_path

    def test_revoke_key(self) -> None:
        calls: list[httpx.Request] = []
        with _user(_recording(calls, response("runtime_key_revoke"))) as c:
            c.agents.revoke_key(7, _Index(3))
        assert len(calls) == 1
        assert calls[0].url.raw_path == b"/v1/agents/7/api-keys/3"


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
