"""Tests for ``UserClient.client_applications`` (``/v1/client-applications``).

Wire bodies come from ``shared/fixtures/v1/`` so the tests consume the
same canonical JSON a real server sends.
"""

import copy
import inspect
import json
from collections.abc import Callable
from datetime import datetime
from types import MappingProxyType
from typing import Any, cast

import httpx
import pytest

from xagent_sdk import (
    AgentClient,
    AgentNotFound,
    AgentNotPublished,
    ClientApplication,
    ClientApplicationDetail,
    ClientApplicationGrant,
    ClientApplicationGrantExists,
    ClientApplicationGrantNotFound,
    ClientApplicationGrantOwnerMismatch,
    ClientApplicationNotFound,
    ClientApplicationStatus,
    InternalError,
    InvalidAPIKey,
    InvalidInput,
    MalformedResponse,
    SessionProcessView,
    TeamAdminRequired,
    UserClient,
    XAgentError,
)
from xagent_sdk._client_applications import ClientApplicationsAPI
from xagent_sdk.cloud import WorkspaceClient

from ._fixtures import error_envelope, response

_Handler = Callable[[httpx.Request], httpx.Response]
_Call = Callable[[UserClient], object]


def _make_user(handler: _Handler) -> UserClient:
    return UserClient(
        personal_key="xag_personal_p_s",
        base_url="https://test.example",
        transport=httpx.MockTransport(handler),
    )


def _list_body() -> list[dict[str, Any]]:
    return cast(
        list[dict[str, Any]], copy.deepcopy(response("client_applications_list"))
    )


def _detail_body() -> dict[str, Any]:
    return copy.deepcopy(response("client_application_detail"))


def _grant_body() -> dict[str, Any]:
    return copy.deepcopy(response("client_application_grant"))


# One canonical call per method, the request it must send, and the fixture
# a real server answers it with. Shared by the route, parsing and
# unexpected-response tests below.
_CALLS: dict[str, _Call] = {
    "list": lambda u: u.client_applications.list(),
    "get": lambda u: u.client_applications.get(7),
    "update": lambda u: u.client_applications.update(7, name="Support portal"),
    "grant": lambda u: u.client_applications.grant(7, 42),
    "revoke_grant": lambda u: u.client_applications.revoke_grant(7, 31),
    "update_grant": lambda u: u.client_applications.update_grant(
        7, 31, session_voice_enabled=True
    ),
}
_ROUTES: dict[str, tuple[str, bytes]] = {
    "list": ("GET", b"/v1/client-applications"),
    "get": ("GET", b"/v1/client-applications/7"),
    "update": ("PATCH", b"/v1/client-applications/7"),
    "grant": ("POST", b"/v1/client-applications/7/grants"),
    "revoke_grant": ("DELETE", b"/v1/client-applications/7/grants/31"),
    "update_grant": ("PATCH", b"/v1/client-applications/7/grants/31"),
}
_EXPECTED_BODIES: dict[str, object] = {
    "list": None,
    "get": None,
    "update": {"name": "Support portal"},
    "grant": {"target_id": 42},
    "revoke_grant": None,
    "update_grant": {"session_voice_enabled": True},
}
# (success status, fixture); a method that answers without a body has no
# fixture.
_OK: dict[str, tuple[int, str | None]] = {
    "list": (200, "client_applications_list"),
    "get": (200, "client_application_detail"),
    "update": (200, "client_application_detail"),
    "grant": (200, "client_application_grant"),
    "revoke_grant": (204, None),
    "update_grant": (200, "client_application_grant"),
}
# Methods whose success carries no body and so is not decoded as JSON.
_NO_CONTENT_METHODS = frozenset({"revoke_grant"})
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
        public = {n for n in vars(ClientApplicationsAPI) if not n.startswith("_")}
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

    def test_grant_sends_only_the_target_id(self) -> None:
        captured: list[httpx.Request] = []

        def handler(req: httpx.Request) -> httpx.Response:
            captured.append(req)
            return httpx.Response(200, json=_grant_body())

        with _make_user(handler) as c:
            c.client_applications.grant(7, 42)
        assert "target_type" not in json.loads(captured[0].content)

    def test_only_the_user_client_has_the_namespace(self) -> None:
        user = UserClient(personal_key="k", base_url="https://t")
        assert isinstance(user.client_applications, ClientApplicationsAPI)
        assert user.client_applications._client is user
        assert not hasattr(
            AgentClient(api_key="k", base_url="https://t"), "client_applications"
        )
        ws = WorkspaceClient(workspace_key="k", base_url="https://t")
        assert not hasattr(ws, "client_applications")


