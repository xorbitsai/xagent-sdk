"""Tests for UserClient.agents (AgentsAPI)."""

import json
import traceback
from typing import Any

import httpx
import pytest

from xagent_sdk import (
    AddedKeyResult,
    AgentCreateResult,
    AgentNotFound,
    AgentSkillsUpdate,
    AgentSummary,
    APIKeyNotFound,
    InternalError,
    InvalidAPIKey,
    InvalidInput,
    MalformedResponse,
    RevokeKeyResult,
    RotateKeyResult,
    RuntimeKeyInfo,
    TemplateNotFound,
    UserClient,
    XAgentTransportError,
)

from ._fixtures import error_envelope, response


def _make_user(handler: object) -> UserClient:
    return UserClient(
        personal_key="xag_personal_p_s",
        base_url="https://test.example",
        transport=httpx.MockTransport(handler),  # type: ignore[arg-type]
    )


class TestList:
    def test_url_and_parse(self) -> None:
        captured: list[httpx.Request] = []

        def handler(req: httpx.Request) -> httpx.Response:
            captured.append(req)
            return httpx.Response(200, json=response("agents_list"))

        with _make_user(handler) as c:
            agents = c.agents.list()

        assert captured[0].method == "GET"
        assert captured[0].url.path == "/v1/agents"
        assert len(agents) == 3
        assert all(isinstance(a, AgentSummary) for a in agents)
        # Covers the status values backend exposes.
        statuses = {a.status for a in agents}
        assert {"active", "draft", "paused"} <= statuses

    def test_empty_list(self) -> None:
        # Canonical empty: backend returns a bare empty array.
        def h(req: httpx.Request) -> httpx.Response:
            return httpx.Response(200, json=[])

        with _make_user(h) as c:
            assert c.agents.list() == []

    def test_non_list_body_defensive(self) -> None:
        # Malformed body (dict instead of list) returns [] rather than
        # raising. Mirrors _parse_steps' defense-in-depth pattern.
        def h(req: httpx.Request) -> httpx.Response:
            return httpx.Response(200, json={"agents": []})

        with _make_user(h) as c:
            assert c.agents.list() == []


