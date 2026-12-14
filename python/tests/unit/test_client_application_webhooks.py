"""Tests for ``UserClient.client_applications.webhooks``
(``/v1/client-applications/{id}/webhooks``).

Wire bodies come from ``shared/fixtures/v1/`` so the tests consume the
same canonical JSON a real server sends.
"""

import copy
import json
from collections import deque
from collections.abc import Callable
from datetime import datetime
from typing import Any, cast

import httpx
import pytest

from xagent_sdk import (
    ClientApplicationNotFound,
    ClientApplicationWebhook,
    ClientApplicationWebhookSent,
    InternalError,
    InvalidInput,
    MalformedResponse,
    RateLimited,
    TeamAdminRequired,
    TemporarilyUnavailable,
    UserClient,
    WebhookDelivery,
    WebhookDeliveryNotFound,
    WebhookDeliveryState,
    WebhookDisabledReason,
    WebhookNotFound,
    WebhookSendResult,
    WebhookStateConflict,
    WebhookVerificationPurpose,
    WebhookVerificationStatus,
    XAgentError,
)
from xagent_sdk._client_applications import ClientApplicationWebhooksAPI

from ._fixtures import error_envelope, response

_Handler = Callable[[httpx.Request], httpx.Response]
_Call = Callable[[UserClient], object]


def _make_user(handler: _Handler) -> UserClient:
    return UserClient(
        personal_key="xag_personal_p_s",
        base_url="https://test.example",
        transport=httpx.MockTransport(handler),
    )


def _sent_body() -> dict[str, Any]:
    return copy.deepcopy(response("client_application_webhook_sent"))


def _hook_body() -> dict[str, Any]:
    return copy.deepcopy(response("client_application_webhook"))


def _hooks_body() -> list[dict[str, Any]]:
    return cast(
        list[dict[str, Any]],
        copy.deepcopy(response("client_application_webhooks_list")),
    )


def _deliveries_body() -> list[dict[str, Any]]:
    return cast(
        list[dict[str, Any]],
        copy.deepcopy(response("client_application_webhook_deliveries")),
    )


def _delivery_body() -> dict[str, Any]:
    return copy.deepcopy(response("client_application_webhook_delivery"))


# One canonical call per method, the request it must send, and the fixture
# a real server answers it with. Shared by the route, parsing and
# unexpected-response tests below.
_CALLS: dict[str, _Call] = {
    "list": lambda u: u.client_applications.webhooks.list(7),
    "create": lambda u: u.client_applications.webhooks.create(
        7, url="https://hooks.example.com/a", event_types=["message_sent"]
    ),
    "update": lambda u: u.client_applications.webhooks.update(
        7, 12, description="Help center"
    ),
    "verify": lambda u: u.client_applications.webhooks.verify(7, 12, "abc"),
    "resend_verification": lambda u: u.client_applications.webhooks.resend_verification(
        7, 12
    ),
    "delete": lambda u: u.client_applications.webhooks.delete(7, 12),
    "list_deliveries": lambda u: u.client_applications.webhooks.list_deliveries(7, 12),
    "retry_delivery": lambda u: u.client_applications.webhooks.retry_delivery(
        7, 12, 502
    ),
    "retry_attention": lambda u: u.client_applications.webhooks.retry_attention(7, 12),
}
_ROUTES: dict[str, tuple[str, bytes]] = {
    "list": ("GET", b"/v1/client-applications/7/webhooks"),
    "create": ("POST", b"/v1/client-applications/7/webhooks"),
    "update": ("PATCH", b"/v1/client-applications/7/webhooks/12"),
    "verify": ("POST", b"/v1/client-applications/7/webhooks/12/verify"),
    "resend_verification": (
        "POST",
        b"/v1/client-applications/7/webhooks/12/verification",
    ),
    "delete": ("DELETE", b"/v1/client-applications/7/webhooks/12"),
    "list_deliveries": ("GET", b"/v1/client-applications/7/webhooks/12/deliveries"),
    "retry_delivery": (
        "POST",
        b"/v1/client-applications/7/webhooks/12/deliveries/502/retry",
    ),
    "retry_attention": (
        "POST",
        b"/v1/client-applications/7/webhooks/12/retry-attention",
    ),
}
_EXPECTED_BODIES: dict[str, object] = {
    "list": None,
    "create": {
        "url": "https://hooks.example.com/a",
        "event_types": ["message_sent"],
        "enabled": True,
    },
    "update": {"description": "Help center"},
    "verify": {"challenge": "abc"},
    "resend_verification": None,
    "delete": None,
    "list_deliveries": None,
    "retry_delivery": None,
    "retry_attention": None,
}
# (success status, fixture); a method that answers without a body has no
# fixture.
_OK: dict[str, tuple[int, str | None]] = {
    "list": (200, "client_application_webhooks_list"),
    "create": (201, "client_application_webhook_sent"),
    "update": (200, "client_application_webhook_sent"),
    "verify": (200, "client_application_webhook"),
    "resend_verification": (200, "client_application_webhook_sent"),
    "delete": (204, None),
    "list_deliveries": (200, "client_application_webhook_deliveries"),
    "retry_delivery": (200, "client_application_webhook_delivery"),
    "retry_attention": (200, "client_application_webhook_retry_attention"),
}
# Methods whose success carries no body and so is not decoded as JSON.
_NO_CONTENT_METHODS = frozenset({"delete"})
_JSON_METHODS = [m for m in _ROUTES if m not in _NO_CONTENT_METHODS]