class TestListStatus:
    @pytest.mark.parametrize(
        ("status", "raw_path"),
        [
            (None, b"/v1/client-applications"),
            ("revoked", b"/v1/client-applications?status=revoked"),
            (
                ClientApplicationStatus.REVOKED,
                b"/v1/client-applications?status=revoked",
            ),
            (ClientApplicationStatus.ACTIVE, b"/v1/client-applications?status=active"),
            # Not checked locally: the server decides. The value is encoded
            # whole, so it cannot add a second query parameter.
            (
                "active&team_id=9",
                b"/v1/client-applications?status=active%26team_id%3D9",
            ),
        ],
    )
    def test_status_is_sent_as_given(
        self, status: ClientApplicationStatus | str | None, raw_path: bytes
    ) -> None:
        captured: list[httpx.Request] = []

        def handler(req: httpx.Request) -> httpx.Response:
            captured.append(req)
            return httpx.Response(200, json=_list_body())

        with _make_user(handler) as c:
            c.client_applications.list(status=status)
        assert captured[0].url.raw_path == raw_path


class TestNonIntegerIds:
    @pytest.mark.parametrize(
        "call",
        [
            lambda c: c.get("7"),
            lambda c: c.grant("7", 1),
            lambda c: c.grant(7, "1"),
            lambda c: c.revoke_grant(7, "1"),
            lambda c: c.update_grant("7", 1, session_voice_enabled=True),
            lambda c: c.update_grant(7, 1.0, session_voice_enabled=True),
            lambda c: c.get(True),
            lambda c: c.grant(7, True),
            lambda c: c.revoke_grant(7, False),
            lambda c: c.update_grant(7, True, session_voice_enabled=True),
            lambda c: c.update("7", name="x"),
            lambda c: c.update(True, name="x"),
        ],
    )
    def test_a_non_integer_id_raises_before_any_request(
        self, call: Callable[[Any], object]
    ) -> None:
        calls: list[httpx.Request] = []

        def handler(req: httpx.Request) -> httpx.Response:
            calls.append(req)
            return httpx.Response(200, json=_grant_body())

        with _make_user(handler) as c, pytest.raises(TypeError):
            call(c.client_applications)
        assert calls == []


def _update(user: UserClient, **kwargs: Any) -> ClientApplicationGrant:
    return user.client_applications.update_grant(7, 31, **kwargs)


