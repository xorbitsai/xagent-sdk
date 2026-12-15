# xagent-sdk-python

Python client SDK for the [xAgent](https://github.com/xorbitsai/xagent)
HTTP v1 API. Lets a SaaS app authenticate as a user, mint AI agents
from templates, and trigger them — all in a handful of lines.

> **Status**: early access. Optional
> `xagent_sdk.cloud.WorkspaceClient` (hosted workspace surface) selects a
> hosted region. **Breaking change vs 0.1.0**: the SDK
> exposes two clients (``UserClient`` for a personal key, ``AgentClient`` for
> an agent key) instead of a single class, and `/v1/me` returns a user
> principal instead of an agent identity. See
> [Migration from 0.1.0](#migration-from-010) below.

## Install

Pin to a release tag — do **not** install from `main`. Replace `vX.Y.Z`
with a tag from the [tags page](https://github.com/xorbitsai/xagent-sdk/tags):

```bash
pip install "xagent-sdk @ git+https://github.com/xorbitsai/xagent-sdk@vX.Y.Z#subdirectory=python"
```

The Python client lives under [`python/`](.) in the
[`xagent-sdk`](https://github.com/xorbitsai/xagent-sdk) monorepo; the
`#subdirectory=python` fragment tells pip where to find `pyproject.toml`.

Python 3.11+ required.

Set credentials via environment (recommended) or pass them to the
constructors:

```bash
# personal key — for UserClient (identity, templates, agents, skills, MCP connectors, models, client applications on Xagent Cloud, and tasks on any agent you can see)
export XAGENT_PERSONAL_KEY="xag_personal_..."

# runtime key — for AgentClient (chat tasks against a specific agent)
export XAGENT_API_KEY="xag_..."

# shared base URL
export XAGENT_BASE_URL="https://your-xagent.example"
```

The two env vars are intentionally distinct so you can hold both keys
in the same process without one overriding the other.

## Migration from 0.1.0

0.2.0 is a breaking release. Two changes affect existing 0.1.0 code:

1. **`XAgentClient` was renamed to `AgentClient`.** The class is
   identical otherwise — only the name and import path changed.
2. **`client.me()` no longer exists on `AgentClient`.** Identity moved
   to `UserClient.me()` and the response shape changed too
   (`UserPrincipal` with `user_id` / `username` / `email` /
   `principal_type` / `key_prefix`, replacing `MeResponse` with
   `agent_id` / `agent_name`). Listing your agents now goes through
   `UserClient.agents.list()` instead.

Minimal 0.1.0 → 0.2.0 sed pass (assuming your code already had
``XAGENT_API_KEY`` set):

```bash
# Rename the runtime client wherever it appears.
sed -i '' 's/XAgentClient/AgentClient/g' your_app.py

# Delete imports of the removed MeResponse class; if you used the
# value, you will need to migrate to UserClient.me() returning
# UserPrincipal (see Example 1).
sed -i '' '/MeResponse/d' your_app.py
```

Importing the old names from 0.2.0 raises `ImportError` immediately
(not a runtime ``AttributeError`` halfway through), so missed
callsites are surfaced at startup.

## Quick start

The happy path is two steps: use a personal key to mint or
look up an agent, then use that agent's runtime key to run tasks
against it.

```python
from xagent_sdk import AgentClient, UserClient

# Step 1: management — pick a template and create an agent. The
# response carries a one-time runtime key.
with UserClient() as user:                                    # reads env vars
    new_agent = user.agents.create_from_template(
        "support-ai-chatbot-agent",
        overrides={"name": "HR Leave Assistant"},
    )

runtime_key = new_agent.runtime_full_key                       # store in a vault
agent_id = new_agent.agent_id

# Step 2: runtime — call the agent.
with AgentClient(api_key=runtime_key) as agent:
    result = agent.tasks.run(
        agent_id=agent_id,
        message="How much sick leave do I have left?",
    )
    print(result.output)
```

The runtime key is the **only** thing the SDK exposes a copy of; the
backend stores a bcrypt hash and cannot return the secret again.
Persist it to a secret manager before discarding the
`AgentCreateResult`.

## Concepts

- **User**: a human (identified by personal key) who owns agents
  inside their workspace. ``UserClient.me()`` returns this user as a
  ``UserPrincipal``.
- **Personal key**: ``xag_personal_<prefix>_<secret>`` — the user's
  long-lived credential, held by ``UserClient``. Authorizes ``/v1/me``,
  ``/v1/templates*``, ``/v1/agents*``, ``/v1/skills*``,
  ``/v1/mcp-servers*``, ``/v1/models``, the ``/v1/chat/tasks*`` task
  endpoints (``user.tasks``) and, on Xagent Cloud only,
  ``/v1/client-applications*``. A task started
  this way runs as you, not as the agent's owner, and every personal key
  of yours sees the tasks any of them created, until the task's agent is
  deleted.
- **Client application**: an external access identity that a team
  administrator creates in the web app; it has a ``client_id``. Once an
  agent is granted to it, the customer's own system can call that agent
  through the application. ``UserClient.client_applications`` reads the
  team's applications, changes their name, description and quota, and
  manages those grants (Xagent Cloud only).
- **Agent**: a server-side template instance (system prompt + tools +
  model config). Created via ``UserClient.agents.create()`` or
  ``UserClient.agents.create_from_template()``.
- **Agent runtime key**: ``xag_<prefix>_<secret>`` — belongs to one
  agent, which can hold several at once; authorizes only
  ``/v1/chat/tasks*``. Returned once by ``agents.create*`` (when
  ``generate_runtime_key=True``), by ``agents.rotate_key()`` (which revokes
  the agent's other keys) or by ``agents.add_key()`` (which leaves them
  working).
- **Template**: a server-managed preset (Content Generator, Analyzer,
  Q&A, Assistant, ...). Returned by ``UserClient.templates.list()``;
  the per-template detail (``TemplateDetail.agent_config``) is the
  merge target for ``create_from_template`` overrides.
- **Task**: one conversation session against an agent. Created with
  the first user message; subsequent turns *append* to the same task.
- **Step**: one entry on the agent's public timeline. Four types —
  ``message``, ``thinking``, ``tool_call``, ``agent_delegation``.

## Examples

### 1. Identity probe

```python
from xagent_sdk import UserClient

with UserClient() as user:
    me = user.me()
    print(f"user_id={me.user_id} username={me.username} email={me.email}")
```

Each call hits the backend; cache the value locally if you need it
more than once.

### 2. Pick a template, mint an agent, run it

```python
from xagent_sdk import AgentClient, UserClient

with UserClient() as user:
    templates = user.templates.list()
    print([t.template_id for t in templates])
    # template ids are backend-defined, e.g.
    # ['support-ai-chatbot-agent', 'sales-inbound-agent', ...]

    detail = user.templates.get("support-ai-chatbot-agent")
    # detail.agent_config is the merge target the backend uses below

    created = user.agents.create_from_template(
        "support-ai-chatbot-agent",
        overrides={"name": "Policy Bot"},
    )
    print(created.agent_id, created.runtime_key_prefix)

with AgentClient(api_key=created.runtime_full_key) as agent:
    result = agent.tasks.run(
        agent_id=created.agent_id,
        message="Summarize today's PTO policy.",
    )
    print(result.output)
```

### 3. List existing agents

```python
with UserClient() as user:
    for agent in user.agents.list():
        print(agent.agent_id, agent.name, agent.status)
```

### 4. Rotate a runtime key

Use this when a runtime key was leaked, when scheduled rotation
fires, or when the SDK consumer has lost the value (the SDK never
caches the secret — only the backend has the hash).

```python
with UserClient() as user:
    rotated = user.agents.rotate_key(agent_id=42)
    print("save:", rotated.full_key)
    # Every previous runtime key is now revoked; any AgentClient still using one
    # will start raising InvalidAPIKey on its next request.
```

### 5. Replace a runtime key without downtime

`rotate_key()` revokes every key of the agent at once. To move your services
to a new key while the old one keeps working, add the new key, deploy it, then
revoke only the old one:

```python
from xagent_sdk import UserClient

with UserClient() as user:
    agent_id = 42
    old_prefix = "Ab12Cd"  # the key_prefix of the runtime key in use today

    # 1. Add a new key. Every existing key keeps working.
    new = user.agents.add_key(agent_id, label="prod-2026-12-03-a1b2")
    save_to_secret_manager(new.full_key)  # full_key is shown only once

    # 2. Deploy new.full_key to every service that calls this agent.

    # 3. Confirm the switch: the new key is used, the old one is not.
    for k in user.agents.list_keys(agent_id):
        print(k.key_id, k.label, k.key_prefix, k.last_used_at)

    # 4. Revoke only the old key.
    old = next(k for k in user.agents.list_keys(agent_id) if k.key_prefix == old_prefix)
    user.agents.revoke_key(agent_id, old.key_id)
```

Things to know:

- Do not call `rotate_key()` in this flow. It revokes all of the agent's
  keys, including the one you just added.
- Give each `add_key()` call, retries included, a label that no key of this
  agent has used, by you or anyone else (for example one that ends in a random
  suffix). If the call times out or raises `InternalError` (HTTP 500),
  `XAgentTransportError` or `MalformedResponse`, the key may still have been
  created, and the server can still be saving it after your connection ends.
  Wait a few seconds, list the keys and revoke any key that has the label of
  the failed call and whose `key_prefix` is not one you hold. Then retry with a
  new label, and after the retry succeeds check once more and revoke any key
  that has the label of a failed call and whose `key_prefix` is not one you
  hold.
- The server does not require labels to be unique. If the failed call had no
  label, or its label may be in use elsewhere, do not revoke by label: revoke a
  key only when you know that nobody holds its `key_prefix`.

### 6. Multi-turn task

```python
from xagent_sdk import AgentClient

with AgentClient() as agent:
    task = agent.tasks.create(
        agent_id=42, message="Reply with 'first'."
    )
    info = agent.tasks.wait(task.task_id)
    print(info.output)  # 'first'

    agent.tasks.append(
        task.task_id, agent_id=42, message="Now reply with 'second'."
    )
    info = agent.tasks.wait(task.task_id)
    print(info.output)  # 'second'
```

`append()` returns immediately with `status='pending'` when the server
queues the turn for its dispatcher, or `status='running'` when it runs
the turn in-process.

Until a queued turn starts, `get()` reports the task as `PENDING` with
`output`, `error` and `completed_at` set to `None`, even when the previous
turn had finished as `COMPLETED` or `FAILED`; once the turn starts it
reports `RUNNING`. A server older than v0.8.5 instead keeps reporting the
previous turn until the new one starts. With such a server, read
`completed_at` from `get()` before appending; once `get()` shows a
different value, the server is on the new turn and `wait()` returns its
result.

If you race two appends, the loser gets `TaskBusy` (409). Wait for the
winning turn to finish and send again; another caller can win the next
race too, so catch `TaskBusy` and retry after a pause:

```python
import time

from xagent_sdk import TaskBusy

for attempt in range(3):
    try:
        agent.tasks.append(task.task_id, agent_id=42, message="...")
        break
    except TaskBusy:
        if attempt == 2:
            raise
        agent.tasks.wait(task.task_id)
        time.sleep(1)
```

`append()` raises `InteractionResponseRequired` if the task is
`WAITING_FOR_USER` -- answer its pending question with `reply()`
instead (see [Example 7](#7-answer-a-pending-question) below).

### 7. Answer a pending question

An agent can pause a task mid-run to ask the caller something. `wait()`
and `run()` return with `status=WAITING_FOR_USER` when that happens;
read the question off `pending_interaction` and answer with `reply()`
(not `append()`):

```python
from xagent_sdk import AgentClient, TaskStatus

with AgentClient() as agent:
    result = agent.tasks.run(agent_id=42, message="Book me a flight")
    if result.status is TaskStatus.WAITING_FOR_USER:
        pending = result.info.pending_interaction
        if pending is not None:
            print(pending.question)          # "Where are you flying to?"
            print(pending.interactions)      # structured controls, or None
        # pending can still be None here: the task can pause in
        # WAITING_FOR_USER without ever recording a question turn.
        # reply() is valid either way.

        agent.tasks.reply(
            result.info.task_id, agent_id=42, message="To Tokyo, next Friday"
        )
        info = agent.tasks.wait(result.info.task_id)
```

`reply()` resumes the task's paused execution -- the same server-side
run continues rather than a new one starting, unlike `append()` -- so
the `run_id` on the `AppendResult` it returns is the run the task already
had, not a new one. Waiting with it as `expected_run_id` rules out another
run, not a new question from this run. It is also **not idempotent** -- the SDK
sends no request-level idempotency key, so a client-side timeout does
not tell you whether the answer was delivered. If a call raises
`XAgentTransportError` (network/timeout below the HTTP layer), call
`get()` first and only retry if `status` is still `WAITING_FOR_USER`.
The retry can still raise `TaskBusy` while the server is still handling
an earlier answer -- yours or another caller's. That does not mean your
answer was applied: the earlier one can still be rejected. Wait, call
`get()` again and repeat this check:

```python
from xagent_sdk import TaskBusy, XAgentTransportError

task_id = result.info.task_id
try:
    agent.tasks.reply(task_id, agent_id=42, message="To Tokyo, next Friday")
except XAgentTransportError:
    info = agent.tasks.get(task_id)
    if info.status is TaskStatus.WAITING_FOR_USER:
        try:
            agent.tasks.reply(task_id, agent_id=42, message="To Tokyo, next Friday")
        except TaskBusy:
            # an earlier answer is still being handled and may still be
            # rejected; check get() again later
            pass
```

Even that check is not a full guarantee: the first reply may have
already gone through, and the agent may have immediately asked a *new*
question -- which also shows up as `WAITING_FOR_USER`. If
`pending_interaction` is not `None`, comparing its `question` against
the one you just answered rules out most of these cases, but not a
follow-up question that happens to repeat the same text, and
`pending_interaction` can itself be `None` -- so "compare the question"
is a partial mitigation, not a guarantee.

### 8. Error handling

All SDK exceptions inherit from `XAgentError` and carry `code`,
`message`, `http_status`, `details`, `retry_after`, and `reason`.
Server-mapped codes:

| Exception | HTTP | Server code |
|---|---|---|
| `InvalidAPIKey` | 401 | `invalid_api_key` |
| `AgentNotFound` | 404 | `agent_not_found` -- also raised by `client_applications.grant()` for an agent that does not exist, belongs to another team or is not yours |
| `TaskNotFound` | 404 | `task_not_found` |
| `TemplateNotFound` | 404 | `template_not_found` |
| `APIKeyNotFound` | 404 | `api_key_not_found` -- raised by `agents.revoke_key()` when the agent has no runtime key with that id |
| `SkillNotFound` | 404 | `skill_not_found` -- raised by `skills.get()`, `skills.update()` and `skills.delete()` |
| `ConnectorNotFound` | 404 | `connector_not_found` -- raised by `mcp_servers` methods that take a `server_id` |
| `TransportNotSupported` | 400 | `transport_not_supported` -- raised by `mcp_servers.list_tools()` for a connector whose transport is not `streamable_http` or `sse`; also raised by `mcp_servers.create()` and `update()` when the `transport` they are given is not one of those, and by `update()` when the connector's stored transport is not |
| `ConnectorUnavailable` | 409 | `connector_unavailable` -- raised by `mcp_servers.list_tools()`; `details["reason"]` says why (`team_shared`, `disabled`, `unsupported`, `client_rejected`, `unknown`, or another lowercase reason string) |
| `McpOAuthAuthorizationFailed` | 409 | `mcp_oauth_authorization_failed` -- raised by `mcp_servers.list_tools()` when the connector's OAuth authorization is missing or no longer works; it can only be fixed in the web app; `details["reason"]` says what is wrong |
| `ConnectorNameConflict` | 409 | `connector_name_conflict` -- raised by `mcp_servers.create()` and `update()` when the name is already in use (names are unique across all users); `details["connector_id"]` is present only when the name is taken by one of your own connectors: after a timed-out `create()` it can be the connector that attempt made or one that existed before, so check it with `get()`, and after a rename in `update()` it is your *other* connector with that name |
| `ConnectorNotEditable` | 409 | `connector_not_editable` -- raised by `mcp_servers.update()`, `delete()` and `share()`; `details["reason"]` is `catalog` (an app connection from the catalog, changed only in the web app), `managed_elsewhere` (another account manages its OAuth connection), `authorized_by_others` (other accounts hold authorizations that changing `url`, `auth.issuer` or `auth.resource_metadata_url` would keep; make that change in the web app) or `unknown` |
| `ConnectorForbidden` | 403 | `connector_forbidden` -- raised by `mcp_servers.update()`, `delete()`, `set_enabled()`, `share()` and `unshare()`, and by `create()` when the server refuses you a new connector; `details["reason"]` is `team_shared` (you see the connector only through your team, so it is read-only) or `not_permitted` (for example deleting a team-owned connector without being a team administrator) |
| `ConnectorInUse` | 409 | `connector_in_use` -- the server may return it from `mcp_servers.unshare()` when a team agent names the connector; `details["reason"]` is `selected_by_team_agent` today, treat any other string the same way; `agents` holds the object entries of `details["agents"]` as the server sent them, each `{"id", "name"}` today (the SDK does not check their keys or types), and is empty when `details` is missing, or when the selection changed during the call, so retry; remove the connector from those agents (for example with `agents.replace_connectors()`) and retry; nothing was changed |
| `ConnectorWouldBeDeleted` | 409 | `connector_would_be_deleted` -- the server may return it from `mcp_servers.unshare()` when nothing else references the connector, so stopping the share would delete it; call again with `allow_delete=True` to delete it; nothing was changed |
| `ConnectorNotShared` | 400 | `connector_not_shared` -- raised by `agents.replace_connectors()` when the agent belongs to a team and the team cannot use the new selection; the team's deployment decides, and it checks the whole new list, so `details["connectors"]` (a list of `{"name", "reason"}`) can name connectors you did not send; `reason` is `not_shared`, `disabled` or `unresolved` today, treat any other string as `not_shared`; `name` can be an empty string; nothing was written |
| `ModelNotAssignable` | 400 | `model_not_assignable` -- raised by `agents.update()` when a model slot it changes cannot take the requested model; nothing is written; `details["models"]` lists each refused slot, in slot order, as `{"slot", "id", "reason"}` (`id` is the requested model's id), plus `owner_user_id` when `reason` is `owner_cannot_use`; `reason` is `unavailable`, `not_llm` or `owner_cannot_use` (treat any other string as `unavailable`), and a slot sent with the model it already stores is never listed |
| `AgentToolsUnconfigured` | 409 | `agent_tools_unconfigured` -- raised by `agents.replace_connectors()` when the agent uses the default tool set and has no selection of its own; choose its tools in the web app first; `get_connectors()` never raises it |
| `AgentForbidden` | 403 | `agent_forbidden` -- raised by `agents.update()` when you can manage the agent but the change needs a team admin, for example setting `visibility` to `admins` without being a team admin (a team member who is not a team admin cannot see an `admins` agent at all and gets `AgentNotFound` for it instead); `details["reason"]` is `team_admin_required` today, treat any other string as a refusal too; nothing is changed, and a request also refused for another reason raises that error instead |
| `ClientApplicationNotFound` | 404 | `client_application_not_found` -- raised by `client_applications.get()`, `update()`, `grant()`, `revoke_grant()`, `update_grant()` and the `client_applications.webhooks` methods when the application does not exist or belongs to another team, and by every write (including `webhooks` writes, but not `webhooks.list()` or `list_deliveries()`) when it is revoked |
| `ClientApplicationGrantNotFound` | 404 | `client_application_grant_not_found` -- raised by `client_applications.revoke_grant()` and `update_grant()` when the grant does not exist or belongs to another application, including one already removed |
| `ClientApplicationGrantExists` | 409 | `client_application_grant_exists` -- raised by `client_applications.grant()` when the agent is already granted to the application; after a timeout and a resend it can mean the first call succeeded |
| `ClientApplicationGrantOwnerMismatch` | 409 | `client_application_grant_owner_mismatch` -- raised by `client_applications.grant()` when the application already holds an agent with a different owner |
| `AgentNotPublished` | 409 | `agent_not_published` -- raised by `client_applications.grant()` for an agent that is not published; publish it in the web app first |
| `TeamAdminRequired` | 403 | `team_admin_required` -- raised by every `client_applications` method, including those of `client_applications.webhooks`, when the key holder is not a team administrator or is in no team; a platform administrator's key gets `InvalidAPIKey` instead |
| `WebhookNotFound` | 404 | `webhook_not_found` -- raised by the `client_applications.webhooks` methods that take a `webhook_id` when the subscription does not exist, belongs to another application or was already deleted |
| `WebhookDeliveryNotFound` | 404 | `webhook_delivery_not_found` -- raised by `client_applications.webhooks.retry_delivery()` when the delivery does not exist or belongs to another subscription |
| `WebhookStateConflict` | 409 | `webhook_state_conflict` -- the subscription or delivery is in a state that does not allow the call; `reason` (not `details["reason"]`) says which: `not_verified` (`webhooks.update(enabled=True)` before the first handshake passed), `no_pending_verification` (`verify()` or `resend_verification()` with no handshake waiting, including a repeat of a `verify()` that already worked), `verification_expired` or `verification_url_changed` (`verify()` needs a new handshake first), `subscription_disabled` (`retry_delivery()` or `retry_attention()` on a disabled subscription) or `delivery_not_retryable` (`retry_delivery()` on a delivery that does not need attention, including a repeat of a call that already worked); treat any other string as an unknown reason |
| `ConnectorToolsUnavailable` | 502 | `connector_tools_unavailable` -- raised by `mcp_servers.list_tools()` when no tools were loaded; `details["reason"]` and `details["failures"]` (a list of `{"phase", "attempts"}`) say what failed |
| `TaskBusy` | 409 | `task_busy` |
| `TaskNotCancellable` | 409 | `task_not_cancellable` -- raised by `cancel()` when the task already ended without being cancelled, or another turn replaced the one the cancel was aimed at; do not retry |
| `SkillAlreadyExists` | 409 | `skill_already_exists` -- raised by `skills.create()` / `skills.upload()` |
| `InteractionResponseRequired` | 409 | `interaction_response_required` -- raised by `append()` on a `WAITING_FOR_USER` task; use `reply()` instead |
| `NoPendingInteraction` | 409 | `no_pending_interaction` -- raised by `reply()` when the task is not `WAITING_FOR_USER` |
| `InteractionNotResumable` | 409 | `interaction_not_resumable` -- raised by `reply()` when the task's execution state could not be restored; do not retry |
| `InvalidInput` | 400 / 413 / 422 | `invalid_input` |
| `RateLimited` | 429 | `rate_limited` -- also raised by `mcp_servers.list_tools()` when your account already has two listings in progress on that server process, or no free slot turns up in time, and by `client_applications.webhooks.create()`, `update()` (when the address changes) and `resend_verification()` when too many handshakes were sent for the application or the team; `retry_after` is the suggested wait in seconds |
| `InternalError` | 500 | `internal_error` |
| `TemporarilyUnavailable` | 503 | `temporarily_unavailable` -- raised by `reply()` on a transient read failure; safe to retry. `mcp_servers.unshare()` also raises it when your team changed during the call; nothing was written, so retry it. `client_applications.webhooks.create()`, `update()` (when the address changes) and `resend_verification()` also raise it when the platform is busy sending handshakes, with `retry_after` |

A 404 without the V1 error envelope (the framework's own
`{"detail": "Not Found"}`) surfaces as `InternalError` with
`http_status=404` and the raw body as `message`. Names that cannot
address a skill are rejected locally with `ValueError` before any
request, so this 404 means the server has no such route -- typically a
server older than this SDK. It is distinguishable from `SkillNotFound`
by exception type.

`details` is the `details` object of the server's error response, as
sent, or `None` when there is none. Its keys depend on the code and may
grow between server versions, and it can be `{}`, which is not the same
as `None`. For example, when `reply()` fails because the server did not
take the answer, `details["accepted"]` is `False`; when the server took
it but could not tell the outcome (`InternalError`, code
`reply_outcome_unknown`), it is `True`:

```python
from xagent_sdk import InternalError, TaskBusy

try:
    user.tasks.reply(task_id, agent_id=agent_id, message="Yes, go ahead")
except TaskBusy as e:
    if e.details and e.details.get("accepted") is False:
        ...  # the server did not take this reply; it is safe to send it again
    else:
        ...  # the task is busy; try again later
except InternalError as e:
    if e.details and e.details.get("accepted") is True:
        ...  # the reply was taken; read the task instead of sending it again
```

`retry_after` is the number of seconds the server's `Retry-After` header
asks you to wait, when the error came with the V1 envelope and the header
is a whole number of seconds; otherwise it is `None`. `0` means you can
retry at once, so test it with `is not None`, not by truthiness. Dates
and other header forms are not read.

`reason` is `error.reason` in the error envelope, next to `code` and
`message`. A code that covers several states may send it to say which one; it
is `None` when there is none or it is not a string. The values this SDK knows
are listed with `WebhookStateConflict` in the table above; treat any other
value as unknown. It is not `details["reason"]`: some codes, such as the
connector errors, put a reason inside `details` instead. The two come from
different places in the response and the SDK does not copy one into the other.

SDK-coined codes:

| Exception | Cause |
|---|---|
| `XAgentTransportError` | network / DNS / TLS error below the HTTP layer, or an `events()` stream whose last frame was not a closing frame |
| `MalformedResponse` | HTTP succeeded but the body did not match the shape the SDK needs; `events()` also raises it when the stream endpoint answers 200 with a content type other than `text/event-stream` or a declared charset other than UTF-8, or with a status that is neither an error nor 200 (a redirect or a 204) -- the latter carrying that status on `http_status`; `create()`/`append()`/`reply()` raise it when the 202 body does not validate, after the server accepted the write, so do not resend it blindly: a retried `create()` starts a second task, and a retried `append()`/`reply()` can send the message twice; every method that decodes JSON -- `me()`, `agents.*`, `templates.*`, `tasks.create()`/`append()`/`reply()`/`get()`/`steps()` and the `WorkspaceClient` methods -- raises it when the status is not the endpoint's success status (200, or 202 for `create()`/`append()`/`reply()`), for example a redirect or a 204, carrying that status on `http_status`, and when that body is not JSON; the `skills.*` methods raise it when the status is not 200 (a redirect or a 204 -- carrying that status on `http_status`), when a 200 body is not JSON, or when its shape is wrong -- `skills.list()` never turns a wrong body into an empty list -- and `skills.create()`/`skills.upload()`/`skills.update()` can be retried safely after it; `agents.get_skills()` and `agents.replace_skills()` raise it in the same three cases -- `get_skills()` never turns a wrong body into an empty list -- and after it on `replace_skills()` call `get_skills()` to check what the server stored; `agents.get_connectors()` and `agents.replace_connectors()` raise it in the same three cases -- `get_connectors()` never turns a wrong body into an empty selection -- and after it on `replace_connectors()` the replacement may already have been applied, and calling it again declares the same selection once more (nothing is written if nobody changed the agent in the meantime; a change someone else made in the meantime is overwritten); `agents.get()` and `models.list()` raise it in the same three cases -- `agents.get()` never turns a wrong body into an empty agent, and `models.list()` never turns one into an empty list; `agents.list_assignable_models()` raises it in the same three cases and for an entry whose `owner_can_use` is missing or cannot be read as a bool, never turning a wrong body into an empty list, and `agents.update()`, `agents.publish()` and `agents.unpublish()` raise it in those cases too, after the server may already have applied the change (repeating the call is safe, or call `agents.get()` to see what is stored); `agents.add_key()` raises it when the body is not a key with a non-empty `full_key`, after the server may already have created the key, so do not resend it blindly: list the keys with `agents.list_keys()` first; `mcp_servers.list()`, `mcp_servers.get()` and `mcp_servers.list_tools()` raise it in the same three cases -- `mcp_servers.list()` never turns a wrong body into an empty list -- and `mcp_servers.create()`, `update()`, `delete()`, `set_enabled()`, `share()` and `unshare()` raise it in those cases too, after the server may already have applied the write: `update()`, `set_enabled()` and `share()` can be repeated safely, a repeated `unshare()` with the same arguments returns `connector_deleted=False` or raises `ConnectorNotFound` once the first call went through (both mean it is done), a repeated `delete()` raises `ConnectorNotFound` (or `ConnectorForbidden` while your team still shares the connector), and a repeated `create()` raises `ConnectorNameConflict`; `client_applications.list()` and `get()` raise it in the same three cases -- `list()` never turns a wrong body into an empty list -- and `update()`, `grant()` and `update_grant()` raise it in those cases too, after the server may already have applied the write: `update()` and `update_grant()` can be repeated safely, and after `grant()` call `get()` first because a repeated `grant()` raises `ClientApplicationGrantExists`; `revoke_grant()` raises it when the status is not 204, carrying that status on `http_status`; `client_applications.webhooks.list()` and `list_deliveries()` raise it in the same three cases and never turn a wrong body into an empty list, `retry_delivery()` and `retry_attention()` raise it in those cases too, after the retry may already have been queued (a repeated `retry_attention()` queues only the deliveries in `NEEDS_ATTENTION` at that moment, a repeated `retry_delivery()` raises `WebhookStateConflict` with `reason == "delivery_not_retryable"`), and `webhooks.delete()` raises it when the status is not 204, carrying that status on `http_status`; `webhooks.create()`, `update()`, `verify()` and `resend_verification()` raise it in the same three cases too, after the server may already have applied the call: after `create()` call `list()` before sending it again (a repeat creates another subscription), `update()` can be repeated safely, after `verify()` call `list()` to see the state, and `resend_verification()` may already have sent a handshake that voids the previous challenge; `TaskInfo.parsed()` raises it when the structured result fields break the server's contract (a `ready` status without an object, or another status without a reason) |
| `RunMismatch` | `wait()` / `run()` with an expected run: the snapshot about to be returned shows another run or no run (code `run_mismatch`); `TaskInfo.parsed(expected_run_id=...)` and `RunResult.parsed()` for the same reason; a subclass of `StructuredOutputError` |
| `UnsupportedFeature` | `create()` / `append()` / `run()` with a `response_format`: `GET /v1/features` answered 404 or does not list `structured_output` (raised before the write, `task_id=None`), or the write's response did not echo the format back (`task_id` is the accepted task) |
| `UnsupportedSchema` | a `response_format` refused before any request: it breaks a server rule checked locally (`rule`, `path` and `message` as the server reports them); a Pydantic model that cannot be converted raises its subclass `UnsupportedModel` |
| `UnsupportedModel` | a Pydantic model that cannot be converted into the schema subset, passed as `response_format` (raised before any request) or to `parsed(model)`; a subclass of `UnsupportedSchema` whose `rule` is always `"model"` (not a server rule id) and whose `path` is the position the `message` names, such as `/properties/data` |
| `StructuredOutputError` | `parsed()` could not return a structured result: `code` is the server's reason code with its `message`, `missing_fields`, `unexpressible_fields` and `partial_output`, or `client_validation_failed` (the ready result does not validate with the model passed to `parsed(model)`), or `no_structured_output`; a run that does not match raises its subclass `RunMismatch` (code `run_mismatch`, also raised by `wait()` / `run()`), so `except StructuredOutputError` catches both |
| `TaskTimeout` | `wait()` / `run()` deadline elapsed, or `events()`'s own `timeout` budget -- which covers every read the stream still owes, including time spent between frames, and hands over to a bounded post-close drain once a closing frame has arrived, which ends the stream cleanly rather than raising -- ran out first |

The SDK does **not** retry automatically. Wrap calls with your own
policy (e.g., [tenacity](https://tenacity.readthedocs.io/)) if you
want retry on transport errors or `TaskBusy`.

### 9. Stream task events

`events()` delivers each frame as it arrives instead of waiting for the
task to finish. `closed_by` tells you which frame ended the stream:

```python
from xagent_sdk import AgentClient

with AgentClient() as agent:
    task = agent.tasks.create(agent_id=42, message="Summarize the doc.")
    with agent.tasks.events(task.task_id) as stream:
        for ev in stream:
            print(ev.event, ev.data)
    print(stream.closed_by)  # 'task.completed' on a clean finish
```

This is the minimal shape only -- reconnecting after a dropped
connection and reconciling against `steps()` is its own recipe, covered
in a later change.

### 10. Run any agent you can see with a personal key

```python
from xagent_sdk import UserClient

with UserClient() as user:                    # reads XAGENT_PERSONAL_KEY / XAGENT_BASE_URL
    agents = user.agents.list()
    if not agents:
        raise SystemExit("no agent visible to this key")
    result = user.tasks.run(agent_id=agents[0].agent_id, message="Say hi")
    print(result.output)
```

### 11. Manage your skills

A skill is a SKILL.md document that tells an agent how to do one kind of
work. `user.skills` manages your own personal skills; the server checks
the name and the SKILL.md content.

```python
from xagent_sdk import SkillNotFound, UserClient

SKILL_MD = """\
---
name: weekly-report
description: Drafts the weekly status report from the team's notes.
when_to_use: When the user asks for a weekly report or status update.
---

# Weekly report

Group the notes under Done, In progress and Blocked.
"""

with UserClient() as user:
    created = user.skills.create(name="weekly-report", skill_md=SKILL_MD)
    print(created.name, created.source)  # weekly-report personal

    detail = user.skills.get("weekly-report")
    print(detail.description)
    print(detail.files)  # relative paths, e.g. ['SKILL.md']

    # update() replaces the whole SKILL.md.
    user.skills.update(
        "weekly-report", skill_md=SKILL_MD + "\nKeep each item to one line.\n"
    )

    for skill in user.skills.list():  # your own skills come first
        print(skill.name, skill.source)

    user.skills.delete("weekly-report")  # returns None
    try:
        user.skills.delete("weekly-report")
    except SkillNotFound:
        print("already gone")
```

Calling `create()` again with the same name and the same content returns
200 again, so it is safe to retry after a timeout; the same name with
different content raises `SkillAlreadyExists`. `skills.get()` also finds
skills you do not own, such as built-in ones, and reports where they come
from in `source`.

To create a skill from a file instead, pass its bytes to `upload()`. Only
`.zip` and `.md` files are accepted, and the file name decides which:

```python
from pathlib import Path

from xagent_sdk import UserClient

with UserClient() as user:
    uploaded = user.skills.upload(
        filename="my-skill.zip",
        content=Path("my-skill.zip").read_bytes(),
        name="my-skill",
    )
    print(uploaded.name, uploaded.source)  # my-skill personal
```

`filename` can also be a full path or a `Path`. Only its last part is sent, and
both `/` and `\` separate the parts on every platform, so your directories do
not reach the server. A `filename` with no last part (empty, or ending in a
separator such as `dir/`) raises `ValueError` before any request.

Repeating the same upload returns 200 again. The same name with different
content, or a name that was created with `create()`, raises
`SkillAlreadyExists`. The server accepts at most 50 MiB, for the upload and for
its unpacked contents (a deployment can lower this); over the limit raises
`InvalidInput` with `http_status=413`. A proxy in front of the server can set a
lower limit. If it answers with the V1 error envelope and code `invalid_input`,
that is also `InvalidInput` with `http_status=413`; if it sends its own error
page instead, it is `InternalError` with `http_status=413`. The SKILL.md text,
in a `.md` upload or inside a `.zip`, has a further limit of 200000 characters;
over it raises `InvalidInput` with `http_status=400`.

### 12. Choose which skills an agent uses

An agent stores a list of skill names. `replace_skills()` replaces the whole
list, so read it first and send it back with your change:

```python
from xagent_sdk import UserClient

AGENT_ID = 42

with UserClient() as user:
    names = user.agents.get_skills(AGENT_ID)
    if "weekly-report" not in names:
        names.append("weekly-report")
    result = user.agents.replace_skills(AGENT_ID, names)
    print(result.skills)
    print(result.unresolved_for_caller)  # added names you cannot see
```

There is no conflict detection: of two concurrent replacements the later one
wins. A name in `unresolved_for_caller` is stored anyway, because a task loads
the skills of the user who runs it. New tasks use the new list at once; an
existing task can keep using the previous list for a while.

### 13. Structured output

Ask for the answer as JSON that follows a schema, and read it back as a
Pydantic model:

```python
from pydantic import BaseModel, Field

from xagent_sdk import AgentClient, StructuredOutputError


class Line(BaseModel):
    description: str
    amount: float


class Invoice(BaseModel):
    number: str
    total: float = Field(ge=0)
    currency: str = "USD"
    lines: list[Line]


with AgentClient() as agent:
    try:
        result = agent.tasks.run(
            agent_id=42,
            message="Extract the invoice: INV-001, two lines ...",
            response_format=Invoice,
        )
        invoice = result.parsed()  # an Invoice
    except StructuredOutputError as exc:
        print(exc.code, exc.message, exc.missing_fields, exc.unexpressible_fields)
```

`run()` keeps the model it was given as `RunResult.model`, so
`result.parsed()` returns an `Invoice` (`result` is a `RunResult[Invoice]`
to a type checker); `result.parsed(OtherModel)` validates the result as
another model instead. With a `dict` format, `parsed()` returns a dict.

`response_format` also takes a JSON object (a `dict`) you write yourself:
`{"type": "json_schema", "json_schema": {"name": "Invoice", "schema": {...}}}`
(`json_schema` may also carry `description` and `"strict": true`), or
`{"type": "text"}` to ask for no structured result. On `append()` it changes
the format for this and later turns; `None` keeps the task's format.

Once the task is `COMPLETED`, `TaskInfo` (and `RunResult`) carry three
fields: `structured_output_status` is `"ready"`, `"incomplete"` or `"failed"`
(`StructuredOutputStatus`); `structured_output` is the result when ready;
`structured_output_reason` (`StructuredOutputReason`) says why not otherwise,
with `code` (`StructuredOutputReasonCode`), `message`, and up to 20 JSON
Pointers in `missing_fields` (values the answer did not state) and
`unexpressible_fields` (values it stated in a form the schema cannot hold).
The three fields are `None` while the task runs, when it has no format, and on
a server that predates them. Without `accept_partial`, `structured_output` is
`None` unless the status is `"ready"`. `parsed()` returns the result as a dict (a copy), or
validated as the model you pass (on a `RunResult`, by default the model
`run()` was given), and raises `StructuredOutputError` otherwise:
with the server's reason code, or with one of the codes only the SDK raises --
`client_validation_failed` (the model does not validate the ready result) and
`no_structured_output` (the snapshot has no `structured_output_status`). On a
ready result, a model that cannot be converted raises `UnsupportedModel`
instead, as it does from `run()`. The run is compared first:
`TaskInfo.parsed(expected_run_id=...)` with the run you pass, and
`RunResult.parsed()` with the run `run()` started. A snapshot of another
run or of no run raises `RunMismatch` (code `run_mismatch`), a subclass of
`StructuredOutputError`, so the `except StructuredOutputError` above
catches it too.

#### Partial results

By default an `incomplete` result gives you nothing but the reason. Pass
`accept_partial=True` to `create()`, `append()` or `run()`, together with a
`response_format` of type `json_schema` (a `dict` or a Pydantic model), to
also get what the server could extract:

```python
from pydantic import BaseModel

from xagent_sdk import AgentClient, StructuredOutputError


class Entry(BaseModel):
    key: str
    level: str


class Review(BaseModel):
    summary: str
    items: list[Entry]


with AgentClient() as agent:
    result = agent.tasks.run(
        agent_id=42,
        message="Review every entry in the attached list ...",
        response_format=Review,
        accept_partial=True,
    )
    try:
        review = result.parsed()
    except StructuredOutputError as exc:
        if exc.partial_output is not None:
            print(exc.code, exc.partial_output)  # values, `None` at each gap
```

- `accept_partial` is `None` (leave the request as it is), `True` (write
  `"accept_partial": true` into the format) or `False` (write nothing, the
  server treats an absent key as false). A value that is neither `None` nor a
  `bool` raises `TypeError`. A `bool` with no `response_format`, with
  `{"type": "text"}`, or contradicting an `accept_partial` key you wrote into
  the dict yourself raises `ValueError`; all of these are raised before any
  request.
- When `structured_output_status` is `"incomplete"`, `structured_output` holds
  the extracted values with `None` where a value is missing or cannot be
  written. It is still `None` when nothing could be kept, so check it first.
  `parsed()` keeps raising `StructuredOutputError` for such a task; its
  `partial_output` is a copy of those values (`None` in every other case).
- The status and reason `code` do not depend on the switch. What changes is
  that a run the agent rated partial or blocked is extracted too: it reads
  `incomplete` with `agent_partial` or `agent_blocked`, and its reason may then
  carry `missing_fields` and `unexpressible_fields` as well. The server runs
  one more extraction for each such run.
- A `None` at a position the schema does not allow to be `None` is always a
  gap. A `None` at a position that allows it may mean the answer did not state
  the value, or stated one that cannot be written. The two lists name at most
  20 positions each and may be incomplete; how to treat these values is up to
  you. The server does not check the quality of the values either.
- `completion_outcome` on `TaskInfo` and `RunResult` is how the agent rated
  the run: `"completed"`, `"partial"` or `"blocked"`. It is `None` when the
  task's format does not set `accept_partial` (the server then omits the key),
  or when the run is not completed or recorded no rating; a missing key and a
  null both read as `None`. Whether the result is complete is told by
  `structured_output_status`, not by this field.
- `append()` with a `response_format` replaces the stored format as a whole,
  including `accept_partial`: send `accept_partial` again to keep it. The
  response does not echo the switch and the SDK sends no warning when it is
  dropped. `run()` only calls `create()`, so its `accept_partial` is passed to
  `create()` unchanged.
- A server that predates the switch answers `InvalidInput` (422) when you
  send it.

Before the request, the SDK checks the format:

- The value is turned into the JSON that will be sent and checked against the
  server's schema rules that do not depend on its size. A value that breaks
  one raises `UnsupportedSchema` before any request; `rule`, `path` and
  `message` are what the server would report (for example
  `S3 at /properties/a/minLength: ...`). The size limits are checked by the
  server, which answers `InvalidInput` (422). A value JSON cannot encode
  raises `TypeError` or `ValueError` before any request when writing the
  value out fails. A NaN, an infinity or a lone surrogate in a position the
  local check does not cover raises `ValueError` after the
  `GET /v1/features` check, when the task request body is encoded, with
  httpx 0.28 or later; older httpx versions send it and the server answers
  `InvalidInput` (422).
- The first call with a `response_format` on a `tasks` namespace asks
  `GET /v1/features` whether the server and key support structured output.
  A server without that endpoint (404), or a key that cannot set a format,
  raises `UnsupportedFeature` before the task is created. Any other failure of
  that call is raised as it is, and asked again next time.
- The response to the write must echo the format back. If it does not, the
  request was accepted but the format may not be in force:
  `UnsupportedFeature.task_id` names the task.

A Pydantic model is converted into the schema subset the server supports:

- Every object lists all its fields as required and allows no other keys.
  `Optional[X]` stays nullable.
- A field with a default value (`note: str = ""`, `tags: list[str] =
  Field(default_factory=list)`, `options: Options = Options()`) becomes
  nullable. The raw `structured_output` holds `null` there when the answer
  did not state it; `parsed(Model)` removes those nulls so Pydantic applies
  the default. `Optional[X] = <not None>`, or a field whose type alias already
  allows `None`, is already nullable, so it stays `None`.
- A nested model with a field `description` or `title` is copied into the
  schema in full at that place (the field's description replaces the
  model's), so a model used often this way makes the schema larger; the
  server limits the schema to 16 KiB.
- Constraints such as `format`, `min_length`, `ge` or `pattern` are written
  at the end of the description, for example ` Min length: 1.` or
  ` Pattern: "^\\d{3}$".` (the pattern as a JSON string). The server does not
  enforce them; `parsed(Model)` does, and raises `client_validation_failed`
  when the result breaks one.
- The format name is the class name with characters outside `A-Za-z0-9_-`
  replaced by `_` (`Page[Item]` becomes `Page_Item_`).
- `dict[str, X]`, `Any`, fixed-length tuples such as `tuple[int, str]` (a
  `tuple[int, ...]` is sent as an array), unions of several non-null types
  (including discriminated unions), recursive models, `Decimal`, `Literal`s
  that mix value types, constraint values that cannot be written (such as a
  `format` outside `a-z0-9-`) and constraints that make a description longer
  than the 1024 characters the server accepts raise `UnsupportedModel`, a
  subclass of `UnsupportedSchema`, naming the position and the reason:
  `create()`, `append()` and `run()` before any request, and `parsed(Model)`.
  An error Pydantic raises while generating the model's JSON schema (for
  example for a `Callable` field) propagates unchanged.

To wait for the turn you started rather than whatever the task shows next,
pass its `run_id`:

```python
turn = agent.tasks.append(task_id, agent_id=42, message="...", response_format=Invoice)
info = agent.tasks.wait(task_id, expected_run_id=turn.run_id)
invoice = info.parsed(Invoice, expected_run_id=turn.run_id)
```

`wait()` raises `RunMismatch` (code `run_mismatch`), a subclass of
`StructuredOutputError`, instead of returning a snapshot (terminal or
`WAITING_FOR_USER`) of another run, so a question asked by a turn someone
else appended does not reach you. `run()` does this for you with the run it
started, and `RunResult.parsed()` checks it again. The error carries
`task_id`, `expected_run_id` and `actual_run_id`; call `get(task_id)` to see
what the task shows. Besides another caller's turn, it is raised when:

- the server refused to start your turn: the task still shows the previous
  run's result, or, for a new task, `FAILED` with no `run_id`. If that
  previous run had no format and the new turn set one, the task reports
  `incomplete` with `not_produced` until a turn with the format finishes;
- the server is older than v0.8.5 and your appended turn is still queued:
  `get()` shows the previous turn until it starts (see
  [Example 6](#6-multi-turn-task)), so
  `wait(expected_run_id=turn.run_id)` raises at once. With such a server,
  wait until `completed_at` changes before calling it.

Known limitations:

- The SDK checks the structure of a schema and its characters (NUL, lone
  surrogates, NaN, Infinity) locally; a schema that is too large or too deep
  is refused by the server with `InvalidInput` (422).
- If a turn appended to a `PAUSED` task is refused before it starts, the task
  stays `PAUSED` and `wait()` runs until `TaskTimeout` rather than raising
  `run_mismatch`.
- A `reply()` keeps its run, so `wait(expected_run_id=...)` with the run it
  returns cannot tell the question you answered from a new question that
  run asks next; compare `pending_interaction.question`
  (see [Example 7](#7-answer-a-pending-question)).
- Constraint keywords are hints to the model, not checks: only
  `parsed(Model)` enforces them.
- The result never holds a blank string (`""`, `" "`): a blank answer reads as
  not stated. Use a nullable field, or a field with a default value and
  `parsed(Model)`, when you need an empty string.
- A nullable object whose fields are all nullable or fixed to one value is
  always `null` when none of them is stated, so it cannot say "this exists
  but has no details"; add a boolean field for that. A list of such objects
  is likewise read as not stated.
- Whether the answer stated a value, which allowed value it meant, and
  whether it could be written in the required form are decided by the model
  that extracts the result. A misreading can give a `ready` result with a
  missing or wrong value; check results that matter.
- Calling an older server over plain HTTP, the `response_format` field is
  ignored silently. This SDK detects that through `GET /v1/features` and the
  echoed fields, as described above.

### 14. Manage your MCP connectors

An MCP connector gives agents the tools of an external MCP server. With a
personal key you can read the connectors you can see (your own, switched on
or off, and the ones your team shares with you), list the tools of one, and
create, change, switch on or off and delete your own. On a deployment that
supports team sharing you can also share a connector with your team and
stop sharing it with `share()` and `unshare()`; see the `UserClient` API
reference below.

```python
import time

from xagent_sdk import (
    ConnectorNameConflict,
    ConnectorNotFound,
    ConnectorUnavailable,
    RateLimited,
    UserClient,
    XAgentTransportError,
)

with UserClient() as user:
    for server in user.mcp_servers.list():
        print(server.id, server.name, server.transport, server.access, server.enabled)

    try:
        server = user.mcp_servers.get(42)
    except ConnectorNotFound:
        print("no connector 42 that you can see")
    else:
        if server.authorization is not None:
            print("OAuth:", server.authorization.status)

    try:
        listing = user.mcp_servers.list_tools(42)
    except RateLimited as e:
        # Your account already has two listings in progress, or the
        # server's shared tool-listing slots stayed taken.
        if e.retry_after is not None:
            time.sleep(e.retry_after)
    except ConnectorUnavailable as e:
        print("cannot list its tools:", (e.details or {}).get("reason"))
    except XAgentTransportError:
        # The client gave up first; the server may still be working, so
        # wait before trying again.
        pass
    else:
        for tool in listing.tools:
            print(tool.mcp_name, "-", tool.description)
        if listing.failures:
            print("some tools may be missing:", listing.failures)

    # Create a connector. This is not idempotent: after a timeout, sending it
    # again raises ConnectorNameConflict if the first attempt went through.
    try:
        server = user.mcp_servers.create(
            name="my-tools",
            transport="streamable_http",
            url="https://mcp.example.com/mcp",
            headers={"X-Team": "blue"},
        )
    except ConnectorNameConflict as e:
        # connector_id is present only when the name is one of your own
        # connectors; read it with get() before relying on it.
        print("name taken:", (e.details or {}).get("connector_id"))
    else:
        # Change only what you pass. headers and auth are replaced as a
        # whole, so start from the value you read to change one entry.
        server = user.mcp_servers.update(
            server.id,
            description="Tools for the blue team",
            headers={**(server.headers or {}), "X-Trace": "1"},
        )
        # Switch it off and on again; list_tools() raises ConnectorUnavailable
        # (reason "disabled") while it is off.
        user.mcp_servers.set_enabled(server.id, False)
        user.mcp_servers.set_enabled(server.id, True)
        user.mcp_servers.delete(server.id)
```

`access` is `"own"` for a connector you are linked to and `"team"` for one
you only see through your team; a team connector is read-only for you, and
its `enabled` and `user_env` are `None`. `shared_with_team` says whether your team shares
the connector (always true when `access` is `"team"`); it is `None` when the
server does not send it. `update()` sends only the fields you
pass; `name`, `transport`, `url`, `description`, `headers`, `auth` and
`allow_delegated_authorization` cannot be `None` (to clear `description` pass
`""`), while `runtime_input_schema`, `runtime_bindings` and `signed_uploads`
are cleared with `None`. A header value or secret `auth` field of
`"********"` keeps the stored value. These secret values are masked:
header values, `env` and `user_env` values, and the `bearer_token`,
`api_key_value`, `client_secret` and `access_token` entries of `auth` read
`"********"` when set. Anything else, such as a secret written into `url`
or `runtime_bindings`, comes back as stored. Fields such as `transport`, `access`, `kind` and
`authorization.status` are plain strings; the server may add values.
OAuth authorization can only be completed in the xAgent web app.

`list_tools()` makes the server connect to the connector, so it can take much
longer than the other calls: a few seconds at most waiting for a free slot,
then up to the server's initialization timeout to start the connector -- over
60 seconds in the worst case with the default configuration, and without a
limit on a server configured with no timeout. By default it waits for at least 150 seconds; pass `timeout=` (seconds, greater
than 0) to change that for one call. If your client times out first the server
keeps loading the tools, keeps its slot and keeps counting the listing against
your account, so do not retry at once. Each account may have at most two
listings in progress per server process, across all of its keys and
connectors; a third one, or one that finds no free slot in time, gets
`RateLimited`, and `retry_after` is the suggested wait in seconds. A listing is never empty: a connector that yields no tools raises
`ConnectorToolsUnavailable`. Refer to a tool by `mcp_name`; `name` is the web
app's display name and can change.

### 15. Choose which connectors an agent uses

An agent stores the names of the connectors it uses, and whether it also
selects every MCP connector. `replace_connectors()` replaces the whole
selection, so read it first and send it back with your change. `all_connectors`
has no default: pass the value you read, unless you mean to change it.

```python
from xagent_sdk import AgentToolsUnconfigured, ConnectorNotShared, UserClient

AGENT_ID = 42

with UserClient() as user:
    current = user.agents.get_connectors(AGENT_ID)
    names = [*current.connectors]
    if "crm" not in names:
        names.append("crm")
    try:
        result = user.agents.replace_connectors(
            AGENT_ID, names, all_connectors=current.all_connectors
        )
    except AgentToolsUnconfigured:
        print("This agent uses the default tool set; choose its tools in the web app.")
    except ConnectorNotShared as e:
        print(e.details)  # {"connectors": [{"name": ..., "reason": ...}]}
    else:
        print(result.connectors)
        print(result.unresolved)  # names on the agent that you cannot see
```

A name you add must be one you can see; otherwise the call raises
`InvalidInput` (HTTP 400). Names already on the agent are kept even if you
cannot see them, and `unresolved` lists them. A name can also be a Custom API,
which `mcp_servers.list()` does not list; `all_connectors=True` selects every
MCP connector but not Custom APIs, which are selected only by name. For an
agent that belongs to a team, the team's deployment checks the whole new list,
so `ConnectorNotShared` can name connectors you did not send. Reading
`connectors=[]` with `all_connectors=True` can mean the agent uses the default
tool set, and then every write raises `AgentToolsUnconfigured`. There is no
conflict detection: of two concurrent replacements the later one wins. New
tasks use the new selection at once; an existing task can keep using the
previous one for a while.

### 16. Read an agent's configuration and list your models

`agents.get()` returns one agent's full configuration, and `models.list()`
returns the models you can use. The `id` of a model is what an agent's model
slot stores.

```python
from xagent_sdk import UserClient

AGENT_ID = 42

with UserClient() as user:
    agent = user.agents.get(AGENT_ID)
    print(agent.name, agent.status, agent.models)
    print(agent.unresolved_models)  # slots whose model you cannot use

    for model in user.models.list():
        print(model.id, model.model_id, model.category, model.owned_by_you)
```

`AgentDetail` uses the wire field names except for two: the wire `id` is
`agent_id`, and the wire `user_id` (the agent's owner, who is not necessarily
you) is `owner_user_id`.

| `AgentDetail` attribute | Wire field |
|---|---|
| `agent_id` | `id` |
| `owner_user_id` | `user_id` |
| every other attribute | the same name |

`models` is the agent's model settings as stored; an agent with none has `None`
or an empty object. It maps slots (`general`, `small_fast`, `visual`, `compact`) to model ids, but
a slot may be missing, a slot that is not set may hold `None`, `""`, `0` or
`False`, and other keys may appear, so read a slot with `models.get(slot)`
rather than `models[slot]`. Its values are returned as stored, even a value
that is not an integer id. `unresolved_models` lists the slots whose model you
cannot use: a task you start falls back to another model there. `team_id` is
`None` for a personal agent. Every field, including `team_id` and `models`, is
always present, even when its value is `None`, so a missing field, or one that
cannot be read as its declared type, raises `MalformedResponse`.

`ModelInfo` has the wire field names. Only a model whose `category` is `"llm"`
takes effect in an agent's model slot when a task runs.
`agents.create_from_template()` also accepts a model of another category in
`overrides["models"]`, and `agents.get()` then lists that slot in
`unresolved_models`. A model's `id` is specific to the deployment you call;
use `model_id` to find the same model in another one.
An empty list means you have no models. A body that is not an array of models
raises `MalformedResponse` and is never read as an empty list.

### 17. Change an agent's name, instructions, execution mode or models

`agents.update()` changes only the fields you pass. Read the agent, change one
model slot, then read the result to confirm. `agents.list_assignable_models()`
lists the models a slot can take: each has `owner_can_use`, and a slot can only
be changed to a model whose `owner_can_use` is `True`.

```python
from xagent_sdk import ModelNotAssignable, UserClient

AGENT_ID = 42
WANTED = "gpt-4o-mini"  # the model_id string of the model you want

with UserClient() as user:
    agent = user.agents.get(AGENT_ID)
    print(agent.models)

    # A model's integer id is specific to the deployment you call, so look it
    # up here by its model_id string.
    choices = user.agents.list_assignable_models(AGENT_ID)
    chosen = next(
        m for m in choices if m.model_id == WANTED and m.owner_can_use
    )

    try:
        updated = user.agents.update(AGENT_ID, models={"visual": chosen.id})
    except ModelNotAssignable as exc:
        for refused in (exc.details or {}).get("models", []):
            print(refused["slot"], refused["id"], refused["reason"])
        raise

    # Only the visual slot changed; the other slots keep their stored model.
    print(updated.models)
    print(updated.unresolved_models)  # slots that still fall back for you
```

To change the execution mode, pass it the same way:
`user.agents.update(AGENT_ID, execution_mode="think")`. Only the four
lowercase values `flash`, `balanced`, `think` and `auto` are accepted.

Pass only the arguments you want to change: `update(AGENT_ID, name="Billing")`
leaves the description, instructions and models alone, and `update(AGENT_ID)`
changes nothing and returns the current configuration. `name`, `description`
and `instructions` cannot be `None`; pass `""` to empty the last two. In
`models`, a slot set to an `int` takes that model, a slot set to `None` clears
it, and a slot you leave out keeps its model. Clearing a slot means a task uses
the model of the task itself or the default model, which can differ with whoever
starts it.

The `models` value of `agents.get()` cannot always be passed back as is. It is
`None` for an agent without models, which raises `TypeError` before any request.
A value saved in the web app can hold keys other than the four slots, or slot
values other than `None` or an integer from 1 to 2**31 - 1, and the server
refuses those with `InvalidInput` (HTTP 422). Pass only the slots you change.

A slot sent with the model it already stores is left as it is and is not
checked. Any other slot can only be changed to a model that
`list_assignable_models()` lists with `owner_can_use` set to `True`. Otherwise
the call raises `ModelNotAssignable` (HTTP 400) and nothing is changed;
`details["models"]` lists each refused slot as `{"slot", "id", "reason"}`, where
`id` is the requested model's id:

| `reason` | Meaning |
|---|---|
| `unavailable` | you cannot use the model: it does not exist, is switched off, or is not visible to you |
| `not_llm` | you can use it, but it is not an `llm` model |
| `owner_cannot_use` | you can use it, but the agent's owner cannot; the entry also has `owner_user_id` |

Treat any other `reason` string as `unavailable`. A request that the server
also refuses for its name or for a description or instructions that are too
long raises `InvalidInput` instead, and its model slots are not checked.

Of two concurrent updates the later one overwrites the earlier one's value for
the same field or slot; nothing detects the conflict. New tasks use the new
values at once. A task that is already running can keep using the previous
values for a while, and an ongoing workforce conversation that includes the
agent can be rejected with `workforce_config_changed` on its next turn after
`instructions` or `models` change (a preview conversation in the workforce
builder is not checked, and neither is a conversation that started before the
check). If the change was stored but you can no longer see the agent when the
server reads it again, the call raises `AgentNotFound` although the change took
effect.

A task resolves each slot as the user it runs as. If that user cannot use the
model, a task started on this agent falls back to a default model for that slot
without an error. When another agent calls this agent, such a `general` model
fails the call, and such a model in another slot is left unused. For a team
agent, prefer models shared with the team.

### 18. Publish or unpublish an agent

`agents.publish()` publishes an agent you can manage, as the web app does, and
`agents.unpublish()` takes it back. Both return the agent's configuration as an
`AgentDetail`, read again after the change is stored.

```python
from xagent_sdk import UserClient

AGENT_ID = 42

with UserClient() as user:
    agent = user.agents.publish(AGENT_ID)
    print(agent.status, agent.published_at)

    agent = user.agents.unpublish(AGENT_ID)
    print(agent.status, agent.published_at)
```

A published agent can be used through the public chat widget (when it is
enabled and the request's origin is allowed), the share link (when sharing is
on), A2A, by other agents that call it, and in workforces. Starting a task with
a runtime key or a personal key does not depend on this.

After `unpublish()`, the public chat widget, the share link, A2A, other agents
and workforces no longer take the agent into new work. Work they already
started is not stopped: a chat turn in progress finishes, and an agent or
workforce run that could call the agent when it started may still call it.
Starting a task with a runtime key or a personal key is not affected.

Both calls are safe to repeat. `publish()` on an agent that is already
published and `unpublish()` on one that is not return the agent as it is and
write nothing; `published_at` keeps its value. An archived agent is published
by `publish()`, and `unpublish()` returns it as it is. No request body is sent.
A `500` (`InternalError`), an `XAgentTransportError` or a `MalformedResponse`
can come after the change was stored; sending the request again is safe.
`AgentNotFound` can also mean you can no longer see the agent after the change,
although the change is stored.

### 19. Change an agent's suggested prompts, context fields, widget or visibility

`update()` also takes `suggested_prompts`, `prompt_context_fields`,
`widget_enabled`, `allowed_domains` and `visibility`. As with the other
arguments, only the ones you pass are sent. The three lists replace the whole
stored list, and `[]` clears one. For `suggested_prompts` and
`allowed_domains` the list `get()` returns can be passed back unchanged. A
`str`, `bytes` or `bytearray` value, or a single mapping, in place of any of
the three lists raises `TypeError` before any request, because it would
otherwise be split into characters, byte values or keys and sent as entries; so
does a `prompt_context_fields` entry that is not a mapping.

Running this example changes the agent you name: it stores the prompt, the
domain and the context field below, turns the widget on, and, if you are a team
admin, sets `visibility` to `"admins"`, which hides the agent from team members
who are not team admins. The prompt and the domain are added only when the
agent does not already have them, so running it again does not add them twice.

```python
from xagent_sdk import AgentForbidden, InvalidInput, UserClient

AGENT_ID = 42
PROMPT = "How do I reset my password?"
DOMAIN = "shop.example.com"

with UserClient() as user:
    agent = user.agents.get(AGENT_ID)

    prompts = list(agent.suggested_prompts)
    if PROMPT not in prompts:
        prompts.append(PROMPT)
    domains = list(agent.allowed_domains)
    if DOMAIN not in domains:
        domains.append(DOMAIN)

    updated = user.agents.update(
        AGENT_ID,
        suggested_prompts=prompts,
        allowed_domains=domains,
        # Replaces any fields already declared, so include the ones to keep.
        prompt_context_fields=[
            {
                "name": "customer_id",
                "max_length": 64,
                "description": "The customer's id.",
            }
        ],
        widget_enabled=True,
    )
    print(
        updated.suggested_prompts,
        updated.allowed_domains,
        updated.widget_enabled,
    )

    # Only a team admin can do this; afterwards team members who are not team
    # admins get AgentNotFound for this agent. Anyone else gets AgentForbidden,
    # and on a personal agent it raises InvalidInput.
    try:
        user.agents.update(AGENT_ID, visibility="admins")
    except AgentForbidden as exc:
        print("needs a team admin:", (exc.details or {}).get("reason"))
    except InvalidInput as exc:
        print("not a team agent:", exc)
```

The chat widget also needs the agent to be published (section 18): while it is
not, the widget refuses visitors whatever `widget_enabled` is. An empty
`allowed_domains` blocks embedding from any website but does not stop every way
of opening the widget; to stop it completely, set `widget_enabled=False` or
unpublish the agent. Removing a website from `allowed_domains` does not end a
session that website already started; `widget_enabled=False` does.

`visibility` is `"team"` (every team member can manage the agent) or `"admins"`
(only team admins). Setting it to `"admins"` without being a team admin raises
`AgentForbidden` (HTTP 403) and changes nothing. On a personal agent a
`visibility` that differs from the stored one raises `InvalidInput` (HTTP 400).
Once a team agent is `"admins"`, team members who are not team admins, its
creator included, cannot see it: they get `AgentNotFound` from `get()` and
`update()` for it, not `AgentForbidden`.

### 20. Manage client applications and their agent grants (Xagent Cloud)

A client application is an external access identity that a team administrator
creates in the web app. Granting an agent to it lets the customer's own system
call that agent. This needs the personal key of a team administrator.

```python
from xagent_sdk import (
    AgentNotPublished,
    ClientApplicationStatus,
    SessionProcessView,
    UserClient,
)

APP_ID = 7
AGENT_ID = 42

with UserClient() as user:
    for app in user.client_applications.list(status=ClientApplicationStatus.ACTIVE):
        print(app.id, app.name, app.client_id)

    app = user.client_applications.get(APP_ID)
    for grant in app.grants:
        print(grant.id, grant.target_id, grant.session_process_view)

    try:
        grant = user.client_applications.grant(APP_ID, AGENT_ID)
    except AgentNotPublished:
        print("Publish the agent in the web app, then grant it again.")
    else:
        grant = user.client_applications.update_grant(
            APP_ID,
            grant.id,
            session_file_uploads_enabled=True,
            session_process_view=SessionProcessView.COLLAPSED,
        )
        print(grant.session_file_uploads_enabled, grant.session_process_view)
```

This is available only on Xagent Cloud. A self-hosted server answers 404;
one that also serves the web app can answer 405 to the methods that write
instead. Neither answer has an error envelope, so both raise `InternalError`
with that status on `http_status`, not `ClientApplicationNotFound`. Only the
personal key of a team administrator works: a team member who is not an
administrator, or a holder in no team, gets `TeamAdminRequired`; a platform
administrator's key gets `InvalidAPIKey`.

`update_grant()` sends only the arguments you pass. None of them accepts
`None`, and calling it with no argument at all is refused with `InvalidInput`.
`user.client_applications.revoke_grant(APP_ID, grant.id)` removes a grant.

Creating an application, rotating its secret, revoking it, and changing its
policy or token refresh address can only be done in the web app.

### 21. Change a client application's name, description or quota (Xagent Cloud)

```python
from xagent_sdk import UserClient

APP_ID = 7

with UserClient() as user:
    app = user.client_applications.get(APP_ID)
    # quota_config is replaced as a whole: start from what is stored.
    quota = dict(app.quota_config)
    quota["agent_executions_per_month"] = 5000
    app = user.client_applications.update(
        APP_ID,
        description="Chat window on the help center",
        quota_config=quota,
    )
    print(app.name, app.description, app.quota_config)
```

`update()` sends only the arguments you pass. `quota_config` replaces the whole
object; send every key you want to keep. `{}` removes all sub-quotas. There is
no conflict detection: of two concurrent writers the later one wins, so a quota
change someone else makes between your `get()` and `update()` is overwritten.
A `quota_config` that is neither a mapping nor `None`, such as a list or a
string, raises `TypeError` before any request is sent. `description=None`
clears the description; `name` and `quota_config` do not accept `None`. The
policy and the token refresh address can only be changed in the web app. A
revoked application raises `ClientApplicationNotFound`.

### 22. Manage a client application's webhook subscriptions (Xagent Cloud)

A subscription is an HTTPS address that receives the events of a client
application. A new one has to be verified before it receives anything.

```python
from xagent_sdk import RateLimited, UserClient

APP_ID = 7

with UserClient() as user:
    webhooks = user.client_applications.webhooks
    try:
        hook = webhooks.create(
            APP_ID,
            url="https://hooks.example.com/xagent",
            event_types=["response_completed", "response_failed"],
        )
    except RateLimited as exc:
        print("Too many handshakes; retry in", exc.retry_after, "seconds")
    else:
        print(hook.id, hook.awaiting_verification, hook.send_result)
        # Your endpoint received a handshake whose JSON body carries "challenge".
        challenge = input("Challenge received by your endpoint: ")
        hook2 = webhooks.verify(APP_ID, hook.id, challenge)
        print(hook2.enabled, hook2.verification)
```

A handshake that could not be delivered does not make `create()` fail: the
subscription is saved, and `send_result` says what happened. Fix the receiver
and call `resend_verification()`. Until the handshake is verified, the
subscription receives no events. Changing `url` needs a new verification, and
events keep going to the old address meanwhile. Handshakes are rate limited:
`RateLimited` and `TemporarilyUnavailable` carry `retry_after`. `create()` is
not idempotent, so after a timeout call `list()` before sending it again.

Deliveries of the existing subscriptions can be checked and queued again like this.

```python
from xagent_sdk import UserClient, WebhookDeliveryState, WebhookStateConflict

APP_ID = 7

with UserClient() as user:
    webhooks = user.client_applications.webhooks
    for hook in webhooks.list(APP_ID):
        print(hook.id, hook.url, hook.enabled, hook.awaiting_verification)
        failed = webhooks.list_deliveries(
            APP_ID, hook.id, state=WebhookDeliveryState.NEEDS_ATTENTION, limit=20
        )
        for delivery in failed:
            print(delivery.event_id, delivery.event_type, delivery.last_error_code)
        if failed:
            try:
                print("requeued", webhooks.retry_attention(APP_ID, hook.id))
            except WebhookStateConflict as exc:
                if exc.reason != "subscription_disabled":
                    raise
                print(
                    "The subscription is disabled; enable it with"
                    " webhooks.update(..., enabled=True) first."
                )
```

A delivery record does not contain the event itself. The platform no longer
retries a delivery in the state `NEEDS_ATTENTION` by itself; `retry_attention()`
queues up to 500 of them again and returns how many it queued. Call it again
only when it returned 500. Fix the receiver first: a queued delivery that fails
again goes back to `NEEDS_ATTENTION`, so repeating the call while the receiver
still fails sends the same events again, and each failure counts toward the
platform disabling the subscription. `reason` is read from `exc.reason`, not
from `exc.details`. A revoked application can only be read: its subscriptions
and deliveries can be listed, and every other method raises
`ClientApplicationNotFound`. `webhooks.delete(APP_ID, hook.id)` deletes a
subscription together with its delivery records.

## API reference

All methods are synchronous.

### `UserClient` — personal key surface

Constructed with a personal key; talks to `/v1/me`, `/v1/templates*`,
`/v1/agents*`, `/v1/skills*`, `/v1/mcp-servers*`, `/v1/models`, `/v1/chat/tasks*` and,
on Xagent Cloud only, `/v1/client-applications*`.
See the `UserClient` docstring for which agents and tasks a personal key
can reach.

| Method | Returns | Notes |
|---|---|---|
| `UserClient(personal_key, base_url, ...)` | `UserClient` | env-var fallback: `XAGENT_PERSONAL_KEY` / `XAGENT_BASE_URL` |
| `user.me()` | `UserPrincipal` | identity probe (no caching) |
| `user.templates.list()` | `list[Template]` | GET `/v1/templates` |
| `user.templates.get(template_id)` | `TemplateDetail` | GET `/v1/templates/{template_id}`; 404 → `TemplateNotFound` |
| `user.agents.list()` | `list[AgentSummary]` | GET `/v1/agents` |
| `user.agents.create(*, name, instructions, generate_runtime_key=True, metadata=None)` | `AgentCreateResult` | POST `/v1/agents`; `runtime_full_key` is one-time |
| `user.agents.create_from_template(template_id, *, overrides=None, generate_runtime_key=True)` | `AgentCreateResult` | POST `/v1/agents/from-template`; 404 → `TemplateNotFound` |
| `user.agents.rotate_key(agent_id)` | `RotateKeyResult` | POST `/v1/agents/{agent_id}/api-key`; revokes all of the agent's runtime keys, including any added with `add_key()`, and issues one new key; `agent_id` must be an `int` and not a `bool`, else `TypeError` before any request |
| `user.agents.add_key(agent_id, *, label=None)` | `AddedKeyResult` | POST `/v1/agents/{agent_id}/api-keys`; adds a runtime key and leaves the agent's other keys working, the opposite of `rotate_key()`; `full_key` is one-time; `key_id` is what `revoke_key()` takes; `label` is optional, the server takes 1 to 100 characters with at least one that is not whitespace (the SDK does not check it) and does not require it to be unique, so give every call, retries included, a label no key of the agent has used; `agent_id` must be an `int` and not a `bool`, else `TypeError` before any request; not safe to resend, a second call adds another key; after a timeout, an HTTP 500 `InternalError`, `XAgentTransportError` or `MalformedResponse` the key may exist, so wait a few seconds, list the keys and revoke the one with the failed call's label that you do not hold, retry with another label, and after the retry succeeds list again and revoke any key with a failed call's label that you do not hold; if the failed call had no label, or its label may be in use elsewhere, do not revoke by label (an HTTP 409 means no key was created); 401 → `InvalidAPIKey`; 404 → `AgentNotFound`; a bad `label` or an out-of-range id → `InvalidInput` (422); a server error or a prefix conflict (409) → `InternalError`; a server without this route answers 404 or 405 without the V1 envelope → `InternalError` |
| `user.agents.get_skills(agent_id)` | `list[str]` | GET `/v1/agents/{agent_id}/skills`; 404 → `AgentNotFound`; a body that is not the expected object raises `MalformedResponse` (never `[]`); `agent_id` must be an `int` and not a `bool`, else `TypeError` before any request |
| `user.agents.list_keys(agent_id, *, include_revoked=False)` | `list[RuntimeKeyInfo]` | GET `/v1/agents/{agent_id}/api-keys`; newest first, never includes a secret; revoked keys only with `include_revoked=True`, paused keys always; 404 → `AgentNotFound`; a body that is not the expected array → `MalformedResponse`, never an empty list; a server without this route answers 404 → `InternalError`; `agent_id` must be an `int` and not a `bool`, else `TypeError` before any request |
| `user.agents.revoke_key(agent_id, key_id)` | `RevokeKeyResult` | DELETE `/v1/agents/{agent_id}/api-keys/{key_id}`; revokes that one key and leaves the agent's other keys working; no call reverses it; calling again is safe and returns `revoked=False`; a key that a still-settling rotation had already revoked is such a no-op and can be restored if that rotation's new key cannot be delivered, so list the keys again once the rotation settles and revoke the key if it is active; unknown agent → `AgentNotFound`, a key id the agent does not have → `APIKeyNotFound`; a server without this route answers 404 or 405 → `InternalError`; `agent_id` and `key_id` must be an `int` and not a `bool`, else `TypeError` before any request |
| `user.agents.replace_skills(agent_id, skills)` | `AgentSkillsUpdate` | PUT `/v1/agents/{agent_id}/skills`; 404 → `AgentNotFound`; replaces the whole list, `[]` clears it, and the later of two writers wins; a single string raises `TypeError` before any request, and so does an `agent_id` that is not an `int` or is a `bool`; a new name that is neither visible nor valid → `InvalidInput` (400); `unresolved_for_caller` lists added names you cannot see, stored anyway |
| `user.agents.get(agent_id)` | `AgentDetail` | GET `/v1/agents/{agent_id}`; `agent_id` must be an `int` and not a `bool` (anything else raises `TypeError` before any request); wire `id` is `agent_id` and wire `user_id` is `owner_user_id`; 404 → `AgentNotFound`; out-of-range id → `InvalidInput` (422); a body that is not the expected object, or lacks a field or has one that cannot be read as its declared type, raises `MalformedResponse` (`models` only has to be an object or `None`) |
| `user.agents.update(agent_id, *, name=..., description=..., instructions=..., execution_mode=..., models=..., suggested_prompts=..., prompt_context_fields=..., widget_enabled=..., allowed_domains=..., visibility=...)` | `AgentDetail` | PATCH `/v1/agents/{agent_id}`; only the parameters you pass are sent, passing none returns the current configuration; no parameter accepts `None`: a `None` passed anyway for any parameter other than `models` is sent as `null` and refused (400), and `models=None` raises `TypeError` before any request (pass `""` to empty `description` or `instructions`); `execution_mode` is one of `"flash"` (a short path for simple tasks that can still call tools), `"balanced"` (step-by-step reasoning with tools), `"think"` (plan first, then run) or `"auto"` (the model chooses between a direct answer, step-by-step work and a plan), sent as given and not checked by the SDK, and any other value, a different case included, → `InvalidInput` (422), as is the value `get()` returns for an agent saved by another path when it is outside the four; a server that predates `execution_mode`, or `suggested_prompts`, `prompt_context_fields`, `widget_enabled`, `allowed_domains` or `visibility`, answers 422 `Extra inputs are not permitted`; `models` merges slot by slot (`{"visual": None}` clears a slot, a slot you leave out is kept) and is copied into the request; a slot sent with the model it already stores is not checked, any other slot takes only a model `list_assignable_models()` lists with `owner_can_use=True`, and `AgentDetail.models` from `get()` cannot always be passed back as is; `suggested_prompts`, `prompt_context_fields` and `allowed_domains` replace the whole list (`[]` clears it), and a `str`, `bytes`, `bytearray` or single mapping in place of a list, or a `prompt_context_fields` entry that is not a mapping, raises `TypeError` before any request; the widget also needs the agent to be published, whatever `widget_enabled` is; of two concurrent writers the later one wins, and new tasks use the new values at once while a task already running can keep the previous values for a while; safe to repeat; `agent_id` must be an `int` and not a `bool`, else `TypeError` before any request; 404 → `AgentNotFound`; a model slot that cannot take the model → `ModelNotAssignable` (400) with `details["models"]`; setting `visibility` to `admins` without being a team admin → `AgentForbidden` (403), and a `visibility` change on a personal agent → `InvalidInput` (400); a name already in use, or a description over 10000 characters and longer than the stored one → `InvalidInput` (400); `instructions` has no length limit other than the 1000000-character bound; a malformed value, or an out-of-range id → `InvalidInput` (422); a body that is not the expected agent raises `MalformedResponse`, and the change may already be stored |
| `user.agents.publish(agent_id)` | `AgentDetail` | POST `/v1/agents/{agent_id}/publish`; no request body; an agent that is already published is returned as it is and nothing is written; safe to repeat; `agent_id` must be an `int` and not a `bool`, else `TypeError` before any request; 404 → `AgentNotFound`; an out-of-range id → `InvalidInput` (422); a server without this route answers 404 without the V1 envelope → `InternalError`; a body that is not the expected agent raises `MalformedResponse`; after an HTTP 500 `InternalError`, `XAgentTransportError` or `MalformedResponse` the change may already be stored, and calling again is safe |
| `user.agents.unpublish(agent_id)` | `AgentDetail` | POST `/v1/agents/{agent_id}/unpublish`; no request body; work the widget, share link, A2A, other agents and workforces already started is not stopped; an agent that is not published is returned as it is and nothing is written; safe to repeat; `agent_id` must be an `int` and not a `bool`, else `TypeError` before any request; 404 → `AgentNotFound`; an out-of-range id → `InvalidInput` (422); a server without this route answers 404 without the V1 envelope → `InternalError`; a body that is not the expected agent raises `MalformedResponse`; after an HTTP 500 `InternalError`, `XAgentTransportError` or `MalformedResponse` the change may already be stored, and calling again is safe |
| `user.agents.list_assignable_models(agent_id)` | `list[ModelForAgent]` | GET `/v1/agents/{agent_id}/assignable-models`; every `llm` model you can use, in server order, each with `owner_can_use`, which says whether the agent's owner can use it too; a model the owner cannot use is listed with `owner_can_use=False`, and `update()` takes only a model with `owner_can_use=True`; `[]` means you can use no `llm` model; `agent_id` must be an `int` and not a `bool`, else `TypeError` before any request; 404 → `AgentNotFound`; an out-of-range id → `InvalidInput` (422); a body that is not an array of models, or an entry whose `owner_can_use` is missing or cannot be read as a bool, raises `MalformedResponse` (never `[]`) |
| `user.agents.get_connectors(agent_id)` | `AgentConnectors` | GET `/v1/agents/{agent_id}/connectors`; `agent_id` must be an `int` and not a `bool` (anything else raises `TypeError` before any request); 404 → `AgentNotFound`; a body that is not the expected object, or lacks any of its four fields, raises `MalformedResponse` (never an empty selection); `connectors=[]` with `all_connectors=True` can also be an agent that uses the default tool set |
| `user.agents.replace_connectors(agent_id, connectors, *, all_connectors)` | `AgentConnectors` | PUT `/v1/agents/{agent_id}/connectors`; replaces the whole selection, `[]` clears it, and the later of two writers wins; `all_connectors` is required and has no default; a single string, or an `agent_id` that is not an `int` or is a `bool`, raises `TypeError` before any request; 404 → `AgentNotFound`; an added name you cannot see → `InvalidInput` (400); a team that cannot use the selection → `ConnectorNotShared`; an agent on the default tool set → `AgentToolsUnconfigured`; `unresolved` lists names on the agent that you cannot see |
| `user.tasks.create / append / reply / cancel / get / steps / events / wait / run` | as in the `AgentClient` table | Any agent you can see (`user.agents.list()`); the task runs as you, not as the agent's owner. Every personal key of yours sees the tasks any of them created, until the task's agent is deleted. An older server answers `InvalidAPIKey` (401) here. |
| `user.skills.list()` | `list[SkillSummary]` | GET `/v1/skills`; your own skills first, in server order; a body that is not an array of skills raises `MalformedResponse` (never `[]`) |
| `user.skills.get(name)` | `SkillDetail` | GET `/v1/skills/{name}`; includes `skill_md` and `files`; 404 → `SkillNotFound`; `""`, `"."`, `".."` or a name containing `/` raises `ValueError` before any request |
| `user.skills.create(*, name, skill_md)` | `SkillSummary` | POST `/v1/skills`; the same name with the same content returns 200 again, so a retry is safe; any other clash → `SkillAlreadyExists`; bad name or content → `InvalidInput` |
| `user.skills.upload(*, filename, content, name=None)` | `SkillSummary` | POST `/v1/skills/upload`; `.zip` or `.md`, chosen by `filename`, which can be a path or a `Path` (only its last part is sent); `content` is `bytes`; the same name with the same content returns 200 again, any other clash → `SkillAlreadyExists`; over the size limit → HTTP 413 (see the upload section); a `filename` with no last part raises `ValueError` before any request |
| `user.skills.update(name, *, skill_md)` | `SkillSummary` | PUT `/v1/skills/{name}`; replaces the whole SKILL.md of one of your own skills (anything else → `SkillNotFound`); bad content → `InvalidInput`; same `ValueError` rule as `get` |
| `user.skills.delete(name)` | `None` | DELETE `/v1/skills/{name}`; returns once the server confirms; deleting again → `SkillNotFound`; same `ValueError` rule as `get` |
| `user.mcp_servers.list()` | `list[McpServer]` | GET `/v1/mcp-servers`; your own connectors first (including ones switched off), then the ones your team shares with you, in server order; a body that is not an array of connectors raises `MalformedResponse` (never `[]`) |
| `user.mcp_servers.get(server_id)` | `McpServer` | GET `/v1/mcp-servers/{server_id}`; 404 → `ConnectorNotFound` (also for a connector you cannot see); a `server_id` that is not an integer, or is a `bool`, raises `TypeError` before any request |
| `user.mcp_servers.list_tools(server_id, *, timeout=None)` | `McpServerTools` | GET `/v1/mcp-servers/{server_id}/tools`; the server connects to the connector, so this is slow (a few seconds for a free slot plus up to the server's initialization timeout, over 60 seconds by default in the worst case, and without a limit when the server is configured with no timeout); `timeout` is this call's read timeout in seconds (finite, greater than 0, else `ValueError`), and when not given the larger of the client's read timeout and 150 seconds is used (no limit if the client has none); if the client times out first (`XAgentTransportError`) the server keeps working, keeps its slot and keeps counting the listing against your account, so do not retry at once; two listings of your account already in progress, or no free slot in time → `RateLimited` with `retry_after`; no tools loaded → `ConnectorToolsUnavailable` (an empty `tools` list never comes back as a success); a non-empty `failures` means part of the loading failed; refer to a tool by `McpTool.mcp_name`, not `name` |
| `user.mcp_servers.create(*, name, transport, url, description=None, headers=None, auth=None, runtime_input_schema=None, runtime_bindings=None, signed_uploads=None, allow_delegated_authorization=False, enabled=True)` | `McpServer` | POST `/v1/mcp-servers`; `name`, `transport`, `url`, `allow_delegated_authorization` and `enabled` are always sent, the other parameters only when not `None`; not idempotent: after a timeout, a repeat raises `ConnectorNameConflict` if the first attempt went through (`details["connector_id"]` then names one of your connectors, which may also be one that already existed, so check it with `get()`); `transport` other than `streamable_http` or `sse` → `TransportNotSupported`; OAuth authorization can only be completed in the web app |
| `user.mcp_servers.update(server_id, *, name=..., transport=..., url=..., description=..., headers=..., auth=..., runtime_input_schema=..., runtime_bindings=..., signed_uploads=..., allow_delegated_authorization=...)` | `McpServer` | PATCH `/v1/mcp-servers/{server_id}`; only the parameters you pass are sent, and passing none returns the current state of a remote connector you are linked to; `None` is not allowed for `name`, `transport`, `url`, `description`, `headers`, `auth` and `allow_delegated_authorization`, and clears `runtime_input_schema`, `runtime_bindings` and `signed_uploads`; `headers` and `auth` replace the whole value (`{}` clears it); safe to repeat; team-shared → `ConnectorForbidden` (`team_shared`), catalog → `ConnectorNotEditable` (`catalog`), changing `url`, `auth.issuer` or `auth.resource_metadata_url` while other accounts hold authorizations it would keep → `ConnectorNotEditable` (`authorized_by_others`), and otherwise such a change removes the authorizations your team members made for themselves; name taken → `ConnectorNameConflict` |
| `user.mcp_servers.delete(server_id)` | `None` | DELETE `/v1/mcp-servers/{server_id}`; removes your own connector and returns once the server confirms; if your team still shares it, it stays in `list()` with `access="team"` and a repeated delete → `ConnectorForbidden` (`team_shared`), otherwise a repeat → `ConnectorNotFound`; catalog or managed by another account → `ConnectorNotEditable`; a team-owned connector deleted by a non-administrator → `ConnectorForbidden` (`not_permitted`) |
| `user.mcp_servers.set_enabled(server_id, enabled)` | `McpServer` | PUT `/v1/mcp-servers/{server_id}/enabled`; switches only your own switch, works for catalog connectors too, and setting the current value is not an error; team-shared → `ConnectorForbidden` (`team_shared`); safe to repeat |
| `user.mcp_servers.share(server_id)` | `McpServer` | POST `/v1/mcp-servers/{server_id}/share`, no body; shares your connector with your team, and a connector the team already shares is returned unchanged; `shared_with_team` is `True` in the result; only the creator can share it, and you must be on a team (otherwise `ConnectorForbidden`, `not_permitted`) and a catalog connector cannot be shared (`ConnectorNotEditable`, `catalog`); team agents then use the credentials you configured, so a static key is usable indirectly by everyone who can run those agents; only a team admin can stop sharing; only a deployment that supports team sharing has this route, any other server answers 404 or 405 without the V1 envelope → `InternalError`; safe to repeat |
| `user.mcp_servers.unshare(server_id, *, allow_delete=False)` | `McpServerUnshareResult` | POST `/v1/mcp-servers/{server_id}/unshare`, body `{"allow_delete": ...}` always sent; team admin only (`ConnectorForbidden`); a team agent that names the connector → `ConnectorInUse` (`agents`); when nothing else references the connector, deleting it needs `allow_delete=True`, otherwise `ConnectorWouldBeDeleted`, and with it the deletion is permanent; the team changed during the call → `TemporarilyUnavailable` (retry); `connector_deleted` is `False` when the connector still exists; a repeat gives `connector_deleted=False` for a caller who still has their own link and `ConnectorNotFound` for an admin who saw it only through the team, which means it is done; a non-bool `allow_delete` raises `TypeError` before any request; same 404 or 405 behaviour as `share()` |
| `user.models.list()` | `list[ModelInfo]` | GET `/v1/models`; every model you can use, of every category, in server order; only `category="llm"` models take effect in an agent's model slots, and `agents.get()` lists a slot holding another category in `unresolved_models`; a body that is not an array of models raises `MalformedResponse` (never `[]`) |
| `user.client_applications.list(status=None)` | `list[ClientApplication]` | GET `/v1/client-applications`; your team's applications in server order, without their grants; `status` (`ClientApplicationStatus` or `"active"` / `"revoked"`) is sent as given and any other value → `InvalidInput` (422); a body that is not an array of applications raises `MalformedResponse` (never `[]`); not a team administrator → `TeamAdminRequired` (a platform administrator's key → `InvalidAPIKey`); a self-hosted server answers 404 → `InternalError` |
| `user.client_applications.get(client_application_id)` | `ClientApplicationDetail` | GET `/v1/client-applications/{client_application_id}`; the application with its `grants` (`[]` when none); an id that is not an integer, or is a `bool`, raises `TypeError` before any request; 404 → `ClientApplicationNotFound` (also for another team's application); revoked applications can be read |
| `user.client_applications.update(client_application_id, *, name=..., description=..., quota_config=...)` | `ClientApplicationDetail` | PATCH `/v1/client-applications/{client_application_id}`; only the arguments you pass are sent, and none at all returns the application unchanged; `quota_config` replaces the whole object (`{}` removes all sub-quotas), and the later of two writers wins; a `quota_config` that is neither a mapping nor `None`, or an id that is not an integer or is a `bool`, raises `TypeError` before any request; `description=None` clears the description, while `name=None` and `quota_config=None` are refused; a value the server does not accept → `InvalidInput` (422); 404 → `ClientApplicationNotFound` (also for a revoked application); sending the same arguments again is safe |
| `user.client_applications.grant(client_application_id, agent_id)` | `ClientApplicationGrant` | POST `/v1/client-applications/{client_application_id}/grants`; the agent must be yours, in the application's team and published; the new grant has the three session switches off and `session_process_view="show"`; 404 → `ClientApplicationNotFound` (also for a revoked application) or `AgentNotFound`; 409 → `AgentNotPublished`, `ClientApplicationGrantExists` or `ClientApplicationGrantOwnerMismatch`; not idempotent: after a timeout call `get()` before sending it again |
| `user.client_applications.revoke_grant(client_application_id, grant_id)` | `None` | DELETE `/v1/client-applications/{client_application_id}/grants/{grant_id}`; the server answers 204 with no body, any other success status raises `MalformedResponse`; 404 → `ClientApplicationNotFound` or `ClientApplicationGrantNotFound` (also when the grant is already gone) |
| `user.client_applications.update_grant(client_application_id, grant_id, *, session_file_uploads_enabled=..., session_conversation_history_enabled=..., session_voice_enabled=..., session_process_view=...)` | `ClientApplicationGrant` | PATCH `/v1/client-applications/{client_application_id}/grants/{grant_id}`; only the arguments you pass are sent; none accepts `None` and passing none at all is refused, both → `InvalidInput` (422); `session_process_view` is `"show"`, `"collapsed"` or `"hidden"`; sending the same arguments again is safe; 404 → `ClientApplicationNotFound` or `ClientApplicationGrantNotFound` |
| `user.client_applications.webhooks.list(client_application_id)` | `list[ClientApplicationWebhook]` | GET `/v1/client-applications/{client_application_id}/webhooks`; the application's subscriptions ordered by id, `[]` when none; a body that is not an array of subscriptions raises `MalformedResponse` (never `[]`); a revoked application can still be read |
| `user.client_applications.webhooks.create(client_application_id, *, url, event_types, description=None, enabled=True)` | `ClientApplicationWebhookSent` | POST `/v1/client-applications/{client_application_id}/webhooks`; the server answers 201; `url` must be HTTPS, `event_types` non-empty (`message_sent`, `response_completed`, `response_empty`, `response_failed` today), at most 5 subscriptions per application, and a value the server does not accept → `InvalidInput` (422); the platform sends a handshake whose JSON body carries `challenge` and the call waits for it; a handshake that could not be delivered does not fail the call, see `send_result`; handshake rate limits → `RateLimited` or `TemporarilyUnavailable` with `retry_after`; not idempotent: after a timeout call `list()` before sending it again; a `str`, `bytes`, `bytearray` or mapping passed as `event_types` raises `TypeError` before any request |
| `user.client_applications.webhooks.update(client_application_id, webhook_id, *, url=..., event_types=..., description=..., enabled=...)` | `ClientApplicationWebhookSent` | PATCH `/v1/client-applications/{client_application_id}/webhooks/{webhook_id}`; only the arguments you pass are sent; `description=None` clears it, the other three do not accept `None`, and passing none at all is refused, all → `InvalidInput` (422); a new `url` needs a new handshake and a verified subscription keeps using the old address until `verify()` succeeds; `enabled=True` before the first handshake passed → `WebhookStateConflict` with `reason == "not_verified"`; sending the same arguments again is safe; a `str`, `bytes`, `bytearray` or mapping passed as `event_types` raises `TypeError` before any request |
| `user.client_applications.webhooks.verify(client_application_id, webhook_id, challenge)` | `ClientApplicationWebhook` | POST `/v1/client-applications/{client_application_id}/webhooks/{webhook_id}/verify`; `challenge` is the one in the handshake body, a wrong one → `InvalidInput` (422); 409 → `WebhookStateConflict` with `reason` `no_pending_verification` (also on a repeat of a call that worked), `verification_expired` or `verification_url_changed` (call `resend_verification()` first) |
| `user.client_applications.webhooks.resend_verification(client_application_id, webhook_id)` | `ClientApplicationWebhookSent` | POST `/v1/client-applications/{client_application_id}/webhooks/{webhook_id}/verification`; sends a new handshake and voids the previous challenge; no handshake waiting → `WebhookStateConflict` with `reason == "no_pending_verification"`; handshake rate limits as for `create()` |
| `user.client_applications.webhooks.delete(client_application_id, webhook_id)` | `None` | DELETE `/v1/client-applications/{client_application_id}/webhooks/{webhook_id}`; the server answers 204 with no body, any other success status raises `MalformedResponse`; the waiting handshake and the delivery records are deleted with it; 404 → `ClientApplicationNotFound` (also for a revoked application) or `WebhookNotFound` (also when it is already gone) |
| `user.client_applications.webhooks.list_deliveries(client_application_id, webhook_id, *, state=None, limit=None)` | `list[WebhookDelivery]` | GET `/v1/client-applications/{client_application_id}/webhooks/{webhook_id}/deliveries`; newest first, without the event itself; `state` (`WebhookDeliveryState` or the same string) and `limit` (1 to 200, the server uses 50 when left out) are sent as given and a value the server does not accept → `InvalidInput` (422); a revoked application can still be read |
| `user.client_applications.webhooks.retry_delivery(client_application_id, webhook_id, delivery_id)` | `WebhookDelivery` | POST `/v1/client-applications/{client_application_id}/webhooks/{webhook_id}/deliveries/{delivery_id}/retry`; only a `NEEDS_ATTENTION` delivery can be retried, and the result has the state `PENDING`; 404 → `ClientApplicationNotFound`, `WebhookNotFound` or `WebhookDeliveryNotFound`; 409 → `WebhookStateConflict` with `reason == "subscription_disabled"` or `"delivery_not_retryable"` (also on a repeat of a call that already worked) |
| `user.client_applications.webhooks.retry_attention(client_application_id, webhook_id)` | `int` | POST `/v1/client-applications/{client_application_id}/webhooks/{webhook_id}/retry-attention`; queues up to 500 of the `NEEDS_ATTENTION` deliveries again and returns how many; call it again only when it returned 500, and fix the receiver first, because a delivery that fails again returns to `NEEDS_ATTENTION` and each failure counts toward disabling the subscription; 409 → `WebhookStateConflict` with `reason == "subscription_disabled"` |
| `user.close()` / `with ... as user` | — | release the connection pool |

### `AgentClient` — runtime surface

Constructed with an agent runtime key; talks to `/v1/chat/tasks*`
only.

| Method | Returns | Notes |
|---|---|---|
| `AgentClient(api_key, base_url, ...)` | `AgentClient` | env-var fallback: `XAGENT_API_KEY` / `XAGENT_BASE_URL` |
| `agent.tasks.create(*, agent_id, message, metadata=None, dispatch_class=None, priority=None, prompt_context=None, response_format=None, accept_partial=None)` | `CreateTaskResult` | POST `/v1/chat/tasks`; returns immediately, `status='pending'` when the server queues the task for its dispatcher or `'running'` when it runs the task in-process; `dispatch_class` (`'interactive'`/`'batch'`) and `priority` (-10..10) apply to the new task only, the server validates them (422 → `InvalidInput`) and an older server ignores them; the result's `dispatch_class` shows the class the server gave the start command (`None` if not dispatched through a queue or on an older server); `run_id` names the run it started; `response_format` (a `dict` or a Pydantic model) asks for a structured result, see [Example 13](#13-structured-output) (`UnsupportedSchema` / `UnsupportedFeature`); `accept_partial=True` also keeps the values extracted from an incomplete result (see [Partial results](#partial-results)) |
| `agent.tasks.append(task_id, *, agent_id, message, metadata=None, prompt_context=None, response_format=None, accept_partial=None)` | `AppendResult` | POST `/v1/chat/tasks/{id}/messages`; `status='pending'` (queued) or `'running'` (in-process); raises `TaskBusy` if the prior turn is still queued or running, `InteractionResponseRequired` if `WAITING_FOR_USER`; `run_id` names the new run; `response_format` replaces the task's format as a whole, including `accept_partial` (`{"type": "text"}` removes it, `None` keeps it); `task_id` must be an `int` and not a `bool`, else `TypeError` before any request |
| `agent.tasks.reply(task_id, *, agent_id, message)` | `AppendResult` | POST `/v1/chat/tasks/{id}/reply`; answers a `WAITING_FOR_USER` task's pending question and resumes its server-side run (the result's `run_id` is that run, not a new one); not idempotent; `task_id` must be an `int` and not a `bool`, else `TypeError` before any request |
| `agent.tasks.cancel(task_id)` | `CancelResult` | POST `/v1/chat/tasks/{id}/cancel`; stops a task that is running, queued, waiting for an answer or paused; `cancelled=True` once it is cancelled (also when it already was), `False` when the cancel is recorded but not applied yet -- call again, it reaches the same cancel as long as no turn is appended to the task in between; raises `TaskNotCancellable` if the task already ended without being cancelled or another turn replaced the one the cancel was aimed at (do not retry), `TaskBusy` if it cannot be cancelled in its current state yet or changed state meanwhile (retry); `cancelled_run_id` names the run that was cancelled; see [Cancelling a task](#cancelling-a-task); `task_id` must be an `int` and not a `bool`, else `TypeError` before any request |
| `agent.tasks.get(task_id)` | `TaskInfo` | GET `/v1/chat/tasks/{id}`; latest-turn `input`/`output`; `pending_interaction` when `WAITING_FOR_USER`; `run_id`, the `structured_output*` fields and `completion_outcome`; `TaskInfo.parsed(model=None, *, expected_run_id=None)` reads the structured result; `task_id` must be an `int` and not a `bool`, else `TypeError` before any request |
| `agent.tasks.steps(task_id)` | `list[Step]` | GET `/v1/chat/tasks/{id}/steps`; full timeline; `task_id` must be an `int` and not a `bool`, else `TypeError` before any request |
| `agent.tasks.events(task_id, *, timeout=None)` | `TaskEventStream` | GET `/v1/chat/tasks/{id}/events` (SSE); iterate decoded `StreamEvent` frames as the task runs; `closed_by` tells how the stream ended; `task_id` must be an `int` and not a `bool`, else `TypeError` before any request |
| `agent.tasks.wait(task_id, *, timeout=120, poll_interval=1.0, expected_run_id=None)` | `TaskInfo` | poll `get()` until `COMPLETED`/`FAILED` or `WAITING_FOR_USER`; raises `TaskTimeout` on deadline; with `expected_run_id`, a returnable snapshot of another run or of no run raises `RunMismatch` (`run_mismatch`); `task_id` must be an `int` and not a `bool`, else `TypeError` before any request |
| `agent.tasks.run(*, agent_id, message, timeout=120, poll_interval=1.0, metadata=None, dispatch_class=None, priority=None, prompt_context=None, response_format=None, accept_partial=None)` | `RunResult` | `create` + `wait(expected_run_id=created.run_id)` + `steps`; `RunResult.run_id`, `RunResult.model` (the model passed as `response_format`, which `parsed()` uses when called without one), the `structured_output*` properties, `completion_outcome` and `parsed(model=None)`; raises `RunMismatch` if the snapshot shows another run or no run |
| `agent.close()` / `with ... as agent` | — | release the connection pool |

**Prompt context**: `create()`, `append()` and `run()` take
`prompt_context`, reference data the server stores on the task and shows
the agent on every turn. `None` (the default) sends nothing, so
`append()` keeps what the task already has. An object replaces it, and
`{}` clears it on `append()` (on `create()` it stores nothing). With an
agent key the values count as signed by your backend, and the agent's
declared fields do not limit them. With a personal key (`user.tasks`)
they count as unsigned, with the same trust as user input: every field
must be one the agent declares and be no longer than the declared
length, otherwise the whole request raises `InvalidInput` (422) and
`message` names the rejected fields. This SDK can neither set nor read
an agent's declared fields. Declare them on the agent in the web agent
builder. The server checks keys, value types and size. A `nan` or `inf`
value raises `ValueError` before the task request is sent with httpx 0.28 or
later; older httpx versions send it and the server answers
`InvalidInput`. A value JSON cannot encode, such as a `date`, raises
`TypeError` before the task request is sent. A server that predates this
field ignores it silently.

### `WorkspaceClient` — hosted workspace surface (`xagent_sdk.cloud`)

For SaaS apps on the hosted service. Constructed with a **workspace key**
and manages agents/templates scoped to a workspace. Lives under
`xagent_sdk.cloud` so the self-hosted package is unaffected — import it
explicitly.

The hosted service is per-region; a workspace key only works against the
region that issued it. Pass the `Region` shown in your deploy snippet (or
an explicit `base_url` for a self-hosted / not-yet-listed region). The
minted runtime key runs on the same host, so reuse that `base_url` for
`AgentClient`:

```python
from xagent_sdk.cloud import Region, WorkspaceClient
from xagent_sdk import AgentClient

region = Region.SG                       # from the deploy snippet

with WorkspaceClient(workspace_key="xag_workspace_...", region=region) as ws:
    created = ws.agents.create_from_template(
        "support-ai-chatbot-agent", name="HR Leave Assistant"
    )
    runtime_key = created.runtime_full_key          # one-time secret

with AgentClient(api_key=runtime_key, base_url=region.base_url) as agent:
    print(agent.tasks.run(agent_id=created.agent_id, message="Hi").output)
```

| Method | Returns | Notes |
|---|---|---|
| `WorkspaceClient(workspace_key, *, region=None, base_url=None, ...)` | `WorkspaceClient` | env fallback `XAGENT_WORKSPACE_KEY`; pass `region=Region.AU/SG` **or** `base_url=...` (not both); neither + no `XAGENT_BASE_URL` raises — no hosted default |
| `ws.templates.list()` / `ws.templates.get(id)` | `list[Template]` / `TemplateDetail` | GET `/v1/workspace/templates*` |
| `ws.agents.list()` | `list[AgentSummary]` | GET `/v1/workspace/agents` |
| `ws.agents.create(*, name, instructions, description=None, execution_mode=None, models=None, knowledge_bases=None, skills=None, tool_categories=None, suggested_prompts=None, generate_runtime_key=True)` | `AgentCreateResult` | POST `/v1/workspace/agents` |
| `ws.agents.create_from_template(template_id, *, name=None, ..., generate_runtime_key=True)` | `AgentCreateResult` | POST `/v1/workspace/agents/from-template`; override fields spread flat |
| `ws.agents.rotate_key(agent_id)` | `RotateKeyResult` | POST `/v1/workspace/agents/{id}/api-key`; mints the agent's runtime key; `agent_id` must be an `int` and not a `bool`, else `TypeError` before any request |
| `ws.agents.list_keys(agent_id, *, include_revoked=False)` | `list[RuntimeKeyInfo]` | GET `/v1/workspace/agents/{id}/api-keys`; same result and errors as `user.agents.list_keys()`; `agent_id` must be an `int` and not a `bool`, else `TypeError` before any request |
| `ws.agents.revoke_key(agent_id, key_id)` | `RevokeKeyResult` | DELETE `/v1/workspace/agents/{id}/api-keys/{key_id}`; same result, errors and rotation caveat as `user.agents.revoke_key()`; `agent_id` and `key_id` must be an `int` and not a `bool`, else `TypeError` before any request |

The minted runtime key is an ordinary agent key — drive it with
`AgentClient` against `/v1/chat/tasks*`, exactly as above.

### Status semantics

`TaskStatus` enum:

- `PENDING`, `RUNNING` — in flight; `wait()` keeps polling
- `PAUSED` — agent paused waiting for external action (e.g. another
  caller appending); **not** terminal — `wait()` keeps polling until
  the deadline so you observe the resume transition
- `WAITING_FOR_USER` — the agent asked a question and is blocked on
  **your** answer; **not** terminal, but `wait()`/`run()` return here (a
  passive poller would never advance it). Read the question off
  `pending_interaction` and answer with `reply()` (not `append()` --
  `append()` raises `InteractionResponseRequired` on this status), then
  `wait()` again:
  ```python
  result = agent.tasks.run(agent_id=agent_id, message="Book me a flight")
  if result.status is TaskStatus.WAITING_FOR_USER:
      task_id = result.info.task_id
      pending = result.info.pending_interaction
      if pending is not None:  # can be None: see Example 7
          print(pending.question)
      agent.tasks.reply(task_id, agent_id=agent_id, message="To Tokyo, next Friday")
      info = agent.tasks.wait(task_id)
  ```
  See [Example 7](#7-answer-a-pending-question) above for the retry
  caveat (`reply()` is not idempotent).
- `COMPLETED`, `FAILED` — terminal; `wait()` returns

### Cancelling a task

A cancelled task is `FAILED` with `error_code == "task_cancelled"`; every
other failure has `error_code` `None`. The closing `task.completed` frame
of `events()` carries the same `error_code`. There is no separate
cancelled status, so code that waits for `COMPLETED`/`FAILED` keeps
working.

`cancel()` works on a task that is running, queued, waiting for an answer
or paused. The server waits about 10 seconds for the cancel to be
applied. When it is not applied by then, `cancelled` is `False`; call
`cancel()` again, which reaches the same cancel rather than a new one as
long as no turn is appended to the task in between. Each request names
only the task, so once the first cancel has been applied, a turn appended
before the retry is the one the retry cancels. The loop below assumes
nothing else appends to the task; a caller that means to cancel only the
original turn should hold back appends until the cancel is confirmed:

```python
result = agent.tasks.cancel(task_id)
while not result.cancelled:  # recorded, not applied yet
    result = agent.tasks.cancel(task_id)
```

Prefer this to `wait()` here: a paused task whose automatic resume gives
up meanwhile reads `FAILED` with no `error_code`, although the recorded
cancel still applies to it.

The cancel errors, and which to retry:

- `TaskNotCancellable` -- the task already ended without being
  cancelled, or another turn replaced the one the cancel was aimed at.
  Do not retry.
- `TaskBusy` -- the task cannot be cancelled in its current state yet
  (for example an answer is queued or being applied, or a queued turn
  has no run of its own yet), or it changed state while the cancel was
  applied. Retry.
- `InternalError` with `http_status == 503` -- the cancel could not be
  applied. Retry.

`cancel()` stops the agent's own work, including a workforce's members.
It does not interrupt code already handed to a code-execution process or
a call to a remote A2A agent; those run to their own end. A cancelled task
accepts `append()` like any failed task. A task that was waiting for an
answer has its question closed, so `reply()` then raises
`NoPendingInteraction`; a paused task is no longer resumed automatically.

After a cancel, `CancelResult` describes the task as `get()` reads it,
and `cancelled_run_id` names the run that was cancelled. While a turn
appended after the cancelled run is still queued to start, the task
reads `PENDING` with `error_code` `None`, as `get()` does; once that turn
starts, `status` and `run_id` are that turn's, so `run_id` is no longer
`cancelled_run_id`.

Two cases to know when you cancel a turn that is still queued:

- A task cancelled before its first run started has no `run_id`, so a
  concurrent `run()` or `wait(expected_run_id=...)` for it raises
  `RunMismatch`.
- A turn you appended to a finished or paused task and cancelled before
  it started is withdrawn without changing the task: `get()` keeps
  showing the turn before it, and only `CancelResult.cancelled_run_id`
  names the withdrawn run. If something else waits for that appended
  turn, have it compare `run_id` with the one `append()` returned.
  Calling `cancel()` again returns the same result while the task has
  not changed since; it does not cancel the turn before it.

## Configuration

```python
UserClient(
    personal_key=None,       # or env XAGENT_PERSONAL_KEY
    base_url=None,           # or env XAGENT_BASE_URL
    timeout=30.0,            # max seconds for any single wait, None for no limit (connect is fixed at 10); not a deadline for the whole request
    max_connections=10,      # httpx connection pool size
    user_agent=None,         # override the default "xagent-sdk-python/..."
    transport=None,          # custom httpx.BaseTransport (proxy / TLS / tests)
)

AgentClient(
    api_key=None,            # or env XAGENT_API_KEY
    base_url=None,           # or env XAGENT_BASE_URL
    timeout=30.0,
    max_connections=10,
    user_agent=None,
    transport=None,
)
```

Both clients share the same configuration surface. Constructing both
in the same process is safe: each holds its own ``httpx.Client``, so
their default headers (and connection pools) do not bleed into each
other.

**Streams and the pool**: each open `agent.tasks.events(...)` stream holds one
connection from the same pool until it is closed. The server allows 2
concurrent streams per task and 32 per API key, so if you intend to run
several at once, raise `max_connections` above the number of concurrent
streams plus the headroom your ordinary calls need — otherwise an ordinary
request can wait out its pool timeout and fail with `XAgentTransportError`.
A release that itself fails to close can hold its slot for the life of the
client; the SDK logs a warning naming the task when that happens rather than
letting it pass unnoticed.

`transport=` accepts any `httpx.BaseTransport` — useful for custom
retry/proxy/TLS configuration in production, and for
`httpx.MockTransport` in tests.

**Threading**: both clients are safe to share across threads.
**Fork**: close and recreate after `os.fork()` to avoid socket-state
corruption (standard caveat for any HTTP client with a persistent
connection pool).

## Version policy

- 0.x = alpha. Any minor bump (0.1 → 0.2 → 0.3 → 0.4) may break the
  surface. Patch bumps (0.3.0 → 0.3.1) are bugfix-only.
- A future 1.0 will lock the public API per SemVer.
- **Always pin to a git tag** in production (pick one from the
  [tags page](https://github.com/xorbitsai/xagent-sdk/tags)):

  ```bash
  pip install "xagent-sdk @ git+https://github.com/xorbitsai/xagent-sdk@vX.Y.Z#subdirectory=python"
  ```

  Installing from `@main` will eventually break you when the surface
  evolves on the 0.x track. The `#subdirectory=python` fragment is
  required because the SDK lives in a subdirectory of the
  multi-language monorepo.
- The User-Agent header carries the SDK version
  (`xagent-sdk-python/X.Y.Z`) so the backend can correlate issues.

## Development

```bash
uv sync --group dev
uv run pre-commit install
uv run pytest                # ~120 unit tests, hermetic, ~1s
```

### Releasing

The package version is not stored in any file: the build derives it from
the nearest `vX.Y.Z` git tag. Tags starting with `v` and a digit are
reserved for this Python package; other tags are ignored. To release,
create an annotated tag on the release commit on `main` and push
that tag to GitHub — no file changes are needed:

```bash
git tag -a vX.Y.Z -m "xagent-sdk X.Y.Z"
```

An install from a commit after the latest tag reports a development
version such as `X.Y.(Z+1).devN+g<commit>`. A source tree without git
metadata builds as `0+unknown`.

### Local end-to-end tests

E2E tests require a running xAgent backend and **both** keys (one to
mint agents, one to run them). Run them explicitly:

```bash
export XAGENT_BASE_URL=http://localhost:8000
export XAGENT_PERSONAL_KEY=xag_personal_...
export XAGENT_API_KEY=xag_...

# macOS / corporate networks: bypass any system proxy for localhost,
# otherwise the SDK request can be intercepted and return an empty 5xx.
export NO_PROXY=localhost,127.0.0.1

uv run pytest -m e2e
```

Set `E2E_AGENT_ID` to point the tests that run an existing agent, and
the test that writes its skill list back unchanged, at a specific agent
(``AgentClient`` has no identity probe, so these tests skip when this is
unset). The skill list test skips before writing unless the write would
leave the list as it is. Set `E2E_TEMPLATE_ID` to pick which template
the full-flow test instantiates from (defaults to the first listed
template), and `E2E_AGENT_NAME` to override the new agent's display
name.

Set `XAGENT_E2E_MCP_URL` to the URL of a `streamable_http` MCP server the
backend can reach to run the MCP connector tests. They create a connector
with a unique name pointing at it and delete it afterwards; without the
variable they skip.

The share test also needs `XAGENT_E2E_TEAM_SHARING=admin`, because it
shares a connector with your real team and then stops sharing it. Set it
only against a server that supports team sharing, with a personal key whose
holder is a team admin; without it the test skips before it changes team
state. If the test cannot stop sharing the connector at the end, it fails
with that error, because the team may still share the connector after the
test deletes its own link to it.

## License

See `LICENSE`.
