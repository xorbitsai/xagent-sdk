"""Task ids that reach a URL path are checked first.

The HTTP client folds ``"."`` and ``".."`` away, so an unchecked string task
id could send a request to another route: ``cancel("..")`` would reach
``POST /v1/chat/cancel``. Every ``TasksAPI`` method that names a task refuses
an id that is not an integer, or is a ``bool``, with ``TypeError`` before a
request is sent, on both clients that expose ``tasks``.
"""

from collections.abc import Callable
from typing import Any

import httpx
import pytest

from xagent_sdk import AgentClient, UserClient
from xagent_sdk.errors import TaskNotFound

from ._fixtures import error_envelope, response

_INTEGER_MESSAGE = "integer"
_KINDS = ["agent", "user"]
_BAD_IDS = [True, False, "10", "..", ".", "10/../11", 10.0, None]


def _open_events(t: Any, i: Any) -> Any:
    with t.events(i) as stream:
        return list(stream)


_CALLS: dict[str, Callable[[Any, Any], Any]] = {
    "append": lambda t, i: t.append(i, agent_id=7, message="next"),
    "reply": lambda t, i: t.reply(i, agent_id=7, message="yes"),
    "cancel": lambda t, i: t.cancel(i),
    "get": lambda t, i: t.get(i),
    "steps": lambda t, i: t.steps(i),
    "events": _open_events,
    "wait": lambda t, i: t.wait(i, timeout=0),
}

# (method, HTTP method, expected raw path, success status, fixture name)
_POSITIVE = [
    ("append", "POST", b"/v1/chat/tasks/10/messages", 202, "append_task"),
    ("reply", "POST", b"/v1/chat/tasks/10/reply", 202, "reply_task"),
    ("cancel", "POST", b"/v1/chat/tasks/10/cancel", 200, "cancel_task"),
    ("get", "GET", b"/v1/chat/tasks/10", 200, "task_info_completed"),
    ("steps", "GET", b"/v1/chat/tasks/10/steps", 200, "steps_full"),
    ("wait", "GET", b"/v1/chat/tasks/10", 200, "task_info_completed"),
]


def _client(kind: str, handler: Callable[[httpx.Request], httpx.Response]) -> Any:
    transport = httpx.MockTransport(handler)
    if kind == "agent":
        return AgentClient(
            api_key="test_key", base_url="https://test.example", transport=transport
        )
    return UserClient(
        personal_key="xag_personal_p_s",
        base_url="https://test.example",
        transport=transport,
    )


class TestTaskIdIsChecked:
    @pytest.mark.parametrize("task_id", _BAD_IDS)
    @pytest.mark.parametrize("method", list(_CALLS))
    @pytest.mark.parametrize("kind", _KINDS)
    def test_refused_before_any_request(
        self, kind: str, method: str, task_id: Any
    ) -> None:
        calls: list[httpx.Request] = []

        def handler(req: httpx.Request) -> httpx.Response:
            calls.append(req)
            return httpx.Response(200, json={})

        with (
            _client(kind, handler) as c,
            pytest.raises(TypeError, match=_INTEGER_MESSAGE),
        ):
            _CALLS[method](c.tasks, task_id)
        assert calls == []


class TestAppendChecksTheIdBeforeTheFeatureCheck:
    """With a ``response_format``, ``append`` asks ``GET /v1/features`` the
    first time on a client; the task id is refused before that request."""

    @pytest.mark.parametrize("task_id", _BAD_IDS)
    @pytest.mark.parametrize("kind", _KINDS)
    def test_refused_before_any_request(self, kind: str, task_id: Any) -> None:
        calls: list[httpx.Request] = []

        def handler(req: httpx.Request) -> httpx.Response:
            calls.append(req)
            return httpx.Response(200, json=response("features"))

        with (
            _client(kind, handler) as c,
            pytest.raises(TypeError, match=_INTEGER_MESSAGE),
        ):
            c.tasks.append(
                task_id, agent_id=7, message="next", response_format={"type": "text"}
            )
        assert calls == []


class TestIntegerTaskIdsReachTheExpectedPath:
    @pytest.mark.parametrize(
        ("method", "http_method", "raw_path", "status", "fixture"), _POSITIVE
    )
    @pytest.mark.parametrize("kind", _KINDS)
    def test_path(
        self,
        kind: str,
        method: str,
        http_method: str,
        raw_path: bytes,
        status: int,
        fixture: str,
    ) -> None:
        calls: list[httpx.Request] = []

        def handler(req: httpx.Request) -> httpx.Response:
            calls.append(req)
            return httpx.Response(status, json=response(fixture))

        with _client(kind, handler) as c:
            _CALLS[method](c.tasks, 10)

        assert len(calls) == 1
        assert calls[0].method == http_method
        assert calls[0].url.raw_path == raw_path

    @pytest.mark.parametrize("kind", _KINDS)
    def test_events_path(self, kind: str) -> None:
        calls: list[httpx.Request] = []

        def handler(req: httpx.Request) -> httpx.Response:
            calls.append(req)
            return httpx.Response(404, json=error_envelope("task_not_found"))

        with _client(kind, handler) as c, pytest.raises(TaskNotFound):
            _open_events(c.tasks, 10)

        assert len(calls) == 1
        assert calls[0].method == "GET"
        assert calls[0].url.raw_path == b"/v1/chat/tasks/10/events"