class TestUpdateGrantBody:
    @pytest.mark.parametrize(
        ("kwargs", "expected"),
        [
            (
                {"session_file_uploads_enabled": True},
                {"session_file_uploads_enabled": True},
            ),
            (
                {"session_conversation_history_enabled": False},
                {"session_conversation_history_enabled": False},
            ),
            ({"session_voice_enabled": True}, {"session_voice_enabled": True}),
            ({"session_process_view": "hidden"}, {"session_process_view": "hidden"}),
            (
                {"session_process_view": SessionProcessView.HIDDEN},
                {"session_process_view": "hidden"},
            ),
            (
                {
                    "session_file_uploads_enabled": True,
                    "session_conversation_history_enabled": True,
                    "session_voice_enabled": False,
                    "session_process_view": SessionProcessView.COLLAPSED,
                },
                {
                    "session_file_uploads_enabled": True,
                    "session_conversation_history_enabled": True,
                    "session_voice_enabled": False,
                    "session_process_view": "collapsed",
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
            return httpx.Response(200, json=_grant_body())

        with _make_user(handler) as c:
            _update(c, **kwargs)
        assert json.loads(captured[0].content) == expected

    def test_enum_member_and_string_send_the_same_bytes(self) -> None:
        bodies: list[bytes] = []

        def handler(req: httpx.Request) -> httpx.Response:
            bodies.append(req.content)
            return httpx.Response(200, json=_grant_body())

        with _make_user(handler) as c:
            _update(c, session_process_view=SessionProcessView.HIDDEN)
            _update(c, session_process_view="hidden")
        assert bodies[0] == bodies[1]

    @pytest.mark.parametrize(
        "key",
        [
            "session_file_uploads_enabled",
            "session_conversation_history_enabled",
            "session_voice_enabled",
            "session_process_view",
        ],
    )
    def test_none_is_sent_as_null_and_refused_by_the_server(self, key: str) -> None:
        # ``None`` is a value, not "leave it": the type hints exclude it and
        # the server answers 422.
        captured: list[httpx.Request] = []
        body = error_envelope("validation_422")

        def handler(req: httpx.Request) -> httpx.Response:
            captured.append(req)
            return httpx.Response(422, json=body)

        with _make_user(handler) as c, pytest.raises(InvalidInput) as exc:
            _update(c, **{key: None})
        assert json.loads(captured[0].content) == {key: None}
        assert exc.value.http_status == 422

    def test_passing_nothing_sends_an_empty_object(self) -> None:
        captured: list[httpx.Request] = []
        body = error_envelope("validation_422")

        def handler(req: httpx.Request) -> httpx.Response:
            captured.append(req)
            return httpx.Response(422, json=body)

        with _make_user(handler) as c, pytest.raises(InvalidInput):
            _update(c)
        assert captured[0].content == b"{}"


def _patch(user: UserClient, **kwargs: Any) -> ClientApplicationDetail:
    return user.client_applications.update(7, **kwargs)


class TestUpdateBody:
    @pytest.mark.parametrize(
        ("kwargs", "expected"),
        [
            ({"name": "Portal"}, {"name": "Portal"}),
            ({"description": "Help"}, {"description": "Help"}),
            ({"quota_config": {"a": 1}}, {"quota_config": {"a": 1}}),
            (
                {"name": "Portal", "description": "Help", "quota_config": {"a": 1}},
                {"name": "Portal", "description": "Help", "quota_config": {"a": 1}},
            ),
        ],
    )
    def test_only_the_passed_arguments_are_sent(
        self, kwargs: dict[str, Any], expected: dict[str, Any]
    ) -> None:
        captured: list[httpx.Request] = []

        def handler(req: httpx.Request) -> httpx.Response:
            captured.append(req)
            return httpx.Response(200, json=_detail_body())

        with _make_user(handler) as c:
            _patch(c, **kwargs)
        assert json.loads(captured[0].content) == expected

    def test_a_read_only_mapping_is_accepted_as_quota_config(self) -> None:
        # Any Mapping is accepted; it is copied into a plain dict, which is
        # what the JSON encoder can write.
        captured: list[httpx.Request] = []

        def handler(req: httpx.Request) -> httpx.Response:
            captured.append(req)
            return httpx.Response(200, json=_detail_body())

        with _make_user(handler) as c:
            _patch(c, quota_config=MappingProxyType({"agent_executions_per_month": 3}))
        assert json.loads(captured[0].content) == {
            "quota_config": {"agent_executions_per_month": 3}
        }

    def test_description_none_is_sent_and_no_argument_sends_an_empty_object(
        self,
    ) -> None:
        captured: list[httpx.Request] = []

        def handler(req: httpx.Request) -> httpx.Response:
            captured.append(req)
            return httpx.Response(200, json=_detail_body())

        with _make_user(handler) as c:
            _patch(c, description=None)
            result = _patch(c)
        assert json.loads(captured[0].content) == {"description": None}
        assert captured[1].content == b"{}"
        assert isinstance(result, ClientApplicationDetail)

    @pytest.mark.parametrize("key", ["name", "quota_config"])
    def test_none_is_sent_as_null_and_refused_by_the_server(self, key: str) -> None:
        captured: list[httpx.Request] = []
        body = error_envelope("validation_422")

        def handler(req: httpx.Request) -> httpx.Response:
            captured.append(req)
            return httpx.Response(422, json=body)

        with _make_user(handler) as c, pytest.raises(InvalidInput) as exc:
            _patch(c, **{key: None})
        assert json.loads(captured[0].content) == {key: None}
        assert exc.value.http_status == 422

    def test_an_empty_quota_config_is_sent(self) -> None:
        captured: list[httpx.Request] = []

        def handler(req: httpx.Request) -> httpx.Response:
            captured.append(req)
            return httpx.Response(200, json=_detail_body())

        with _make_user(handler) as c:
            _patch(c, quota_config={})
        assert json.loads(captured[0].content) == {"quota_config": {}}

    def test_the_web_only_fields_have_no_argument(self) -> None:
        params = inspect.signature(ClientApplicationsAPI.update).parameters
        assert set(params) == {
            "self",
            "client_application_id",
            "name",
            "description",
            "quota_config",
        }


class TestQuotaConfigThatIsNotAMapping:
    @pytest.mark.parametrize(
        "value",
        [[], "", [("k", 1)], "ab", 5],
        ids=["empty-list", "empty-str", "list-of-pairs", "str", "int"],
    )
    def test_raises_before_any_request(self, value: object) -> None:
        calls: list[httpx.Request] = []

        def handler(req: httpx.Request) -> httpx.Response:
            calls.append(req)
            return httpx.Response(200, json=_detail_body())

        with (
            _make_user(handler) as c,
            pytest.raises(TypeError, match="^quota_config must be a mapping"),
        ):
            _patch(c, quota_config=value)
        assert calls == []


class TestFixtureParsing:
    def test_list(self) -> None:
        with _make_user(lambda req: httpx.Response(200, json=_list_body())) as c:
            apps = c.client_applications.list()
        assert [type(a) for a in apps] == [ClientApplication, ClientApplication]
        assert [a.status for a in apps] == [
            ClientApplicationStatus.ACTIVE,
            ClientApplicationStatus.REVOKED,
        ]
        assert isinstance(apps[0].created_at, datetime)
        assert apps[0].created_at.tzinfo is not None
        assert apps[0].revoked_at is None
        assert isinstance(apps[1].revoked_at, datetime)
        assert not hasattr(apps[0], "grants")

    def test_get(self) -> None:
        with _make_user(lambda req: httpx.Response(200, json=_detail_body())) as c:
            app = c.client_applications.get(7)
        assert isinstance(app, ClientApplicationDetail)
        assert isinstance(app, ClientApplication)
        assert len(app.grants) == 1
        assert app.grants[0].session_process_view is SessionProcessView.COLLAPSED
        assert app.grants[0].target_id == 42

    @pytest.mark.parametrize("method", ["grant", "update_grant"])
    def test_grant_writes(self, method: str) -> None:
        with _make_user(lambda req: httpx.Response(200, json=_grant_body())) as c:
            grant = cast(ClientApplicationGrant, _CALLS[method](c))
        assert isinstance(grant, ClientApplicationGrant)
        assert grant.session_process_view is SessionProcessView.SHOW
        assert grant.session_voice_enabled is False


class TestStrictParsing:
    @pytest.mark.parametrize("body", [{"id": 1}, None, "text"])
    def test_list_body_that_is_not_an_array(self, body: object) -> None:
        with (
            _make_user(lambda req: httpx.Response(200, json=body)) as c,
            pytest.raises(MalformedResponse),
        ):
            c.client_applications.list()

    @pytest.mark.parametrize(("body", "got"), [({"id": 1}, "dict"), ("text", "str")])
    def test_list_body_that_is_not_an_array_names_the_list(
        self, body: object, got: str
    ) -> None:
        with (
            _make_user(lambda req: httpx.Response(200, json=body)) as c,
            pytest.raises(MalformedResponse) as exc,
        ):
            c.client_applications.list()
        assert exc.value.message == (
            f"expected a JSON array for client application list, got {got}"
        )

    def test_list_entry_missing_a_field_names_the_field(self) -> None:
        body = _list_body()
        del body[1]["client_id"]
        with (
            _make_user(lambda req: httpx.Response(200, json=body)) as c,
            pytest.raises(MalformedResponse) as exc,
        ):
            c.client_applications.list()
        assert "client_id" in exc.value.message

    def test_list_entry_with_an_unknown_status(self) -> None:
        body = _list_body()
        body[0]["status"] = "suspended"
        with (
            _make_user(lambda req: httpx.Response(200, json=body)) as c,
            pytest.raises(MalformedResponse) as exc,
        ):
            c.client_applications.list()
        assert "status" in exc.value.message

    def test_detail_without_grants(self) -> None:
        body = _detail_body()
        del body["grants"]
        with (
            _make_user(lambda req: httpx.Response(200, json=body)) as c,
            pytest.raises(MalformedResponse) as exc,
        ):
            c.client_applications.get(7)
        assert "grants" in exc.value.message

    def test_detail_with_an_unknown_process_view(self) -> None:
        body = _detail_body()
        body["grants"][0]["session_process_view"] = "verbose"
        with (
            _make_user(lambda req: httpx.Response(200, json=body)) as c,
            pytest.raises(MalformedResponse),
        ):
            c.client_applications.get(7)

    @pytest.mark.parametrize(
        ("field", "value"), [("policy", []), ("grants", {}), ("id", "seven")]
    )
    def test_detail_field_of_the_wrong_type(self, field: str, value: object) -> None:
        body = _detail_body()
        body[field] = value
        with (
            _make_user(lambda req: httpx.Response(200, json=body)) as c,
            pytest.raises(MalformedResponse),
        ):
            c.client_applications.get(7)

    def test_update_body_missing_grants(self) -> None:
        body = _detail_body()
        del body["grants"]
        with (
            _make_user(lambda req: httpx.Response(200, json=body)) as c,
            pytest.raises(MalformedResponse) as exc,
        ):
            _patch(c, name="x")
        assert "the server accepted the request" in exc.value.message

    def test_detail_body_that_is_not_an_object(self) -> None:
        with (
            _make_user(lambda req: httpx.Response(200, json=[])) as c,
            pytest.raises(MalformedResponse),
        ):
            c.client_applications.get(7)

    @pytest.mark.parametrize("method", ["grant", "update_grant"])
    def test_write_body_missing_a_field(self, method: str) -> None:
        body = _grant_body()
        del body["target_id"]
        with (
            _make_user(lambda req: httpx.Response(200, json=body)) as c,
            pytest.raises(MalformedResponse) as exc,
        ):
            _CALLS[method](c)
        assert "the server accepted the request" in exc.value.message

    @pytest.mark.parametrize("method", ["grant", "update_grant"])
    def test_write_with_an_unknown_process_view(self, method: str) -> None:
        body = _grant_body()
        body["session_process_view"] = "verbose"
        with (
            _make_user(lambda req: httpx.Response(200, json=body)) as c,
            pytest.raises(MalformedResponse) as exc,
        ):
            _CALLS[method](c)
        assert "session_process_view" in exc.value.message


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
        with (
            _make_user(lambda req: httpx.Response(status, **kwargs)) as c,
            pytest.raises(MalformedResponse) as exc,
        ):
            _CALLS[method](c)
        assert exc.value.http_status == expected_status

    def test_revoke_grant_returns_none_on_204(self) -> None:
        with _make_user(lambda req: httpx.Response(204)) as c:
            assert cast(Any, c.client_applications).revoke_grant(7, 31) is None

    @pytest.mark.parametrize(
        ("status", "kwargs"),
        [(200, {"json": {}}), (301, {"headers": {"location": "https://e.example/"}})],
    )
    def test_revoke_grant_reports_any_other_success_status(
        self, status: int, kwargs: dict[str, Any]
    ) -> None:
        with (
            _make_user(lambda req: httpx.Response(status, **kwargs)) as c,
            pytest.raises(MalformedResponse) as exc,
        ):
            c.client_applications.revoke_grant(7, 31)
        assert exc.value.http_status == status


_ERROR_CASES: list[Any] = [
    ("get", 404, "client_application_not_found", ClientApplicationNotFound),
    ("grant", 404, "client_application_not_found", ClientApplicationNotFound),
    (
        "revoke_grant",
        404,
        "client_application_not_found",
        ClientApplicationNotFound,
    ),
    (
        "update_grant",
        404,
        "client_application_not_found",
        ClientApplicationNotFound,
    ),
    ("update", 404, "client_application_not_found", ClientApplicationNotFound),
    (
        "update_grant",
        404,
        "client_application_grant_not_found",
        ClientApplicationGrantNotFound,
    ),
    (
        "revoke_grant",
        404,
        "client_application_grant_not_found",
        ClientApplicationGrantNotFound,
    ),
    ("grant", 409, "client_application_grant_exists", ClientApplicationGrantExists),
    (
        "grant",
        409,
        "client_application_grant_owner_mismatch",
        ClientApplicationGrantOwnerMismatch,
    ),
    ("grant", 409, "agent_not_published", AgentNotPublished),
    ("list", 403, "team_admin_required", TeamAdminRequired),
    ("grant", 404, "agent_not_found", AgentNotFound),
    ("list", 401, "invalid_api_key", InvalidAPIKey),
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

    @pytest.mark.parametrize("method", list(_ROUTES))
    def test_a_server_without_the_route_is_not_client_application_not_found(
        self, method: str
    ) -> None:
        # The framework's own 404 carries no V1 envelope: a self-hosted
        # server has no such route, which must stay distinguishable from a
        # missing client application.
        with (
            _make_user(
                lambda req: httpx.Response(404, json={"detail": "Not Found"})
            ) as c,
            pytest.raises(InternalError) as exc,
        ):
            _CALLS[method](c)
        assert type(exc.value) is InternalError
        assert exc.value.http_status == 404
