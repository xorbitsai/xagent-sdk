"""The ``client.client_applications`` namespace exposed on ``UserClient``.

A client application is an external access identity that a team
administrator creates in the web app. Granting an agent to it lets the
customer's own system call that agent through the application. This
namespace lets a team administrator's personal key read the team's client
applications, change their name, description and quota with ``update()``,
and manage which agents are granted to them.

The webhook subscriptions of an application are managed through the
``client_applications.webhooks`` sub-namespace, which is also defined here.

This module is internal -- consumers reach it via
``user_client.client_applications`` -- so the classes are exported via the
user client and not re-exported from ``xagent_sdk.__init__``.
"""

import operator
from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING, Any
from urllib.parse import quote

from xagent_sdk._base import _json_body, _no_content
from xagent_sdk._mcp_servers import _UNSET, _Unset
from xagent_sdk.types import (
    ClientApplication,
    ClientApplicationDetail,
    ClientApplicationGrant,
    ClientApplicationStatus,
    ClientApplicationWebhook,
    ClientApplicationWebhookSent,
    SessionProcessView,
    WebhookDelivery,
    WebhookDeliveryState,
    _parse_client_application_detail,
    _parse_client_application_grant_write,
    _parse_client_application_list,
    _parse_client_application_write,
    _parse_webhook_delivery_list,
    _parse_webhook_delivery_write,
    _parse_webhook_list,
    _parse_webhook_retry_attention,
    _parse_webhook_sent_write,
    _parse_webhook_write,
)

if TYPE_CHECKING:
    from xagent_sdk.user_client import UserClient

# ``ClientApplicationsAPI.list()`` shadows the ``list`` builtin inside the
# class body, so a ``list[...]`` annotation on a later method cannot resolve
# to the builtin type. Reference it through a module-scope alias instead.
_ClientApplicationList = list[ClientApplication]
# The same holds for ``ClientApplicationWebhooksAPI.list()``.
_WebhookList = list[ClientApplicationWebhook]
_WebhookDeliveryList = list[WebhookDelivery]


def _integer_id(value: int) -> int:
    """Return ``value`` as an id, or raise ``TypeError`` before a request is sent.

    ``operator.index`` refuses strings and floats but accepts a ``bool``,
    because ``bool`` is a subclass of ``int``: ``True`` would become id 1
    and ``False`` id 0. A ``bool`` is therefore refused first.
    """
    if isinstance(value, bool):
        raise TypeError(f"an id must be an integer, not {type(value).__name__}")
    return operator.index(value)


def _application_path(client_application_id: int) -> str:
    """The URL path of one client application.

    The id must be an integer: the server decodes ``%2F`` back into ``/``
    before routing, so a string such as ``"5/grants"`` would reach another
    endpoint even after encoding. Anything that is not an integer, and a
    ``bool``, raises ``TypeError`` before a request is sent.
    """
    index = quote(str(_integer_id(client_application_id)), safe="")
    return f"/v1/client-applications/{index}"


def _grant_path(client_application_id: int, grant_id: int) -> str:
    """The URL path of one grant of a client application (same id rules)."""
    index = quote(str(_integer_id(grant_id)), safe="")
    return f"{_application_path(client_application_id)}/grants/{index}"


def _webhook_path(client_application_id: int, webhook_id: int) -> str:
    """The URL path of one webhook subscription of a client application (same
    id rules)."""
    index = quote(str(_integer_id(webhook_id)), safe="")
    return f"{_application_path(client_application_id)}/webhooks/{index}"


def _quota_config_argument(value: Mapping[str, Any] | None) -> dict[str, Any] | None:
    """Copy ``quota_config`` into a plain dict for the request body.

    ``None`` stays ``None`` and is sent as ``null``. Anything that is not a
    mapping raises ``TypeError`` before any request: ``dict()`` would accept
    a list of pairs, or turn ``[]`` or ``""`` into ``{}``, which removes
    every sub-quota.
    """
    if value is None:
        return None
    if not isinstance(value, Mapping):
        raise TypeError(f"quota_config must be a mapping, not {type(value).__name__}")
    return dict(value)


def _event_types_argument(value: Sequence[str] | None) -> list[str] | None:
    """Copy ``event_types`` into a plain list for the request body.

    ``None`` stays ``None`` and is sent as ``null``. A ``str``, ``bytes``,
    ``bytearray`` or mapping raises ``TypeError`` before any request:
    ``list()`` would split it into characters, byte values or keys and send
    those as event types.
    """
    if value is None:
        return None
    if isinstance(value, str | bytes | bytearray | Mapping):
        raise TypeError(
            f"event_types must be a list of strings, not {type(value).__name__}"
        )
    return list(value)