class TestCreate:
    def test_body_shape_default_generate_key(self) -> None:
        captured: list[httpx.Request] = []

        def handler(req: httpx.Request) -> httpx.Response:
            captured.append(req)
            return httpx.Response(200, json=response("agents_create"))

        with _make_user(handler) as c:
            result = c.agents.create(
                name="HR Leave Assistant",
                instructions="You are an HR assistant. ...",
            )

        assert captured[0].method == "POST"
        assert captured[0].url.path == "/v1/agents"
        body = json.loads(captured[0].content)
        # generate_runtime_key default is True; must appear in body.
        assert body == {
            "name": "HR Leave Assistant",
            "instructions": "You are an HR assistant. ...",
            "generate_runtime_key": True,
        }
        assert isinstance(result, AgentCreateResult)
        assert result.agent_id == 42
        # one-time runtime key carried back
        assert result.runtime_full_key is not None
        assert result.runtime_full_key.startswith("xag_")
        assert result.runtime_key_prefix == "abc123"

    def test_generate_runtime_key_false_passes_through(self) -> None:
        captured: list[httpx.Request] = []

        def handler(req: httpx.Request) -> httpx.Response:
            captured.append(req)
            # When generate_runtime_key=False the backend omits the
            # api_key block; only the agent block is present.
            return httpx.Response(
                200,
                json={
                    "agent": {
                        "id": 42,
                        "name": "HR Leave Assistant",
                    },
                },
            )

        with _make_user(handler) as c:
            result = c.agents.create(
                name="HR Leave Assistant",
                instructions="...",
                generate_runtime_key=False,
            )

        body = json.loads(captured[0].content)
        assert body["generate_runtime_key"] is False
        assert result.runtime_full_key is None
        assert result.runtime_key_prefix is None

    def test_generate_runtime_key_true_but_no_key_fails_closed(self) -> None:
        # Backend violated the contract: generate_runtime_key=True was
        # requested but the response carried no api_key block. The SDK
        # must refuse rather than return runtime_full_key=None, which
        # would let AgentClient(api_key=None) silently fall back to
        # XAGENT_API_KEY.
        def handler(req: httpx.Request) -> httpx.Response:
            return httpx.Response(
                200, json={"agent": {"id": 42, "name": "HR Leave Assistant"}}
            )

        with _make_user(handler) as c, pytest.raises(MalformedResponse) as excinfo:
            c.agents.create(name="HR Leave Assistant", instructions="...")
        assert excinfo.value.code == "malformed_response"
        assert "carried no runtime key" in excinfo.value.message
        assert excinfo.value.http_status is None

    def test_generate_runtime_key_true_but_empty_key_fails_closed(self) -> None:
        # Empty string is also not a usable runtime credential; create()
        # should surface the malformed backend response immediately.
        def handler(req: httpx.Request) -> httpx.Response:
            return httpx.Response(
                200,
                json={
                    "agent": {"id": 42, "name": "HR Leave Assistant"},
                    "api_key": {"full_key": "", "key_prefix": "abc123"},
                },
            )

        with _make_user(handler) as c, pytest.raises(MalformedResponse) as excinfo:
            c.agents.create(name="HR Leave Assistant", instructions="...")
        assert excinfo.value.code == "malformed_response"
        assert "carried no runtime key" in excinfo.value.message
        assert excinfo.value.http_status is None

    def test_metadata_included_when_given(self) -> None:
        captured: list[httpx.Request] = []

        def handler(req: httpx.Request) -> httpx.Response:
            captured.append(req)
            return httpx.Response(200, json=response("agents_create"))

        with _make_user(handler) as c:
            c.agents.create(
                name="X",
                instructions="...",
                metadata={"trace_id": "abc"},
            )

        body = json.loads(captured[0].content)
        assert body["metadata"] == {"trace_id": "abc"}

    def test_no_metadata_field_when_none(self) -> None:
        captured: list[httpx.Request] = []

        def handler(req: httpx.Request) -> httpx.Response:
            captured.append(req)
            return httpx.Response(200, json=response("agents_create"))

        with _make_user(handler) as c:
            c.agents.create(name="X", instructions="...")

        body = json.loads(captured[0].content)
        assert "metadata" not in body

    def test_422_invalid_input(self) -> None:
        def h(req: httpx.Request) -> httpx.Response:
            return httpx.Response(422, json=error_envelope("validation_422"))

        with _make_user(h) as c, pytest.raises(InvalidInput):
            c.agents.create(name="", instructions="")