def _ok_response(method: str) -> httpx.Response:
    status, fixture = _OK[method]
    if fixture is None:
        return httpx.Response(status)
    return httpx.Response(status, json=response(fixture))


class TestRoutes:
    @pytest.mark.parametrize("method", list(_ROUTES))
    def test_methods_send_expected_method_path_and_body(self, method: str) -> None:
        # Member binding: a public method added to the namespace has to be
        # registered here, and so is covered by every table-driven test.
        public = {
            n for n in vars(ClientApplicationWebhooksAPI) if not n.startswith("_")
        }
        assert set(_ROUTES) == public
        assert set(_ROUTES) == set(_CALLS) == set(_EXPECTED_BODIES) == set(_OK)

        captured: list[httpx.Request] = []

        def handler(req: httpx.Request) -> httpx.Response:
            captured.append(req)
            return _ok_response(method)

        with _make_user(handler) as c:
            _CALLS[method](c)

        http_method, raw_path = _ROUTES[method]
        assert len(captured) == 1
        assert captured[0].method == http_method
        assert captured[0].url.raw_path == raw_path
        assert captured[0].headers["authorization"] == "Bearer xag_personal_p_s"
        expected_body = _EXPECTED_BODIES[method]
        if expected_body is None:
            assert captured[0].content == b""
        else:
            assert json.loads(captured[0].content) == expected_body

    def test_the_namespace_hangs_off_the_client_applications_namespace(self) -> None:
        user = UserClient(personal_key="k", base_url="https://t")
        webhooks = user.client_applications.webhooks
        assert isinstance(webhooks, ClientApplicationWebhooksAPI)
        assert webhooks._client is user


class TestListDeliveriesQuery:
    @pytest.mark.parametrize(
        ("kwargs", "query"),
        [
            ({}, b""),
            ({"state": "needs_attention"}, b"?state=needs_attention"),
            (
                {"state": WebhookDeliveryState.NEEDS_ATTENTION},
                b"?state=needs_attention",
            ),
            ({"limit": 20}, b"?limit=20"),
            (
                {"state": WebhookDeliveryState.NEEDS_ATTENTION, "limit": 20},
                b"?state=needs_attention&limit=20",
            ),
            # Not checked locally: the server decides. A value is encoded
            # whole, so it cannot add a second query parameter.
            ({"state": "a&b=c"}, b"?state=a%26b%3Dc"),
            ({"limit": 0}, b"?limit=0"),
        ],
    )
    def test_state_and_limit_are_sent_as_given(
        self, kwargs: dict[str, Any], query: bytes
    ) -> None:
        captured: list[httpx.Request] = []

        def handler(req: httpx.Request) -> httpx.Response:
            captured.append(req)
            return httpx.Response(200, json=_deliveries_body())

        with _make_user(handler) as c:
            c.client_applications.webhooks.list_deliveries(7, 12, **kwargs)
        assert (
            captured[0].url.raw_path
            == b"/v1/client-applications/7/webhooks/12/deliveries" + query
        )


def _create(user: UserClient, **kwargs: Any) -> ClientApplicationWebhookSent:
    params: dict[str, Any] = {
        "url": "https://hooks.example.com/a",
        "event_types": ["message_sent"],
    }
    params.update(kwargs)
    return user.client_applications.webhooks.create(7, **params)