class ClientApplicationsAPI:
    """The ``user_client.client_applications`` namespace.

    Only available on Xagent Cloud; a self-hosted server answers 404. A
    self-hosted server that also serves the web app can answer 405 to the
    methods that write instead. Neither answer has a V1 error envelope, so
    both surface as ``InternalError`` carrying that status on
    ``http_status``, not as ``ClientApplicationNotFound``.

    Only the personal key of a team administrator can use it. A key whose
    holder is a team member but not an administrator, or is in no team,
    raises ``TeamAdminRequired``; a key whose holder is a platform
    administrator raises ``InvalidAPIKey``.

    It works on the client applications of the key holder's own team. An
    application of another team and one that does not exist both raise
    ``ClientApplicationNotFound``. A revoked application
    (``status == ClientApplicationStatus.REVOKED``) can still be read with
    ``get()`` and appears in ``list()``, but every method that changes it, its
    grants or its webhook subscriptions raises ``ClientApplicationNotFound``.

    Creating an application, rotating its secret, revoking it, its OAuth
    settings, and changing its policy or token refresh webhook address can
    only be done in the web app; this namespace has no method for them.
    ``update()`` changes its name, description and quota. Its webhook
    subscriptions are in ``webhooks``.
    """

    def __init__(self, client: "UserClient") -> None:
        self._client = client
        self.webhooks = ClientApplicationWebhooksAPI(client)

    def list(
        self, status: ClientApplicationStatus | str | None = None
    ) -> _ClientApplicationList:
        """``GET /v1/client-applications`` -- list the team's client applications.

        Returns the entries in the order the server sends them; the SDK does
        not reorder them. The entries do not carry their grants; use
        ``get()`` for those. An empty list means the team has none. Pass
        ``status`` (``ClientApplicationStatus.ACTIVE`` or ``REVOKED``, or the
        same string) to list only the applications in that state. The value
        is sent as given; the SDK does not check it, and the server answers
        ``InvalidInput`` (HTTP 422) for any other value.

        Parsing is strict: if any entry does not match the expected shape,
        the whole call raises ``MalformedResponse`` rather than returning a
        partial list. A body that is not a JSON array also raises it; it is
        never read as an empty list.

        Raises:
            TeamAdminRequired: the key holder is not a team administrator.
            InvalidInput: ``status`` is not ``"active"`` or ``"revoked"``
                (HTTP 422).
            InvalidAPIKey: the key is not accepted, or its holder is a
                platform administrator.
            MalformedResponse: the response status is not 200, the body is
                not JSON, or it is not an array of client applications.
        """
        path = "/v1/client-applications"
        if status is not None:
            path += f"?status={quote(str(status), safe='')}"
        resp = self._client._request("GET", path)
        return _parse_client_application_list(
            _json_body(resp, "client application list")
        )

    def get(self, client_application_id: int) -> ClientApplicationDetail:
        """``GET /v1/client-applications/{client_application_id}`` -- fetch one.

        Returns the application with its ``grants``, which is ``[]`` when no
        agent is granted yet.

        Raises:
            TypeError: ``client_application_id`` is not an integer or is a
                ``bool``; raised before any request is sent.
            ClientApplicationNotFound: the application does not exist or
                belongs to another team.
            TeamAdminRequired: the key holder is not a team administrator.
            InvalidInput: the id is outside the range the server accepts
                (HTTP 422).
            InvalidAPIKey: the key is not accepted, or its holder is a
                platform administrator.
            MalformedResponse: the response status is not 200, the body is
                not JSON, or it is not a client application object with its
                grants.
        """
        path = _application_path(client_application_id)
        resp = self._client._request("GET", path)
        return _parse_client_application_detail(
            _json_body(resp, "client application detail")
        )

    def update(
        self,
        client_application_id: int,
        *,
        name: str | _Unset = _UNSET,
        description: str | None | _Unset = _UNSET,
        quota_config: Mapping[str, Any] | _Unset = _UNSET,
    ) -> ClientApplicationDetail:
        """``PATCH /v1/client-applications/{client_application_id}`` -- change
        the name, description or quota of a client application.

        Only the arguments you pass are sent; one you leave out keeps its
        stored value. Passing none at all sends an empty body, and the server
        answers with the application unchanged.

        ``name`` is trimmed by the server and must then be non-empty, at most
        100 characters and free of control characters. ``description=None``
        clears the description. Neither ``name`` nor ``quota_config`` accepts
        ``None``: the type hints exclude it, and a ``None`` passed anyway is
        sent as ``null`` and refused by the server with ``InvalidInput``
        (HTTP 422), as is any other value the server does not accept.

        ``quota_config`` replaces the whole object; send every key you want
        to keep. ``{}`` removes all sub-quotas. Any mapping is accepted and
        copied; anything else except ``None``, such as a list or a string,
        raises ``TypeError`` before any request is sent, so it is never read
        as ``{}``. To change one key, read the application with ``get()``,
        change a copy of ``app.quota_config`` and pass the copy back. There
        is no conflict detection: of two concurrent writers the later one
        wins, so a quota change someone else makes between your ``get()``
        and ``update()`` is overwritten. ``agent_executions_per_month``,
        when present, must be a non-negative integer, otherwise the server
        answers ``InvalidInput``.

        The policy and the token refresh webhook address cannot be changed
        here, only in the web app; this method has no argument for them.

        Sending the same arguments again gives the same result, so a retry
        after a timeout is safe.

        Returns the application as it is stored after the change, with its
        ``grants``.

        Raises:
            TypeError: ``client_application_id`` is not an integer or is a
                ``bool``, or ``quota_config`` is neither a mapping nor
                ``None``; raised before any request is sent.
            ClientApplicationNotFound: the application does not exist,
                belongs to another team, or is revoked.
            TeamAdminRequired: the key holder is not a team administrator.
            InvalidInput: a value is not accepted (for example ``None`` for
                ``name`` or ``quota_config``, an empty name, or a quota value
                that is not a non-negative integer), or the id is out of
                range (HTTP 422).
            InvalidAPIKey: the key is not accepted, or its holder is a
                platform administrator.
            MalformedResponse: the response status is not 200, the body is
                not JSON, or it is not a client application object with its
                grants. The change may already be stored; repeating the call
                is safe.
        """
        path = _application_path(client_application_id)
        body: dict[str, Any] = {}
        if name is not _UNSET:
            body["name"] = name
        if description is not _UNSET:
            body["description"] = description
        if quota_config is not _UNSET:
            body["quota_config"] = _quota_config_argument(quota_config)
        resp = self._client._request("PATCH", path, json=body)
        return _parse_client_application_write(
            _json_body(resp, "client application update"),
            "client application update",
        )

    def grant(
        self, client_application_id: int, agent_id: int
    ) -> ClientApplicationGrant:
        """``POST /v1/client-applications/{client_application_id}/grants`` --
        grant an agent to a client application.

        The agent must belong to the application's team, be owned by the key
        holder, and be published. All agents granted to one application must
        share a single owner. The new grant has the three session switches
        off and ``session_process_view`` set to ``SessionProcessView.SHOW``;
        change them with ``update_grant()``.

        This call is not idempotent. If a call times out and is sent again
        after the first one succeeded, the second raises
        ``ClientApplicationGrantExists``; use ``get()`` to find the grant. A
        ``MalformedResponse`` can arrive after the grant was created, so call
        ``get()`` before sending it again.

        Raises:
            TypeError: an id is not an integer or is a ``bool``; raised
                before any request is sent.
            ClientApplicationNotFound: the application does not exist,
                belongs to another team, or is revoked.
            AgentNotFound: the agent does not exist, belongs to another team,
                or is not owned by the key holder.
            AgentNotPublished: the agent is a draft; publish it in the web
                app first.
            ClientApplicationGrantExists: the agent is already granted to
                this application.
            ClientApplicationGrantOwnerMismatch: the application already
                holds an agent with a different owner.
            TeamAdminRequired: the key holder is not a team administrator.
            InvalidInput: an id is outside the range the server accepts
                (HTTP 422).
            InvalidAPIKey: the key is not accepted, or its holder is a
                platform administrator.
            MalformedResponse: the response status is not 200, the body is
                not JSON, or it is not a grant object. The grant may already
                exist.
        """
        path = _application_path(client_application_id) + "/grants"
        body: dict[str, Any] = {"target_id": _integer_id(agent_id)}
        resp = self._client._request("POST", path, json=body)
        return _parse_client_application_grant_write(
            _json_body(resp, "client application grant"),
            "client application grant",
        )

    def revoke_grant(self, client_application_id: int, grant_id: int) -> None:
        """``DELETE /v1/client-applications/{client_application_id}/grants/{grant_id}``
        -- remove a grant.

        Returns ``None`` once the server answers 204, which carries no body.
        Any other success status (for example a redirect this client does not
        follow, or a 200 from a proxy) raises ``MalformedResponse`` carrying
        that status instead of being reported as done. Calling it again for
        a grant that is already gone raises ``ClientApplicationGrantNotFound``.

        Raises:
            TypeError: an id is not an integer or is a ``bool``; raised
                before any request is sent.
            ClientApplicationNotFound: the application does not exist,
                belongs to another team, or is revoked.
            ClientApplicationGrantNotFound: the grant does not exist or
                belongs to another application (including one already
                removed).
            TeamAdminRequired: the key holder is not a team administrator.
            InvalidInput: an id is outside the range the server accepts
                (HTTP 422).
            InvalidAPIKey: the key is not accepted, or its holder is a
                platform administrator.
            MalformedResponse: the response status is not 204. The grant may
                already be removed; a repeated call then raises
                ``ClientApplicationGrantNotFound``.
        """
        path = _grant_path(client_application_id, grant_id)
        resp = self._client._request("DELETE", path)
        _no_content(resp, "client application grant removal")

    def update_grant(
        self,
        client_application_id: int,
        grant_id: int,
        *,
        session_file_uploads_enabled: bool | _Unset = _UNSET,
        session_conversation_history_enabled: bool | _Unset = _UNSET,
        session_voice_enabled: bool | _Unset = _UNSET,
        session_process_view: SessionProcessView | str | _Unset = _UNSET,
    ) -> ClientApplicationGrant:
        """``PATCH /v1/client-applications/{client_application_id}/grants/{grant_id}``
        -- change the session settings of a grant.

        Only the arguments you pass are sent; one you leave out keeps its
        stored value. None of the four accepts ``None``: the type hints
        exclude it, and a ``None`` passed anyway is sent as ``null`` and
        refused by the server with ``InvalidInput`` (HTTP 422). Passing no
        argument at all sends an empty body, which the server also refuses
        with ``InvalidInput``.

        ``session_process_view`` is ``"show"``, ``"collapsed"`` or
        ``"hidden"`` (a ``SessionProcessView`` member or the same string);
        the SDK sends it as given and the server answers ``InvalidInput``
        for any other value.

        Sending the same arguments again gives the same result, so a retry
        after a timeout is safe.

        Raises:
            TypeError: an id is not an integer or is a ``bool``; raised
                before any request is sent.
            ClientApplicationNotFound: the application does not exist,
                belongs to another team, or is revoked.
            ClientApplicationGrantNotFound: the grant does not exist or
                belongs to another application.
            TeamAdminRequired: the key holder is not a team administrator.
            InvalidInput: no argument was passed, a value is ``None`` or has
                the wrong type, ``session_process_view`` is not one of the
                three values, or an id is out of range (HTTP 422).
            InvalidAPIKey: the key is not accepted, or its holder is a
                platform administrator.
            MalformedResponse: the response status is not 200, the body is
                not JSON, or it is not a grant object. The change may already
                be stored; repeating the call is safe.
        """
        path = _grant_path(client_application_id, grant_id)
        body: dict[str, Any] = {}
        for key, value in (
            ("session_file_uploads_enabled", session_file_uploads_enabled),
            (
                "session_conversation_history_enabled",
                session_conversation_history_enabled,
            ),
            ("session_voice_enabled", session_voice_enabled),
            ("session_process_view", session_process_view),
        ):
            if value is not _UNSET:
                body[key] = value
        resp = self._client._request("PATCH", path, json=body)
        return _parse_client_application_grant_write(
            _json_body(resp, "client application grant update"),
            "client application grant update",
        )