class TestCreateFromTemplate:
    def test_body_shape(self) -> None:
        captured: list[httpx.Request] = []

        def handler(req: httpx.Request) -> httpx.Response:
            captured.append(req)
            return httpx.Response(200, json=response("agents_create"))

        with _make_user(handler) as c:
            c.agents.create_from_template(
                "q_and_a",
                overrides={"name": "HR Bot"},
            )

        assert captured[0].method == "POST"
        assert captured[0].url.path == "/v1/agents/from-template"
        body = json.loads(captured[0].content)
        # Overrides spread flat alongside template_id (matches backend
        # V1AgentTemplateCreateRequest schema).
        assert body == {
            "template_id": "q_and_a",
            "generate_runtime_key": True,
            "name": "HR Bot",
        }

    def test_no_override_fields_when_none(self) -> None:
        captured: list[httpx.Request] = []

        def handler(req: httpx.Request) -> httpx.Response:
            captured.append(req)
            return httpx.Response(200, json=response("agents_create"))

        with _make_user(handler) as c:
            c.agents.create_from_template("q_and_a")

        body = json.loads(captured[0].content)
        assert body == {
            "template_id": "q_and_a",
            "generate_runtime_key": True,
        }

    def test_template_id_wins_over_collision_in_overrides(self) -> None:
        # Defensive: a caller who passes template_id inside overrides
        # should not be able to override the explicit positional arg.
        captured: list[httpx.Request] = []

        def handler(req: httpx.Request) -> httpx.Response:
            captured.append(req)
            return httpx.Response(200, json=response("agents_create"))

        with _make_user(handler) as c:
            c.agents.create_from_template(
                "real_template",
                overrides={"template_id": "hijacked", "name": "X"},
            )

        body = json.loads(captured[0].content)
        assert body["template_id"] == "real_template"
        assert body["name"] == "X"

    def test_template_not_found(self) -> None:
        def h(req: httpx.Request) -> httpx.Response:
            return httpx.Response(404, json=error_envelope("template_not_found"))

        with _make_user(h) as c, pytest.raises(TemplateNotFound):
            c.agents.create_from_template("nope")

    def test_generate_runtime_key_true_but_no_key_fails_closed(self) -> None:
        # Same fail-closed contract as create(): default
        # generate_runtime_key=True with a keyless response must raise.
        def h(req: httpx.Request) -> httpx.Response:
            return httpx.Response(200, json={"agent": {"id": 42, "name": "X"}})

        with _make_user(h) as c, pytest.raises(MalformedResponse) as excinfo:
            c.agents.create_from_template("q_and_a")
        assert excinfo.value.code == "malformed_response"
        assert "carried no runtime key" in excinfo.value.message
        assert excinfo.value.http_status is None

    def test_generate_runtime_key_true_but_empty_key_fails_closed(self) -> None:
        # Same fail-closed contract as create(): empty full_key is not a
        # usable one-time runtime key.
        def h(req: httpx.Request) -> httpx.Response:
            return httpx.Response(
                200,
                json={
                    "agent": {"id": 42, "name": "X"},
                    "api_key": {"full_key": "", "key_prefix": "abc123"},
                },
            )

        with _make_user(h) as c, pytest.raises(MalformedResponse) as excinfo:
            c.agents.create_from_template("q_and_a")
        assert excinfo.value.code == "malformed_response"
        assert "carried no runtime key" in excinfo.value.message
        assert excinfo.value.http_status is None


class TestRotateKey:
    def test_url_and_parse(self) -> None:
        captured: list[httpx.Request] = []

        def handler(req: httpx.Request) -> httpx.Response:
            captured.append(req)
            return httpx.Response(200, json=response("rotate_key"))

        with _make_user(handler) as c:
            result = c.agents.rotate_key(42)

        assert captured[0].method == "POST"
        assert captured[0].url.path == "/v1/agents/42/api-key"
        assert isinstance(result, RotateKeyResult)
        assert result.full_key.startswith("xag_")
        assert result.key_prefix == "newabc"
        assert result.created_at.year == 2026

    def test_404_agent_not_found(self) -> None:
        def h(req: httpx.Request) -> httpx.Response:
            return httpx.Response(404, json=error_envelope("agent_not_found"))

        with _make_user(h) as c, pytest.raises(AgentNotFound):
            c.agents.rotate_key(99999)