def _patch(user: UserClient, **kwargs: Any) -> ClientApplicationWebhookSent:
    return user.client_applications.webhooks.update(7, 12, **kwargs)


class TestCreateBody:
    def test_the_default_body(self) -> None:
        captured: list[httpx.Request] = []

        def handler(req: httpx.Request) -> httpx.Response:
            captured.append(req)
            return httpx.Response(201, json=_sent_body())

        with _make_user(handler) as c:
            _create(c)
        assert json.loads(captured[0].content) == {
            "url": "https://hooks.example.com/a",
            "event_types": ["message_sent"],
            "enabled": True,
        }

    def test_description_and_enabled_are_sent_when_given(self) -> None:
        captured: list[httpx.Request] = []

        def handler(req: httpx.Request) -> httpx.Response:
            captured.append(req)
            return httpx.Response(201, json=_sent_body())

        with _make_user(handler) as c:
            _create(
                c,
                description="Help center",
                enabled=False,
                event_types=("message_sent", "response_failed"),
            )
        assert json.loads(captured[0].content) == {
            "url": "https://hooks.example.com/a",
            "event_types": ["message_sent", "response_failed"],
            "enabled": False,
            "description": "Help center",
        }

    def test_event_types_of_any_iterable_are_sent_as_a_json_array(self) -> None:
        captured: list[httpx.Request] = []

        def handler(req: httpx.Request) -> httpx.Response:
            captured.append(req)
            return httpx.Response(201, json=_sent_body())

        with _make_user(handler) as c:
            _create(c, event_types=deque(["message_sent", "response_failed"]))
        assert json.loads(captured[0].content)["event_types"] == [
            "message_sent",
            "response_failed",
        ]

    def test_the_server_must_answer_201(self) -> None:
        with (
            _make_user(lambda req: httpx.Response(200, json=_sent_body())) as c,
            pytest.raises(MalformedResponse) as exc,
        ):
            _create(c)
        assert exc.value.http_status == 200

    def test_rate_limit_and_busy_carry_retry_after(self) -> None:
        limited = httpx.Response(
            429, json=error_envelope("rate_limited"), headers={"Retry-After": "30"}
        )
        busy = httpx.Response(
            503,
            json=error_envelope("temporarily_unavailable"),
            headers={"Retry-After": "5"},
        )
        with _make_user(lambda req: limited) as c, pytest.raises(RateLimited) as e1:
            _create(c)
        assert e1.value.retry_after == 30
        with (
            _make_user(lambda req: busy) as c,
            pytest.raises(TemporarilyUnavailable) as e2,
        ):
            _create(c)
        assert e2.value.retry_after == 5


class TestUpdateBody:
    @pytest.mark.parametrize(
        ("kwargs", "expected"),
        [
            ({"url": "https://h.example/b"}, {"url": "https://h.example/b"}),
            ({"event_types": ["a", "b"]}, {"event_types": ["a", "b"]}),
            ({"event_types": ("a", "b")}, {"event_types": ["a", "b"]}),
            ({"description": "x"}, {"description": "x"}),
            ({"description": None}, {"description": None}),
            ({"enabled": False}, {"enabled": False}),
            (
                {
                    "url": "https://h.example/b",
                    "event_types": ["a"],
                    "description": "x",
                    "enabled": True,
                },
                {
                    "url": "https://h.example/b",
                    "event_types": ["a"],
                    "description": "x",
                    "enabled": True,
                },
            ),
        ],
    )
    def test_only_the_passed_arguments_are_sent(
        self, kwargs: dict[str, Any], expected: dict[str, Any]
    ) -> None:
        captured: list[httpx.Request] = []

        def handler(req: httpx.Request) -> httpx.Response:
            captured.append(req)
            return httpx.Response(200, json=_sent_body())

        with _make_user(handler) as c:
            _patch(c, **kwargs)
        assert json.loads(captured[0].content) == expected

    def test_event_types_of_any_iterable_are_sent_as_a_json_array(self) -> None:
        captured: list[httpx.Request] = []

        def handler(req: httpx.Request) -> httpx.Response:
            captured.append(req)
            return httpx.Response(200, json=_sent_body())

        with _make_user(handler) as c:
            _patch(c, event_types=deque(["a", "b"]))
        assert json.loads(captured[0].content) == {"event_types": ["a", "b"]}

    @pytest.mark.parametrize("key", ["url", "event_types", "enabled"])
    def test_none_is_sent_as_null_and_refused_by_the_server(self, key: str) -> None:
        captured: list[httpx.Request] = []
        body = error_envelope("validation_422")

        def handler(req: httpx.Request) -> httpx.Response:
            captured.append(req)
            return httpx.Response(422, json=body)

        with _make_user(handler) as c, pytest.raises(InvalidInput):
            _patch(c, **{key: None})
        assert json.loads(captured[0].content) == {key: None}

    def test_passing_nothing_sends_an_empty_object(self) -> None:
        captured: list[httpx.Request] = []
        body = error_envelope("validation_422")

        def handler(req: httpx.Request) -> httpx.Response:
            captured.append(req)
            return httpx.Response(422, json=body)

        with _make_user(handler) as c, pytest.raises(InvalidInput):
            _patch(c)
        assert captured[0].content == b"{}"