class ClientApplicationWebhooksAPI:
    """The ``user_client.client_applications.webhooks`` namespace.

    Webhook subscriptions of a client application, on Xagent Cloud only (see
    ``ClientApplicationsAPI``). The same rules apply for self-hosted servers,
    team administrators, and applications of another team or that do not
    exist.

    A client application can have at most 5 subscriptions. In the paths
    below, ``{id}`` is the ``client_application_id``.

    A revoked application can still be read: ``list()`` and
    ``list_deliveries()`` work on it, and every other method raises
    ``ClientApplicationNotFound``.
    """

    def __init__(self, client: "UserClient") -> None:
        self._client = client

    def list(self, client_application_id: int) -> _WebhookList:
        """``GET /v1/client-applications/{id}/webhooks`` --
        list the subscriptions of a client application.

        Returns them ordered by id, oldest first. An empty list means the
        application has no subscriptions.

        Parsing is strict: if any entry does not match the expected shape,
        the whole call raises ``MalformedResponse`` rather than returning a
        partial list. A body that is not a JSON array also raises it; it is
        never read as an empty list.

        Raises:
            TypeError: ``client_application_id`` is not an integer or is a
                ``bool``; raised before any request is sent.
            ClientApplicationNotFound: the application does not exist or
                belongs to another team.
            TeamAdminRequired: the key holder is not a team administrator.
            InvalidInput: the id is outside the range the server accepts
                (HTTP 422).
            InvalidAPIKey: the key is not accepted, or its holder is a
                platform administrator.
            MalformedResponse: the response status is not 200, the body is
                not JSON, or it is not an array of subscriptions.
        """
        path = _application_path(client_application_id) + "/webhooks"
        resp = self._client._request("GET", path)
        return _parse_webhook_list(_json_body(resp, "webhook subscription list"))

    def create(
        self,
        client_application_id: int,
        *,
        url: str,
        event_types: Sequence[str],
        description: str | None = None,
        enabled: bool = True,
    ) -> ClientApplicationWebhookSent:
        """``POST /v1/client-applications/{client_application_id}/webhooks`` --
        subscribe an address to events of a client application.

        ``url`` must be an HTTPS address with a host name, ASCII only, without
        a user name, password or ``#`` fragment, and at most 1000 characters.
        ``event_types`` must not be empty; the types available today are
        ``message_sent``, ``response_completed``, ``response_empty`` and
        ``response_failed``. ``description`` is at most 200 characters and is
        left out of the request when it is ``None``. The SDK checks none of
        this; the server answers ``InvalidInput`` (HTTP 422) for a value it
        does not accept. An application can have at most 5 subscriptions; the
        sixth also raises ``InvalidInput``.

        A new subscription has to be verified before it receives events.
        The platform sends a handshake to ``url`` at once; its JSON body
        carries a ``challenge`` which your endpoint hands to the code that
        calls ``verify()``. Until then ``awaiting_verification`` is true and
        ``enabled`` is false. The ``enabled`` argument sets whether the
        subscription is switched on once it is verified; a later
        ``update(enabled=False)`` changes that.

        The call waits until the handshake has been sent. A handshake that
        could not be delivered does not make the call fail: the subscription
        is saved and ``send_result`` says what happened. Fix the receiver and
        call ``resend_verification()``.

        Sending handshakes is rate limited per application and per team.
        Above the limit the call raises ``RateLimited``, and when the
        platform is busy sending it raises ``TemporarilyUnavailable``; in
        both cases ``retry_after`` is the suggested wait in seconds and
        nothing was saved.

        This call is not idempotent. A resend after a timeout creates another
        subscription, so call ``list()`` before sending it again. A
        ``MalformedResponse`` can arrive after the subscription was created,
        so call ``list()`` first in that case too.

        Raises:
            TypeError: an id is not an integer or is a ``bool``, or
                ``event_types`` is a ``str``, ``bytes``, ``bytearray`` or
                mapping instead of a list; raised before any request is
                sent.
            ClientApplicationNotFound: the application does not exist,
                belongs to another team, or is revoked.
            TeamAdminRequired: the key holder is not a team administrator.
            InvalidInput: a value is not accepted, the application already
                has 5 subscriptions, or the id is out of range (HTTP 422).
            RateLimited: too many handshakes were sent for the application or
                the team; see ``retry_after``.
            TemporarilyUnavailable: the platform is busy sending handshakes;
                see ``retry_after``.
            InvalidAPIKey: the key is not accepted, or its holder is a
                platform administrator.
            MalformedResponse: the response status is not 201, the body is
                not JSON, or it is not a subscription object. The
                subscription may already exist.
        """
        path = _application_path(client_application_id) + "/webhooks"
        body: dict[str, Any] = {
            "url": url,
            "event_types": _event_types_argument(event_types),
            "enabled": enabled,
        }
        if description is not None:
            body["description"] = description
        resp = self._client._request("POST", path, json=body)
        return _parse_webhook_sent_write(
            _json_body(resp, "webhook subscription", expected_status=201),
            "webhook subscription",
        )

    def update(
        self,
        client_application_id: int,
        webhook_id: int,
        *,
        url: str | _Unset = _UNSET,
        event_types: Sequence[str] | _Unset = _UNSET,
        description: str | None | _Unset = _UNSET,
        enabled: bool | _Unset = _UNSET,
    ) -> ClientApplicationWebhookSent:
        """``PATCH /v1/client-applications/{id}/webhooks/{webhook_id}`` -- change a
        subscription.

        Only the arguments you pass are sent; one you leave out keeps its
        stored value. ``description=None`` clears the description. ``url``,
        ``event_types`` and ``enabled`` do not accept ``None``: the type hints
        exclude it, and a ``None`` passed anyway is sent as ``null`` and
        refused by the server with ``InvalidInput`` (HTTP 422). Passing no
        argument at all sends an empty body, which the server also refuses
        with ``InvalidInput``. The rules for the values are those of
        ``create()``.

        A new ``url`` has to be verified again. For a subscription that is
        already verified, the new address receives a handshake first; until
        ``verify()`` succeeds, events still go to the old address, ``url``
        still holds it, and the new address is ``verification.url``. For a
        subscription that is still waiting for its first handshake, the new
        address replaces the old one at once and receives a new handshake.
        Changing ``url`` back to the current address cancels a waiting
        address-change handshake. ``send_result`` is ``None`` when the call
        sent no handshake.

        On a subscription still waiting for its first handshake,
        ``enabled=False`` only decides that it stays off once verified, so it
        replaces the ``enabled`` given to ``create()``.

        ``enabled=True`` on a subscription that has not passed its first
        handshake raises ``WebhookStateConflict`` with ``reason ==
        "not_verified"``; call ``verify()`` first. ``enabled=True`` on one
        the platform disabled after failed deliveries also clears its
        ``disabled_reason`` and failure count.

        Only a call that sends a handshake can raise ``RateLimited`` or
        ``TemporarilyUnavailable``; the limits are those of ``create()``.

        Sending the same arguments again gives the same result, and the same
        new address does not get another handshake, so a retry after a
        timeout is safe.

        Raises:
            TypeError: an id is not an integer or is a ``bool``, or
                ``event_types`` is a ``str``, ``bytes``, ``bytearray`` or
                mapping instead of a list; raised before any request is
                sent.
            ClientApplicationNotFound: the application does not exist,
                belongs to another team, or is revoked.
            WebhookNotFound: the subscription does not exist or belongs to
                another application.
            WebhookStateConflict: ``reason`` is ``"not_verified"`` when
                ``enabled=True`` is sent for a subscription that has not
                passed its first handshake.
            TeamAdminRequired: the key holder is not a team administrator.
            InvalidInput: no argument was passed, a value is ``None`` where
                that is not allowed or is not accepted, or an id is out of
                range (HTTP 422).
            RateLimited: too many handshakes were sent for the application or
                the team; see ``retry_after``.
            TemporarilyUnavailable: the platform is busy sending handshakes;
                see ``retry_after``.
            InvalidAPIKey: the key is not accepted, or its holder is a
                platform administrator.
            MalformedResponse: the response status is not 200, the body is
                not JSON, or it is not a subscription object. The change may
                already be stored; repeating the call is safe.
        """
        path = _webhook_path(client_application_id, webhook_id)
        body: dict[str, Any] = {}
        if url is not _UNSET:
            body["url"] = url
        if event_types is not _UNSET:
            body["event_types"] = _event_types_argument(event_types)
        if description is not _UNSET:
            body["description"] = description
        if enabled is not _UNSET:
            body["enabled"] = enabled
        resp = self._client._request("PATCH", path, json=body)
        return _parse_webhook_sent_write(
            _json_body(resp, "webhook subscription update"),
            "webhook subscription update",
        )

    def verify(
        self, client_application_id: int, webhook_id: int, challenge: str
    ) -> ClientApplicationWebhook:
        """``POST /v1/client-applications/{id}/webhooks/{webhook_id}/verify`` --
        answer the handshake of a subscription.

        ``challenge`` is the ``challenge`` of the handshake's JSON body, which
        your endpoint received. When it does not match, the call raises
        ``InvalidInput`` (HTTP 422) and the subscription is unchanged.

        On success a new subscription is switched on unless ``enabled=False``
        was passed to ``create()`` or to a later ``update()``, and a
        subscription whose address changed starts using the new address. The
        returned subscription has no ``verification``. It is a
        ``ClientApplicationWebhook``, because this call sends no handshake and
        so has no ``send_result``.

        ``WebhookStateConflict`` carries one of three reasons here:
        ``"no_pending_verification"`` when no handshake is waiting, which
        includes a repeat of a call that already succeeded;
        ``"verification_expired"`` when ``verification.expires_at`` has passed,
        so call ``resend_verification()`` first; and
        ``"verification_url_changed"`` when the address changed after the
        handshake was sent, so call ``resend_verification()`` first.

        Raises:
            TypeError: an id is not an integer or is a ``bool``; raised
                before any request is sent.
            ClientApplicationNotFound: the application does not exist,
                belongs to another team, or is revoked.
            WebhookNotFound: the subscription does not exist or belongs to
                another application.
            WebhookStateConflict: see ``reason`` above.
            TeamAdminRequired: the key holder is not a team administrator.
            InvalidInput: ``challenge`` does not match or is not accepted,
                or an id is out of range (HTTP 422).
            InvalidAPIKey: the key is not accepted, or its holder is a
                platform administrator.
            MalformedResponse: the response status is not 200, the body is
                not JSON, or it is not a subscription object. The
                verification may already have succeeded; call ``list()`` to
                see the state.
        """
        path = _webhook_path(client_application_id, webhook_id) + "/verify"
        resp = self._client._request("POST", path, json={"challenge": challenge})
        return _parse_webhook_write(
            _json_body(resp, "webhook verification"), "webhook verification"
        )

    def resend_verification(
        self, client_application_id: int, webhook_id: int
    ) -> ClientApplicationWebhookSent:
        """``POST /v1/client-applications/{id}/webhooks/{webhook_id}/verification``
        -- send the handshake of a subscription again.

        Use it after a handshake could not be delivered, has expired, or
        belongs to an address that has since changed. The new handshake
        carries a new ``challenge``, and the previous one no longer works.
        Every call sends a new handshake. A subscription that is verified and
        has no address change waiting raises ``WebhookStateConflict`` with
        ``reason == "no_pending_verification"``.

        Sending handshakes is rate limited as for ``create()``:
        ``RateLimited`` and ``TemporarilyUnavailable`` carry ``retry_after``,
        and nothing was changed. ``verification.resend_available_at`` is only
        a hint about when sending again is likely to be accepted.

        Raises:
            TypeError: an id is not an integer or is a ``bool``; raised
                before any request is sent.
            ClientApplicationNotFound: the application does not exist,
                belongs to another team, or is revoked.
            WebhookNotFound: the subscription does not exist or belongs to
                another application.
            WebhookStateConflict: ``reason`` is ``"no_pending_verification"``
                when no handshake is waiting.
            TeamAdminRequired: the key holder is not a team administrator.
            InvalidInput: an id is out of range (HTTP 422).
            RateLimited: too many handshakes were sent for the application or
                the team; see ``retry_after``.
            TemporarilyUnavailable: the platform is busy sending handshakes;
                see ``retry_after``.
            InvalidAPIKey: the key is not accepted, or its holder is a
                platform administrator.
            MalformedResponse: the response status is not 200, the body is
                not JSON, or it is not a subscription object. The handshake
                may already have been sent, and the previous challenge no
                longer works.
        """
        path = _webhook_path(client_application_id, webhook_id) + "/verification"
        resp = self._client._request("POST", path)
        return _parse_webhook_sent_write(
            _json_body(resp, "webhook verification resend"),
            "webhook verification resend",
        )

    def delete(self, client_application_id: int, webhook_id: int) -> None:
        """``DELETE /v1/client-applications/{id}/webhooks/{webhook_id}``
        -- delete a subscription.

        Returns ``None`` once the server answers 204, which carries no body.
        The subscription's waiting handshake and its delivery records are
        deleted with it. Any other success status (for example a redirect
        this client does not follow, or a 200 from a proxy) raises
        ``MalformedResponse`` carrying that status instead of being reported
        as done. Calling it again for a subscription that is already gone
        raises ``WebhookNotFound``.

        Raises:
            TypeError: an id is not an integer or is a ``bool``; raised
                before any request is sent.
            ClientApplicationNotFound: the application does not exist,
                belongs to another team, or is revoked.
            WebhookNotFound: the subscription does not exist or belongs to
                another application (including one already deleted).
            TeamAdminRequired: the key holder is not a team administrator.
            InvalidInput: an id is outside the range the server accepts
                (HTTP 422).
            InvalidAPIKey: the key is not accepted, or its holder is a
                platform administrator.
            MalformedResponse: the response status is not 204. The
                subscription may already be deleted; a repeated call then
                raises ``WebhookNotFound``.
        """
        path = _webhook_path(client_application_id, webhook_id)
        resp = self._client._request("DELETE", path)
        _no_content(resp, "webhook subscription removal")

    def list_deliveries(
        self,
        client_application_id: int,
        webhook_id: int,
        *,
        state: WebhookDeliveryState | str | None = None,
        limit: int | None = None,
    ) -> _WebhookDeliveryList:
        """``GET /v1/client-applications/{id}/webhooks/{webhook_id}/deliveries``
        -- list the deliveries of a subscription.

        Returns the newest first. A delivery record does not contain the event
        itself. Pass ``state`` (a ``WebhookDeliveryState`` member or the same
        string) to list only the deliveries in that state, and ``limit`` to
        cap the number returned: 1 to 200, and the server returns 50 when it
        is left out. Both values are sent as given; the SDK does not check
        them, and the server answers ``InvalidInput`` (HTTP 422) for a state
        or a limit it does not accept.

        Parsing is strict: if any entry does not match the expected shape,
        the whole call raises ``MalformedResponse`` rather than returning a
        partial list. A body that is not a JSON array also raises it; it is
        never read as an empty list.

        Raises:
            TypeError: an id is not an integer or is a ``bool``; raised
                before any request is sent.
            ClientApplicationNotFound: the application does not exist or
                belongs to another team.
            WebhookNotFound: the subscription does not exist or belongs to
                another application.
            TeamAdminRequired: the key holder is not a team administrator.
            InvalidInput: ``state`` or ``limit`` is not accepted, or an id is
                out of range (HTTP 422).
            InvalidAPIKey: the key is not accepted, or its holder is a
                platform administrator.
            MalformedResponse: the response status is not 200, the body is
                not JSON, or it is not an array of deliveries.
        """
        path = _webhook_path(client_application_id, webhook_id) + "/deliveries"
        query = [
            f"{key}={quote(str(value), safe='')}"
            for key, value in (("state", state), ("limit", limit))
            if value is not None
        ]
        if query:
            path += "?" + "&".join(query)
        resp = self._client._request("GET", path)
        return _parse_webhook_delivery_list(_json_body(resp, "webhook delivery list"))

    def retry_delivery(
        self, client_application_id: int, webhook_id: int, delivery_id: int
    ) -> WebhookDelivery:
        """``POST .../webhooks/{webhook_id}/deliveries/{delivery_id}/retry`` under
        ``/v1/client-applications/{client_application_id}`` -- queue one
        delivery again.

        Only a delivery whose state is ``WebhookDeliveryState.NEEDS_ATTENTION``
        can be retried; its attempt count starts again. Returns the delivery
        after the change, with the state ``PENDING``.

        Raises:
            TypeError: an id is not an integer or is a ``bool``; raised
                before any request is sent.
            ClientApplicationNotFound: the application does not exist,
                belongs to another team, or is revoked.
            WebhookNotFound: the subscription does not exist or belongs to
                another application.
            WebhookDeliveryNotFound: the delivery does not exist or belongs
                to another subscription.
            WebhookStateConflict: ``reason`` is ``"subscription_disabled"``
                when the subscription is disabled, and
                ``"delivery_not_retryable"`` when the delivery does not need
                attention, which includes a repeat of a call that already
                succeeded.
            TeamAdminRequired: the key holder is not a team administrator.
            InvalidInput: an id is outside the range the server accepts
                (HTTP 422).
            InvalidAPIKey: the key is not accepted, or its holder is a
                platform administrator.
            MalformedResponse: the response status is not 200, the body is
                not JSON, or it is not a delivery object. The delivery may
                already be queued; a repeated call then raises
                ``WebhookStateConflict``.
        """
        index = quote(str(_integer_id(delivery_id)), safe="")
        path = _webhook_path(client_application_id, webhook_id)
        path += f"/deliveries/{index}/retry"
        resp = self._client._request("POST", path)
        return _parse_webhook_delivery_write(
            _json_body(resp, "webhook delivery retry"),
            "webhook delivery retry",
        )

    def retry_attention(self, client_application_id: int, webhook_id: int) -> int:
        """``POST /v1/client-applications/{id}/webhooks/{webhook_id}/retry-attention``
        -- queue every delivery that needs attention again.

        Queues the deliveries of the subscription whose state is
        ``WebhookDeliveryState.NEEDS_ATTENTION`` again, up to 500 per call,
        and returns how many it queued. Call it again only when it returned
        500; fewer means it queued every delivery that needed attention when
        it ran.

        Fix the receiver before you call it. A queued delivery that fails
        again goes back to ``NEEDS_ATTENTION``, so calling it again while the
        receiver still fails sends the same events again, and each failure
        counts toward the platform disabling the subscription.

        Raises:
            TypeError: an id is not an integer or is a ``bool``; raised
                before any request is sent.
            ClientApplicationNotFound: the application does not exist,
                belongs to another team, or is revoked.
            WebhookNotFound: the subscription does not exist or belongs to
                another application.
            WebhookStateConflict: ``reason`` is ``"subscription_disabled"``
                when the subscription is disabled.
            TeamAdminRequired: the key holder is not a team administrator.
            InvalidInput: an id is outside the range the server accepts
                (HTTP 422).
            InvalidAPIKey: the key is not accepted, or its holder is a
                platform administrator.
            MalformedResponse: the response status is not 200, the body is
                not JSON, or it does not carry the number retried. The
                deliveries may already be queued; calling it again queues
                only the deliveries in ``NEEDS_ATTENTION`` at that moment.
        """
        path = _webhook_path(client_application_id, webhook_id) + "/retry-attention"
        resp = self._client._request("POST", path)
        return _parse_webhook_retry_attention(
            _json_body(resp, "webhook retry-attention")
        )