class TestAddKey:
    @staticmethod
    def _capture(captured: list[httpx.Request], body: Any = None) -> Any:
        def handler(req: httpx.Request) -> httpx.Response:
            captured.append(req)
            return httpx.Response(
                200, json=response("runtime_key_add") if body is None else body
            )

        return handler

    def test_url_method_and_parse(self) -> None:
        captured: list[httpx.Request] = []
        with _make_user(self._capture(captured)) as c:
            result = c.agents.add_key(42, label="prod-2026-12")

        assert captured[0].method == "POST"
        assert captured[0].url.raw_path == b"/v1/agents/42/api-keys"
        assert isinstance(result, AddedKeyResult)
        assert result.key_id == 13
        assert result.label == "prod-2026-12"
        assert result.key_prefix == "addkey"
        assert result.full_key.startswith("xag_addkey_")
        assert result.created_at.year == 2026

    def test_no_label_sends_an_empty_object(self) -> None:
        captured: list[httpx.Request] = []
        with _make_user(self._capture(captured)) as c:
            c.agents.add_key(42)
        assert captured[0].content == b"{}"
        assert captured[0].headers["content-type"] == "application/json"

    def test_a_label_is_sent_as_given_and_not_checked(self) -> None:
        captured: list[httpx.Request] = []
        with _make_user(self._capture(captured)) as c:
            c.agents.add_key(42, label="  ")
            c.agents.add_key(42, label="")
        assert [json.loads(r.content) for r in captured] == [
            {"label": "  "},
            {"label": ""},
        ]

    def test_a_null_label_in_the_answer_is_none(self) -> None:
        body = {**response("runtime_key_add"), "label": None}
        with _make_user(self._capture([], body)) as c:
            assert c.agents.add_key(42).label is None

    @pytest.mark.parametrize("agent_id", ["42", "..", None, 1.5])
    def test_a_non_integer_agent_id_raises_before_any_request(
        self, agent_id: Any
    ) -> None:
        captured: list[httpx.Request] = []
        with _make_user(self._capture(captured)) as c, pytest.raises(TypeError):
            c.agents.add_key(agent_id)
        assert captured == []

    def test_label_is_keyword_only(self) -> None:
        captured: list[httpx.Request] = []
        with _make_user(self._capture(captured)) as c, pytest.raises(TypeError):
            c.agents.add_key(42, "x")  # type: ignore[misc]
        assert captured == []

    @pytest.mark.parametrize(
        "body",
        [
            {**response("runtime_key_add"), "full_key": ""},
            {k: v for k, v in response("runtime_key_add").items() if k != "full_key"},
            {**response("runtime_key_add"), "full_key": None},
            [response("runtime_key_add")],
            "not an object",
            {k: v for k, v in response("runtime_key_add").items() if k != "id"},
        ],
        ids=[
            "empty-full-key",
            "no-full-key",
            "null-full-key",
            "array",
            "string",
            "no-id",
        ],
    )
    def test_a_body_without_a_usable_key_is_malformed(self, body: Any) -> None:
        with (
            _make_user(self._capture([], body)) as c,
            pytest.raises(MalformedResponse) as exc,
        ):
            c.agents.add_key(42)
        assert "may already have been created" in exc.value.message

    @staticmethod
    def _assert_no_secret_in_chain(exc: Any, secret: str) -> None:
        # Any 8-character piece of the secret part counts as a leak, and the
        # whole chain of causes and contexts is searched.
        text = "".join(traceback.format_exception(exc))
        text += str(exc) + repr(exc.__cause__) + repr(exc.__context__)
        body = secret[len("xag_addkey_") :]
        for piece in (body[:8], body[-8:], body[8:16]):
            assert piece not in text
        assert secret not in text

    def test_a_missing_created_at_does_not_leak_the_secret(self) -> None:
        secret = response("runtime_key_add")["full_key"]
        body = {
            k: v for k, v in response("runtime_key_add").items() if k != "created_at"
        }
        with (
            _make_user(self._capture([], body)) as c,
            pytest.raises(MalformedResponse) as exc,
        ):
            c.agents.add_key(42)
        assert "created_at" in exc.value.message
        self._assert_no_secret_in_chain(exc.value, secret)
        assert exc.value.__cause__ is None
        assert exc.value.__context__ is None

    def test_a_wrongly_typed_full_key_does_not_leak_the_secret(self) -> None:
        secret = response("runtime_key_add")["full_key"]
        body = {**response("runtime_key_add"), "full_key": [secret]}
        with (
            _make_user(self._capture([], body)) as c,
            pytest.raises(MalformedResponse) as exc,
        ):
            c.agents.add_key(42)
        self._assert_no_secret_in_chain(exc.value, secret)
        assert exc.value.__cause__ is None
        assert exc.value.__context__ is None

    @pytest.mark.parametrize(
        ("status", "body", "expected"),
        [
            (401, error_envelope("invalid_api_key"), InvalidAPIKey),
            (404, error_envelope("agent_not_found"), AgentNotFound),
            (422, error_envelope("validation_422"), InvalidInput),
            (
                409,
                {
                    "error": {
                        "code": "internal_error",
                        "message": "Runtime key creation conflict.",
                    }
                },
                InternalError,
            ),
            (500, error_envelope("internal_error"), InternalError),
        ],
        ids=["401", "404", "422", "409", "500"],
    )
    def test_error_statuses_map_to_their_exceptions(
        self, status: int, body: dict[str, Any], expected: type[Exception]
    ) -> None:
        captured: list[httpx.Request] = []

        def handler(req: httpx.Request) -> httpx.Response:
            captured.append(req)
            return httpx.Response(status, json=body)

        with _make_user(handler) as c, pytest.raises(expected) as exc:
            c.agents.add_key(42, label="x")
        assert len(captured) == 1
        assert captured[0].method == "POST"
        assert captured[0].url.path == "/v1/agents/42/api-keys"
        assert json.loads(captured[0].content) == {"label": "x"}
        assert type(exc.value) is expected
        assert exc.value.http_status == status  # type: ignore[attr-defined]

    @pytest.mark.parametrize(
        ("status", "body"),
        [
            (404, {"detail": "Not Found"}),
            (405, {"detail": "Method Not Allowed"}),
        ],
    )
    def test_a_server_without_the_route_is_internal_error(
        self, status: int, body: dict[str, Any]
    ) -> None:
        with (
            _make_user(lambda req: httpx.Response(status, json=body)) as c,
            pytest.raises(InternalError) as exc,
        ):
            c.agents.add_key(42)
        assert not isinstance(exc.value, AgentNotFound)
        assert exc.value.http_status == status

    def test_a_connection_failure_is_a_transport_error(self) -> None:
        def handler(req: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("boom", request=req)

        with _make_user(handler) as c, pytest.raises(XAgentTransportError):
            c.agents.add_key(42)

    def test_docstrings_point_at_each_other(self) -> None:
        from xagent_sdk._agents import AgentsAPI

        assert "add_key()" in (AgentsAPI.rotate_key.__doc__ or "")
        add_doc = " ".join((AgentsAPI.add_key.__doc__ or "").split())
        assert "Not safe to resend" in add_doc
        assert "XAgentTransportError" in add_doc


class TestRuntimeKeys:
    @pytest.mark.parametrize(
        ("include_revoked", "query"),
        [(False, b""), (True, b"include_revoked=true")],
    )
    def test_list_keys_url_and_parse(self, include_revoked: bool, query: bytes) -> None:
        captured: list[httpx.Request] = []

        def handler(req: httpx.Request) -> httpx.Response:
            captured.append(req)
            return httpx.Response(200, json=response("runtime_keys_list"))

        with _make_user(handler) as c:
            keys = c.agents.list_keys(42, include_revoked=include_revoked)

        assert captured[0].method == "GET"
        assert captured[0].url.path == "/v1/agents/42/api-keys"
        assert captured[0].url.query == query
        assert [type(key) for key in keys] == [RuntimeKeyInfo, RuntimeKeyInfo]
        assert [(k.key_id, k.status, k.label) for k in keys] == [
            (12, "active", None),
            (7, "paused", "ci"),
        ]
        assert keys[0].key_prefix == "newabc"
        assert keys[0].masked_key.startswith("xag_newabc_")
        assert keys[0].created_at.year == 2026
        assert keys[0].last_used_at is not None
        assert keys[1].last_used_at is None
        assert keys[1].revoked_at is None

    def test_list_keys_empty(self) -> None:
        def handler(req: httpx.Request) -> httpx.Response:
            return httpx.Response(200, json=[])

        with _make_user(handler) as c:
            assert c.agents.list_keys(42) == []

    @pytest.mark.parametrize(
        "body",
        [
            pytest.param({}, id="object"),
            pytest.param({"keys": []}, id="wrapped"),
            pytest.param(None, id="null"),
            pytest.param(["xag_newabc"], id="item-not-object"),
            pytest.param([{"key_prefix": "newabc"}], id="item-missing-fields"),
        ],
    )
    def test_list_keys_never_reads_a_wrong_body_as_empty(self, body: Any) -> None:
        def handler(req: httpx.Request) -> httpx.Response:
            return httpx.Response(200, json=body)

        with _make_user(handler) as c, pytest.raises(MalformedResponse):
            c.agents.list_keys(42)

    def test_revoke_key_url_and_parse(self) -> None:
        captured: list[httpx.Request] = []

        def handler(req: httpx.Request) -> httpx.Response:
            captured.append(req)
            return httpx.Response(200, json=response("runtime_key_revoke"))

        with _make_user(handler) as c:
            result = c.agents.revoke_key(42, 12)

        assert captured[0].method == "DELETE"
        assert captured[0].url.path == "/v1/agents/42/api-keys/12"
        assert captured[0].content == b""
        assert isinstance(result, RevokeKeyResult)
        assert (result.key_id, result.key_prefix, result.revoked) == (
            12,
            "newabc",
            True,
        )
        assert result.revoked_at.year == 2026

    def test_revoke_key_reports_an_already_revoked_key(self) -> None:
        def handler(req: httpx.Request) -> httpx.Response:
            return httpx.Response(
                200, json={**response("runtime_key_revoke"), "revoked": False}
            )

        with _make_user(handler) as c:
            assert c.agents.revoke_key(42, 12).revoked is False

    def test_revoke_key_wrong_body_is_malformed(self) -> None:
        def handler(req: httpx.Request) -> httpx.Response:
            return httpx.Response(200, json={"deleted": True})

        with _make_user(handler) as c, pytest.raises(MalformedResponse):
            c.agents.revoke_key(42, 12)

    @pytest.mark.parametrize(
        ("fixture", "expected"),
        [("agent_not_found", AgentNotFound), ("api_key_not_found", APIKeyNotFound)],
    )
    def test_not_found_codes_map_to_distinct_errors(
        self, fixture: str, expected: type[Exception]
    ) -> None:
        def handler(req: httpx.Request) -> httpx.Response:
            return httpx.Response(404, json=error_envelope(fixture))

        with _make_user(handler) as c:
            with pytest.raises(expected):
                c.agents.revoke_key(42, 12)
            if expected is AgentNotFound:
                with pytest.raises(AgentNotFound):
                    c.agents.list_keys(42)


class TestAgentSkills:
    @pytest.mark.parametrize(
        ("skills", "expected_body"),
        [
            pytest.param(["b", "a", "b"], {"skills": ["b", "a", "b"]}, id="duplicates"),
            pytest.param([], {"skills": []}, id="empty"),
            pytest.param("abc", None, id="string"),
        ],
    )
    def test_replace_skills_input_shapes(
        self, skills: Any, expected_body: dict[str, Any] | None
    ) -> None:
        captured: list[httpx.Request] = []

        def handler(req: httpx.Request) -> httpx.Response:
            captured.append(req)
            return httpx.Response(200, json=response("agent_skills_update"))

        with _make_user(handler) as c:
            if expected_body is None:
                with pytest.raises(TypeError, match="not a single string"):
                    c.agents.replace_skills(7, skills)
                assert captured == []
            else:
                c.agents.replace_skills(7, skills)
                assert len(captured) == 1
                assert json.loads(captured[0].content) == expected_body

    @pytest.mark.parametrize(
        ("body", "expected"),
        [
            pytest.param({}, None, id="empty-object"),
            pytest.param({"agent_id": 7}, None, id="skills-missing"),
            pytest.param({"agent_id": 7, "skills": None}, None, id="skills-null"),
            pytest.param({"agent_id": 7, "skills": "a"}, None, id="skills-string"),
            pytest.param({"agent_id": 7, "skills": [1]}, None, id="skills-not-strings"),
            pytest.param({"skills": []}, None, id="agent-id-missing"),
            pytest.param([], None, id="array"),
            pytest.param({"agent_id": 7, "skills": []}, [], id="real-empty"),
        ],
    )
    def test_get_skills_malformed_bodies(self, body: Any, expected: Any) -> None:
        # A body of the wrong shape must never read as "the agent has no
        # skills": the list is usually edited and written straight back.
        with _make_user(lambda req: httpx.Response(200, json=body)) as c:
            if expected is None:
                with pytest.raises(MalformedResponse) as exc:
                    c.agents.get_skills(7)
                assert exc.value.http_status is None
            else:
                assert c.agents.get_skills(7) == expected

    def test_get_skills_returns_names_in_server_order(self) -> None:
        fixture = response("agent_skills")
        with _make_user(lambda req: httpx.Response(200, json=fixture)) as c:
            assert c.agents.get_skills(7) == fixture["skills"]

    @pytest.mark.parametrize("method", ["get_skills", "replace_skills"])
    def test_agent_id_is_encoded_into_the_path(self, method: str) -> None:
        captured: list[httpx.Request] = []

        def handler(req: httpx.Request) -> httpx.Response:
            captured.append(req)
            if method == "get_skills":
                return httpx.Response(200, json=response("agent_skills"))
            return httpx.Response(200, json=response("agent_skills_update"))

        with _make_user(handler) as c:
            if method == "get_skills":
                c.agents.get_skills("7/../8")  # type: ignore[arg-type]
            else:
                c.agents.replace_skills("7/../8", [])  # type: ignore[arg-type]

        assert len(captured) == 1
        assert captured[0].url.raw_path == b"/v1/agents/7%2F..%2F8/skills"

    @pytest.mark.parametrize(
        "body",
        [
            pytest.param(response("agent_skills_update"), id="fixture"),
            pytest.param({"agent_id": 7, "skills": []}, id="missing-unresolved"),
            pytest.param(
                {"agent_id": 7, "unresolved_for_caller": []}, id="missing-skills"
            ),
        ],
    )
    def test_replace_skills_parses_update(self, body: dict[str, Any]) -> None:
        with _make_user(lambda req: httpx.Response(200, json=body)) as c:
            if "unresolved_for_caller" not in body or "skills" not in body:
                with pytest.raises(MalformedResponse):
                    c.agents.replace_skills(7, [])
                return
            result = c.agents.replace_skills(7, ["weekly-report"])
        fixture = response("agent_skills_update")
        assert result == AgentSkillsUpdate(**fixture)
        assert result.agent_id == fixture["agent_id"]
        assert result.skills == fixture["skills"]
        assert result.unresolved_for_caller == fixture["unresolved_for_caller"]
        assert result.unresolved_for_caller


# Every method whose path comes from ``_agent_path``. ``True`` would
# otherwise pass ``operator.index`` as id 1 and ``False`` as id 0.
_AGENT_ID_CALLS: dict[str, Any] = {
    "get": lambda a, i: a.get(i),
    "update": lambda a, i: a.update(i, name="x"),
    "list_assignable_models": lambda a, i: a.list_assignable_models(i),
    "add_key": lambda a, i: a.add_key(i),
    "publish": lambda a, i: a.publish(i),
    "unpublish": lambda a, i: a.unpublish(i),
    "get_connectors": lambda a, i: a.get_connectors(i),
    "replace_connectors": lambda a, i: a.replace_connectors(
        i, [], all_connectors=False
    ),
}


class TestBoolAgentId:
    @pytest.mark.parametrize("method", list(_AGENT_ID_CALLS))
    @pytest.mark.parametrize("agent_id", [True, False])
    def test_a_bool_agent_id_raises_before_any_request(
        self, method: str, agent_id: bool
    ) -> None:
        calls: list[httpx.Request] = []

        def handler(req: httpx.Request) -> httpx.Response:
            calls.append(req)
            return httpx.Response(200, json={})

        with (
            _make_user(handler) as c,
            pytest.raises(TypeError, match="^an id must be an integer, not bool$"),
        ):
            _AGENT_ID_CALLS[method](c.agents, agent_id)
        assert calls == []