class TestVerifyAndResend:
    def test_verify_returns_a_plain_subscription(self) -> None:
        with _make_user(lambda req: httpx.Response(200, json=_hook_body())) as c:
            hook = c.client_applications.webhooks.verify(7, 12, "abc")
        assert type(hook) is ClientApplicationWebhook
        assert hook.enabled is True
        assert hook.verification is None

    def test_resend_verification_returns_a_sent_subscription(self) -> None:
        with _make_user(lambda req: httpx.Response(200, json=_sent_body())) as c:
            hook = c.client_applications.webhooks.resend_verification(7, 12)
        assert type(hook) is ClientApplicationWebhookSent

    def test_a_wrong_challenge_is_invalid_input_not_a_state_conflict(self) -> None:
        body = {
            "error": {
                "code": "invalid_input",
                "message": "The challenge does not match",
            }
        }
        with (
            _make_user(lambda req: httpx.Response(422, json=body)) as c,
            pytest.raises(InvalidInput) as exc,
        ):
            c.client_applications.webhooks.verify(7, 12, "nope")
        assert type(exc.value) is InvalidInput
        assert exc.value.http_status == 422

    @pytest.mark.parametrize(
        ("method", "reason"),
        [
            ("update", "not_verified"),
            ("verify", "no_pending_verification"),
            ("verify", "verification_expired"),
            ("verify", "verification_url_changed"),
            ("resend_verification", "no_pending_verification"),
        ],
    )
    def test_a_state_conflict_carries_its_reason(
        self, method: str, reason: str
    ) -> None:
        body = _conflict_body(reason)
        with (
            _make_user(lambda req: httpx.Response(409, json=body)) as c,
            pytest.raises(WebhookStateConflict) as exc,
        ):
            _CALLS[method](c)
        assert exc.value.reason == reason


class TestSendResult:
    def test_the_fixture(self) -> None:
        with _make_user(lambda req: httpx.Response(201, json=_sent_body())) as c:
            hook = _create(c)
        assert isinstance(hook, ClientApplicationWebhookSent)
        assert isinstance(hook, ClientApplicationWebhook)
        assert hook.send_result == WebhookSendResult(status_code=204, error_code=None)
        assert hook.awaiting_verification is True

    def test_null_means_no_handshake_was_sent(self) -> None:
        body = _sent_body()
        body["send_result"] = None
        with _make_user(lambda req: httpx.Response(200, json=body)) as c:
            assert _patch(c, description="x").send_result is None

    def test_a_failed_send_is_read_as_given(self) -> None:
        body = _sent_body()
        body["send_result"] = {"status_code": None, "error_code": "connect"}
        with _make_user(lambda req: httpx.Response(201, json=body)) as c:
            hook = _create(c)
        assert hook.send_result == WebhookSendResult(None, "connect")

    @pytest.mark.parametrize("method", ["create", "update", "resend_verification"])
    def test_a_body_without_the_send_result_key_is_malformed(self, method: str) -> None:
        body = _sent_body()
        del body["send_result"]
        status = _OK[method][0]
        with (
            _make_user(lambda req: httpx.Response(status, json=body)) as c,
            pytest.raises(MalformedResponse) as exc,
        ):
            _CALLS[method](c)
        assert "send_result" in exc.value.message
        assert "the server accepted the request" in exc.value.message


class TestNonIntegerIds:
    @pytest.mark.parametrize(
        "call",
        [
            lambda w: w.list("7"),
            lambda w: w.create("7", url="https://h.example/a", event_types=["x"]),
            lambda w: w.update(7, "1", enabled=True),
            lambda w: w.verify(7, 1.0, "abc"),
            lambda w: w.resend_verification("7", 1),
            lambda w: w.delete("7", 1),
            lambda w: w.delete(7, "1"),
            lambda w: w.list_deliveries(7, 1.0),
            lambda w: w.retry_delivery(7, 1, "3"),
            lambda w: w.retry_attention("7", 1),
            lambda w: w.list(True),
            lambda w: w.delete(7, True),
            lambda w: w.list_deliveries(7, False),
            lambda w: w.retry_delivery(7, 1, True),
            lambda w: w.retry_attention(7, True),
            lambda w: w.create(True, url="https://h.example/a", event_types=["x"]),
            lambda w: w.update(7, True, enabled=True),
            lambda w: w.verify(7, False, "abc"),
            lambda w: w.resend_verification(7, True),
        ],
    )
    def test_a_non_integer_id_raises_before_any_request(
        self, call: Callable[[Any], object]
    ) -> None:
        calls: list[httpx.Request] = []

        def handler(req: httpx.Request) -> httpx.Response:
            calls.append(req)
            return httpx.Response(200, json=[])

        with _make_user(handler) as c, pytest.raises(TypeError):
            call(c.client_applications.webhooks)
        assert calls == []


class TestFixtureParsing:
    def test_list(self) -> None:
        with _make_user(lambda req: httpx.Response(200, json=_hooks_body())) as c:
            hooks = c.client_applications.webhooks.list(7)
        assert [type(h) for h in hooks] == [ClientApplicationWebhook] * 3
        first, second, third = hooks
        assert [h.id for h in hooks] == [12, 13, 14]
        assert [h.client_application_id for h in hooks] == [7, 7, 7]
        assert [h.url for h in hooks] == [
            "https://hooks.example.com/xagent",
            "https://hooks.example.com/second",
            "https://hooks.example.com/third",
        ]
        assert [h.enabled for h in hooks] == [False, False, True]
        assert [h.awaiting_verification for h in hooks] == [False, True, False]
        assert [h.consecutive_failures for h in hooks] == [12, 0, 0]
        assert [h.disabled_reason for h in hooks] == ["delivery_failures", None, None]
        assert type(first.disabled_reason) is str
        assert first.disabled_reason == WebhookDisabledReason.DELIVERY_FAILURES
        assert [h.description for h in hooks] == ["Help center", None, "Orders"]
        assert [h.created_by_user_id for h in hooks] == [11, 11, None]
        assert [h.verification is None for h in hooks] == [False, False, True]
        assert [h.last_delivery_at is None for h in hooks] == [False, True, False]
        assert [h.last_failure_at is None for h in hooks] == [False, True, True]
        assert first.verification is not None
        assert first.verification.purpose is WebhookVerificationPurpose.URL_CHANGE
        assert first.verification.status is WebhookVerificationStatus.EXPIRED
        assert second.verification is not None
        assert second.verification.purpose is WebhookVerificationPurpose.CREATE
        assert second.verification.status is WebhookVerificationStatus.PENDING
        assert second.verification.last_send_error_code is None
        assert isinstance(first.created_at, datetime)
        assert first.created_at.tzinfo is not None
        assert isinstance(first.verification.expires_at, datetime)
        assert first.event_types == ["response_completed", "response_failed"]
        assert third.event_types == ["response_completed"]

    def test_list_deliveries(self) -> None:
        with _make_user(lambda req: httpx.Response(200, json=_deliveries_body())) as c:
            deliveries = c.client_applications.webhooks.list_deliveries(7, 12)
        assert [type(d) for d in deliveries] == [WebhookDelivery] * 2
        assert [d.state for d in deliveries] == [
            WebhookDeliveryState.NEEDS_ATTENTION,
            WebhookDeliveryState.DELIVERED,
        ]
        assert deliveries[0].delivered_at is None
        assert isinstance(deliveries[0].terminal_at, datetime)
        assert isinstance(deliveries[1].delivered_at, datetime)

    def test_retry_delivery(self) -> None:
        with _make_user(lambda req: httpx.Response(200, json=_delivery_body())) as c:
            delivery = c.client_applications.webhooks.retry_delivery(7, 12, 502)
        assert isinstance(delivery, WebhookDelivery)
        assert delivery.state is WebhookDeliveryState.PENDING

    def test_retry_attention_returns_the_count(self) -> None:
        body = response("client_application_webhook_retry_attention")
        with _make_user(lambda req: httpx.Response(200, json=body)) as c:
            retried = c.client_applications.webhooks.retry_attention(7, 12)
        assert retried == 2
        assert type(retried) is int


class TestStrictParsing:
    @pytest.mark.parametrize("body", [{"id": 1}, None, "text"])
    def test_a_list_body_that_is_not_an_array(self, body: object) -> None:
        for call in (
            lambda w: w.list(7),
            lambda w: w.list_deliveries(7, 12),
        ):
            with (
                _make_user(lambda req: httpx.Response(200, json=body)) as c,
                pytest.raises(MalformedResponse),
            ):
                call(c.client_applications.webhooks)

    @pytest.mark.parametrize(
        ("method", "what"),
        [
            ("list", "webhook subscription list"),
            ("list_deliveries", "webhook delivery list"),
        ],
    )
    @pytest.mark.parametrize(("body", "got"), [({"id": 1}, "dict"), ("text", "str")])
    def test_a_list_body_that_is_not_an_array_names_the_list(
        self, method: str, what: str, body: object, got: str
    ) -> None:
        with (
            _make_user(lambda req: httpx.Response(200, json=body)) as c,
            pytest.raises(MalformedResponse) as exc,
        ):
            _CALLS[method](c)
        assert exc.value.message == f"expected a JSON array for {what}, got {got}"

    def test_a_subscription_missing_a_field_names_the_field(self) -> None:
        body = _hooks_body()
        del body[1]["awaiting_verification"]
        with (
            _make_user(lambda req: httpx.Response(200, json=body)) as c,
            pytest.raises(MalformedResponse) as exc,
        ):
            c.client_applications.webhooks.list(7)
        assert "awaiting_verification" in exc.value.message
        assert "the server accepted the request" not in exc.value.message

    @pytest.mark.parametrize(
        ("path", "value"),
        [
            (("verification", "purpose"), "other"),
            (("verification", "status"), "stale"),
            (("disabled_reason",), 5),
            (("consecutive_failures",), []),
            (("verification",), []),
        ],
    )
    def test_a_subscription_field_that_is_not_allowed(
        self, path: tuple[str, ...], value: object
    ) -> None:
        body = _hooks_body()
        target = body[0]
        for key in path[:-1]:
            target = target[key]
        target[path[-1]] = value
        with (
            _make_user(lambda req: httpx.Response(200, json=body)) as c,
            pytest.raises(MalformedResponse),
        ):
            c.client_applications.webhooks.list(7)

    def test_an_event_type_the_sdk_does_not_know_passes_through(self) -> None:
        body = _hooks_body()
        body[0]["event_types"] = ["response_completed", "future_event"]
        with _make_user(lambda req: httpx.Response(200, json=body)) as c:
            hooks = c.client_applications.webhooks.list(7)
        assert hooks[0].event_types == ["response_completed", "future_event"]

    def test_a_disabled_reason_the_sdk_does_not_know_passes_through(self) -> None:
        body = _hooks_body()
        body[0]["disabled_reason"] = "manual"
        with _make_user(lambda req: httpx.Response(200, json=body)) as c:
            hooks = c.client_applications.webhooks.list(7)
        assert [h.id for h in hooks] == [12, 13, 14]
        assert hooks[0].disabled_reason == "manual"

    def test_a_delivery_state_that_is_not_allowed(self) -> None:
        body = _deliveries_body()
        body[0]["state"] = "failed"
        with (
            _make_user(lambda req: httpx.Response(200, json=body)) as c,
            pytest.raises(MalformedResponse),
        ):
            c.client_applications.webhooks.list_deliveries(7, 12)

    def test_a_delivery_event_type_the_sdk_does_not_know_passes_through(self) -> None:
        body = _deliveries_body()
        body[0]["event_type"] = "future_event"
        with _make_user(lambda req: httpx.Response(200, json=body)) as c:
            deliveries = c.client_applications.webhooks.list_deliveries(7, 12)
        assert deliveries[0].event_type == "future_event"

    def test_a_delivery_missing_a_field_names_the_field(self) -> None:
        body = _deliveries_body()
        del body[0]["attempt_count"]
        with (
            _make_user(lambda req: httpx.Response(200, json=body)) as c,
            pytest.raises(MalformedResponse) as exc,
        ):
            c.client_applications.webhooks.list_deliveries(7, 12)
        assert "attempt_count" in exc.value.message

    def test_retry_delivery_body_missing_a_field(self) -> None:
        body = _delivery_body()
        del body["task_id"]
        with (
            _make_user(lambda req: httpx.Response(200, json=body)) as c,
            pytest.raises(MalformedResponse) as exc,
        ):
            c.client_applications.webhooks.retry_delivery(7, 12, 502)
        assert "the server accepted the request" in exc.value.message

    @pytest.mark.parametrize("body", [{}, {"retried": "x"}])
    def test_retry_attention_body_without_a_count(self, body: object) -> None:
        with (
            _make_user(lambda req: httpx.Response(200, json=body)) as c,
            pytest.raises(MalformedResponse) as exc,
        ):
            c.client_applications.webhooks.retry_attention(7, 12)
        assert "the server accepted the request" in exc.value.message
        assert exc.value.message.startswith("webhook retry-attention response")


# (status, response keyword arguments, expected ``http_status``): a 200
# that is not JSON is a protocol failure without a status; every other
# status is reported with itself.
_UNEXPECTED_SUCCESS: dict[str, tuple[int, dict[str, Any], int | None]] = {
    "html-200": (
        200,
        {"text": "<html>proxy</html>", "headers": {"content-type": "text/html"}},
        None,
    ),
    "redirect-301": (301, {"headers": {"location": "https://elsewhere.example/"}}, 301),
    "accepted-202": (202, {"json": {}}, 202),
}


class TestUnexpectedResponses:
    @pytest.mark.parametrize("method", _JSON_METHODS)
    @pytest.mark.parametrize("kind", list(_UNEXPECTED_SUCCESS))
    def test_json_methods_reject_unexpected_success_responses(
        self, method: str, kind: str
    ) -> None:
        status, kwargs, expected_status = _UNEXPECTED_SUCCESS[kind]
        if expected_status is None:
            # A non-JSON body at the endpoint's own success status.
            status = _OK[method][0]
        with (
            _make_user(lambda req: httpx.Response(status, **kwargs)) as c,
            pytest.raises(MalformedResponse) as exc,
        ):
            _CALLS[method](c)
        assert exc.value.http_status == expected_status

    def test_delete_returns_none_on_204(self) -> None:
        with _make_user(lambda req: httpx.Response(204)) as c:
            assert cast(Any, c.client_applications.webhooks).delete(7, 12) is None

    @pytest.mark.parametrize(
        ("status", "kwargs"),
        [(200, {"json": {}}), (301, {"headers": {"location": "https://e.example/"}})],
    )
    def test_delete_reports_any_other_success_status(
        self, status: int, kwargs: dict[str, Any]
    ) -> None:
        with (
            _make_user(lambda req: httpx.Response(status, **kwargs)) as c,
            pytest.raises(MalformedResponse) as exc,
        ):
            c.client_applications.webhooks.delete(7, 12)
        assert exc.value.http_status == status

    @pytest.mark.parametrize(
        ("method", "label"),
        [
            ("retry_delivery", "webhook delivery retry"),
            ("retry_attention", "webhook retry-attention"),
        ],
    )
    def test_the_retry_methods_name_themselves(self, method: str, label: str) -> None:
        with (
            _make_user(lambda req: httpx.Response(202, json={})) as c,
            pytest.raises(MalformedResponse) as exc,
        ):
            _CALLS[method](c)
        assert exc.value.message == f"expected HTTP 200 for {label}, got 202"


def _conflict_body(reason: str) -> dict[str, Any]:
    body = error_envelope("webhook_state_conflict")
    body["error"]["reason"] = reason
    return body


_ERROR_CASES: list[Any] = [
    ("list", 404, "client_application_not_found", ClientApplicationNotFound),
    ("delete", 404, "client_application_not_found", ClientApplicationNotFound),
    (
        "list_deliveries",
        404,
        "client_application_not_found",
        ClientApplicationNotFound,
    ),
    (
        "retry_delivery",
        404,
        "client_application_not_found",
        ClientApplicationNotFound,
    ),
    (
        "retry_attention",
        404,
        "client_application_not_found",
        ClientApplicationNotFound,
    ),
    ("list", 403, "team_admin_required", TeamAdminRequired),
    ("delete", 403, "team_admin_required", TeamAdminRequired),
    ("list_deliveries", 403, "team_admin_required", TeamAdminRequired),
    ("retry_delivery", 403, "team_admin_required", TeamAdminRequired),
    ("retry_attention", 403, "team_admin_required", TeamAdminRequired),
    ("delete", 404, "webhook_not_found", WebhookNotFound),
    ("list_deliveries", 404, "webhook_not_found", WebhookNotFound),
    ("retry_delivery", 404, "webhook_not_found", WebhookNotFound),
    (
        "retry_delivery",
        404,
        "webhook_delivery_not_found",
        WebhookDeliveryNotFound,
    ),
    ("retry_attention", 404, "webhook_not_found", WebhookNotFound),
]


class TestErrors:
    @pytest.mark.parametrize(
        ("method", "status", "name", "cls"),
        _ERROR_CASES,
        ids=[f"{c[0]}-{c[2]}" for c in _ERROR_CASES],
    )
    def test_error_maps_to_its_class_and_keeps_status(
        self, method: str, status: int, name: str, cls: type[XAgentError]
    ) -> None:
        body = error_envelope(name)
        with (
            _make_user(lambda req: httpx.Response(status, json=body)) as c,
            pytest.raises(cls) as exc,
        ):
            _CALLS[method](c)
        assert type(exc.value) is cls
        assert exc.value.code == name
        assert exc.value.http_status == status

    @pytest.mark.parametrize(
        ("method", "reason"),
        [
            ("retry_attention", "subscription_disabled"),
            ("retry_delivery", "subscription_disabled"),
            ("retry_delivery", "delivery_not_retryable"),
        ],
    )
    def test_a_state_conflict_carries_its_reason(
        self, method: str, reason: str
    ) -> None:
        body = _conflict_body(reason)
        with (
            _make_user(lambda req: httpx.Response(409, json=body)) as c,
            pytest.raises(WebhookStateConflict) as exc,
        ):
            _CALLS[method](c)
        assert exc.value.reason == reason
        assert exc.value.details is None
        assert exc.value.http_status == 409

    def test_an_invalid_state_filter_is_refused_by_the_server(self) -> None:
        body = error_envelope("validation_422")
        with (
            _make_user(lambda req: httpx.Response(422, json=body)) as c,
            pytest.raises(InvalidInput) as exc,
        ):
            c.client_applications.webhooks.list_deliveries(7, 12, state="failed")
        assert exc.value.http_status == 422

    @pytest.mark.parametrize("method", list(_ROUTES))
    @pytest.mark.parametrize(
        ("status", "detail"), [(404, "Not Found"), (405, "Method Not Allowed")]
    )
    def test_a_server_without_the_route_is_not_a_not_found_error(
        self, method: str, status: int, detail: str
    ) -> None:
        # The framework's own 404 and 405 carry no V1 envelope: a
        # self-hosted server has no such route, which must stay
        # distinguishable from a missing application or subscription.
        with (
            _make_user(
                lambda req: httpx.Response(status, json={"detail": detail})
            ) as c,
            pytest.raises(InternalError) as exc,
        ):
            _CALLS[method](c)
        assert type(exc.value) is InternalError
        assert exc.value.http_status == status


class TestEventTypesThatAreNotAList:
    @pytest.mark.parametrize(
        "value",
        ["message_sent", b"message_sent", bytearray(b"message_sent"), {"a": 1}],
        ids=["str", "bytes", "bytearray", "mapping"],
    )
    @pytest.mark.parametrize("method", ["create", "update"])
    def test_raises_before_any_request(self, method: str, value: object) -> None:
        calls: list[httpx.Request] = []

        def handler(req: httpx.Request) -> httpx.Response:
            calls.append(req)
            return httpx.Response(200, json={})

        with _make_user(handler) as c:
            w = c.client_applications.webhooks
            call: Callable[[], object] = (
                (lambda: w.create(7, url="https://h.example/a", event_types=value))  # type: ignore[arg-type]
                if method == "create"
                else (lambda: w.update(7, 1, event_types=value))  # type: ignore[arg-type]
            )
            with pytest.raises(TypeError, match="event_types"):
                call()
        assert calls == []
