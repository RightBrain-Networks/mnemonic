# Mnemonic API contract

MCP `session_init()` returns product orientation, terminology, intent routes,
the registered command catalog, and a cross-project availability snapshot without
persisting session state. The snapshot comes from `GET /external-resources/available`,
lists up to 20 resources with free units, and includes a targeted MCP
`help(topic="external_resource <project_id> <resource_id>")` call for each result.
The help topic reads the resource's current description from its project-scoped
detail route. The dashboard's Description textarea accepts up to 4,000 Unicode
characters. For resource edits, omission preserves the current description and an
empty string clears it.
For startup policy, MCP `get_project(project_id, settings_only=true)` uses
`GET /projects/{project_id}/overview?settings_only=true` and returns only
`{project_id, settings}`. It excludes authored prompts and aggregate queries;
omitting the flag preserves the full overview response. Command requirements and
examples are available through MCP `help`; see [agent onboarding](agents.md).

Project priority guidance has a dedicated `GET /projects/{project_id}/priority-rubric`
read, returning `{project_id, content, revision}`. Dashboard humans edit the exact
Markdown with `PATCH` on the same path and `{content, expected_revision}`. Content
must be nonblank, valid Unicode without NUL, and at most 100,000 characters. The
revision is the project's positive decimal settings revision; stale saves return
409 `priority_rubric_changed`. Successful changed saves advance that revision and
emit the existing settings activity. Ordinary project/settings/work reads omit
the rubric. MCP exposes only `get_prompt(project_id, prompt_id="priority-rubric")`.
Migration `0051_priority_rubrics` seeds existing and future projects from the
previous bundled rubric. Edits are retained in PostgreSQL and project backups.

Use [unified search](search.md) to retrieve work, artifacts, transcripts, and decisions in one
ranked, filtered, paginated read through REST or MCP.
Use [project activity deltas](project-activity-deltas.md) for bounded change windows,
resource summaries and polling checkpoints through MCP `query_activity` or the safe-read
`POST /projects/{project_id}/activity/query`.

See [AGENTS.md](../AGENTS.md#versioning) for the coordinated application, plugin,
and migration versions. See [knowledge graph](knowledge-graph.md) for retained
decision revisions and commit provenance, and [dependency cycles](dependency-cycles.md) for explicit
parent closure requirements, cycle refusal, and honest deadlock display. The catalog has exactly 85 MCP tools, 27
protected MCP writes, 43 REST receipt kinds, 35 protected browser mutations and
24 work-event types. The 43 REST receipt kinds comprise 18 work operations, ten knowledge operations, four artifact operations
with filesystem recovery journals, four project-tag operations, five external resource operations, and two transcript operations (rebuild and import). See
[artifact contracts](artifacts.md) for binary routes, retention and work discovery.
Relationship identity and graph invariants are global;
`relationship.project_id` remains immutable edge and read/removal route
authority. Older processes are unsupported against this schema. Downgrade to
0024 requires every retained edge to have both current endpoints in its
immutable authority project and no immutable relationship/dependency event
history for an edge spans projects. Removing a cross-project edge does not
restore eligibility; otherwise fix forward or restore the full pre-0025 backup.

[Code reviews](code-reviews.md) documents durable post-Done follow-ups,
purpose-bound review leases, pinned cold/warm scope and single-item remediation.
[Project activity and human reports](project-activity-and-reports.md) documents
the new resource shapes, strict cursors, required closeout companions, settings,
retry rules, and human review workflow. Existing structured completion evidence,
repository freshness, and authoritative duplicate semantics continue below.

All application routes use `/api/v1` and
`Authorization: Bearer <MNEMONIC_API_KEY>`. `GET /healthz` and
`GET /readyz` are unauthenticated and disclose no credentials. IDs are UUID
strings; timestamps are ISO 8601 UTC. Request models reject unknown fields.

Application errors use a stable sanitized envelope:

```json
{
  "detail": {
    "code": "version_conflict",
    "message": "The work item changed after the supplied version was read.",
    "context": {}
  }
}
```

FastAPI's structured list remains the validation-error format. Invalid input is
422, missing resources or resources addressed through the wrong current/authority
project are 404, lifecycle/version conflicts are 409, and bad or missing
authorization is 401. Error context never contains
checkpoint text, metadata, credentials, or request bodies.

## Required agent work lineage

Fresh agent `POST /projects/{project_id}/work-items` / MCP `create_work` requests
must include `discovered_from_work_item_id` as the session's initiating work UUID,
or explicit null for a human prompt or external trigger. Omission returns
422 `discovered_from_work_item_id_required` after historical receipt lookup.
Dashboard-authored REST creation may omit the field. Null, omission, and an ID
remain distinct in receipt hashes; keep the original assertion on exact retries.
The server cannot independently verify a caller's external session trigger.

A non-null ID adds an outgoing `discovered-from` edge atomically, citing the
origin's initial checkpoint, with ordinary endpoint events and cross-project
mutation locks. An explicit same-origin discovery edge reuses its supplied
checkpoint; up to ten requested initial relationships remain available in
addition to the generated edge. Missing/deleted origins fail without persisting
work, events, or a receipt. This field does not add a `parent-child` edge.
Existing rows are not backfilled. No migration or configuration change is needed.

## Configurable work summaries

New work and changed work summaries use `MNEMONIC_WORK_SUMMARY_MAX_CHARS`
(default **2048** Unicode characters after trimming surrounding whitespace).
The same policy covers report follow-ups and duplicate-suggestion drafts.
A too-long summary returns HTTP **422**:

```json
{
  "detail": {
    "code": "work_summary_too_long",
    "message": "Work summary exceeds the configured maximum of 2048 characters.",
    "context": { "max_chars": 2048 }
  }
}
```

Both numbers reflect the deployed setting. MCP renders its error from the safe
numeric `max_chars` context, including the setting name, without echoing submitted
summary text or arbitrary upstream diagnostics. The adapter does not impose a
separate fixed maximum, so remote clients use the API's configured value.

Receipt lookup precedes this fresh-write policy. Stored work, event snapshots,
duplicate candidates, and completed receipt replay are independent of today's
limit; unchanged summaries can accompany unrelated edits. Input/output schemas
therefore do not advertise a fixed `maxLength` for work summaries. Existing
aggregate byte budgets remain in force. This setting does not change the initial
checkpoint prompt or job-completion-report summary limits.

## Artifact availability and limits

`GET /api/v1/artifacts/status` is an authenticated, project-independent safe read.
It returns `{ "enabled": true, "max_bytes": 67108864, "message": "..." }`
with `Cache-Control: no-store`. `enabled` is exactly `max_bytes > 0`, and the
message explicitly identifies the maximum or disabled state. No artifact data,
filesystem access, or database connection is needed to read this configuration.

Set `MNEMONIC_ARTIFACT_MAX_BYTES` in `.env`: the default is 67,108,864 bytes
(64 MiB), positive values up to 1,073,741,824 bytes configure the upload limit,
and `0` disables the library. Restart the coordinated services after changing
configuration. Zero rejects every artifact metadata, history, content, mutation,
and content-search route with HTTP 503, code `artifact_library_disabled`, and
`context: { "max_bytes": 0 }`. It also suspends recovery, cleanup, and work-context
artifact discovery. Existing files, metadata, audit history, and receipts remain
unchanged. Authentication still precedes availability disclosure.

Oversized fresh uploads return HTTP 413, code `artifact_too_large`, and the
configured numeric limit in `context.max_bytes` and the message. A lowered
positive upload limit does not block existing binary downloads or exact
permanent receipt replay. While disabled, even replay is unavailable; retain any
uncertain operation's original UUID, metadata, bytes, and expected revision until
the operator reenables access. Disabled status does not determine whether a
previous attempt committed. There is no additional MCP tool or database migration.

## Work and lease errors

Lease conflicts use stable codes: `work_not_pending`, `lease_held`,
`lease_expired`, `lease_token_mismatch`, `claim_request_expired`, and
`lease_state_changed`. `lease_held` and `work_move_active_lease` expose public
coordination fields only: `holder_client`, `holder_session_id`, `expires_at`,
and `purpose`; review leases additionally include `code_review_id` and `mode`.
These are asserted provenance, not authentication. No error contains a lease token,
claim request ID, checkpoint body, or review handoff.

Lifecycle and graph conflicts use stable codes including
`invalid_status_transition`, `work_blocked`, `completion_episode_unsealed`,
`closeout_report_unsealed`,
`relationship_context_invalid`, `relationship_cycle`, `parent_already_set`, and
`active_relationships`. `completion_episode_unsealed` refuses to move work out
of `done` when its completion owns no sealed episode -- work completed before
`0010_work_events` is the case that reaches it. The condition is permanent, so
the refusal is a 409 rather than a retryable fault. `closeout_report_unsealed`
likewise permanently refuses to move terminal work whose historical closeout
has no sealed report.
Self-edges and a missing discovery context fail strict request validation with
422. Missing endpoints or checkpoints use sanitized 404 codes. Cross-project
relationship endpoints are valid; an add request whose path project currently
contains neither endpoint uses a sanitized 404. An existing edge remains
readable and removable through its immutable authority project after either or
both endpoints move away.
Error context never includes checkpoint content or non-allowlisted upstream values.
Event validation failures are ordinary structured 422 errors; a request-known
secret echo returns `event_secret_echo`, whose context identifies field
locations, never caller values. Human-gate operations use `work_gated`,
`gate_not_found`, `gate_already_resolved`, `gate_context_changed`, `gate_question_changed`,
`gate_secret_echo`, and `invalid_cursor`. A malformed, foreign-scope, or
filter-mismatched cursor returns `422 invalid_cursor`; restart at the first page.
Their messages and context never echo a question, answer, reviewed revision,
actor/session value, or control UUID. A hierarchy statement canceled by its
five-second limit returns typed `503 hierarchy_timeout`; retry a narrower read.
Any database failure may return `503 database_unavailable`; a write outcome can
be unknown, so retain the exact request before deciding whether to retry.
The typed `503 duplicate_graph_invalid` response is the exception: it is a
definitive integrity stop, not an unknown write outcome, and must not be retried.

Move-specific 409 conflicts are `work_move_same_project`,
`work_move_active_lease`, and `work_move_duplicate_membership`. Moves also use
the existing `work_gated`,
`work_duplicate`, `version_conflict`, `completion_episode_unsealed`, and
`closeout_report_unsealed` conflicts where applicable. These are definitive
fresh-domain refusals: correct or remove the stated blocker, reread the work,
and submit a newly reviewed intent rather than retrying the rejected request.

Duplicate conflicts use `duplicate_merge_required`, `duplicate_self`,
`work_duplicate`, `work_already_duplicate`,
`duplicate_destination_not_canonical`, `duplicate_context_changed`,
`duplicate_source_gate_unresolved`, `duplicate_structural_relationships`,
`duplicate_depth_exceeded`, and `duplicate_relationship_frozen`. A corrupt
authoritative graph returns `503 duplicate_graph_invalid` and disables
canonical-sensitive authority changes. Only `work_duplicate` may expose the
current `canonical_work_item_id`; errors never expose rationale, history,
reviewed revisions, tokens, operation IDs, or arbitrary endpoint IDs.
Suggestion-specific failures are `request_body_too_large` (413),
`duplicate_suggestion_busy` (429 with `Retry-After: 1`), and
`duplicate_suggestion_unavailable` (503). The suggestion operation is a safe
read: its timeout/429/503 never implies an unknown structural write. Only typed
capacity exhaustion offers one immediate retry after one second; deadline, model
and pending-vector results do not. Creation remains independent. Missing vectors
queue background batches; see [search usability](search-agent-usability.md).

Completion evidence adds sanitized `completion_evidence_unavailable` (503) for
a history representation whose stored identity, generation, ordering, or size
cannot be proven coherent. It never contains evidence text, artifact
references, identifiers, or response fragments. Treat it as unavailable data,
not as an empty history. A malformed or unavailable protected completion
receipt instead returns the existing `client_operation_unavailable`; replay
validates the permanent receipt without consulting current evidence rows, and
neither error proves whether a write committed.

## Idempotent mutation receipts

Exactly sixteen project-scoped REST mutations use a top-level
`client_operation_id` UUID. It is mandatory for every fresh closeout, every
merge, and the two human report actions. Other originally optional REST writes
retain their unkeyed single-attempt form:

| Operation | Route |
| --- | --- |
| create work | `POST /projects/{project_id}/work-items` |
| append checkpoint | `POST /projects/{project_id}/work-items/{work_item_id}/checkpoints` |
| append progress event | `POST /projects/{project_id}/work-items/{work_item_id}/events` |
| add relationship | `POST /projects/{project_id}/relationships` |
| update work | `PATCH /projects/{project_id}/work-items/{work_item_id}` |
| defer work | `POST /projects/{project_id}/work-items/{work_item_id}/defer` |
| move work | `POST /projects/{project_id}/work-items/{work_item_id}/move` |
| complete work | `POST /projects/{project_id}/work-items/{work_item_id}/complete` |
| delete work | `POST /projects/{project_id}/work-items/{work_item_id}/delete` |
| remove relationship | `DELETE /projects/{project_id}/relationships/{relationship_id}` |
| release claim | `POST /projects/{project_id}/work-items/{work_item_id}/release-claim` |
| request human input | `POST /projects/{project_id}/work-items/{work_item_id}/gates` |
| resolve human input | `POST /projects/{project_id}/work-items/{work_item_id}/gates/{gate_id}/resolve` |
| merge work | `POST /projects/{project_id}/work-items/{source_work_item_id}/merge` |
| dismiss report | `POST /projects/{project_id}/job-completion-reports/{report_id}/dismiss` |
| create report follow-up | `POST /projects/{project_id}/job-completion-reports/{report_id}/follow-ups` |

A caller generates one UUID before the first attempt and retains the complete,
validated semantic request. An exact retry under the same
`(project_id, client_operation_id)` returns the original successful status and
JSON body without re-running domain work or adding events. This remains true
after the work changes, reopens, is deleted, or a released lease is replaced.
Successful natural no-ops such as duplicate relationship add, absent
relationship removal, or absent lease release replay their original
`created=false`, `removed=false`, or `released=false` result.

The identity scope deliberately excludes actor/session provenance. Those
values, the operation kind, URL target, versions, lease capability, and every
other semantic request field are instead fingerprinted. Reusing a successful
key for anything semantically different returns
`409 client_operation_conflict` and performs no work. A receipt wait timeout,
unsupported/corrupt receipt, or inability to validate the stored response
returns `503 client_operation_unavailable`; the caller must retry the same key
and exact semantic arguments because the outcome may be unknown. A protected
request that copies its operation UUID, bearer, or supplied lease token into a
public content/provenance field returns
`422 client_operation_secret_echo` before reserving a receipt.

The UUID is accepted only as that top-level JSON field. It is rejected in URLs,
queries, headers, cookies, nested objects, progress metadata at any depth, and
excluded mutation bodies. It is control data: it never appears in ordinary
responses, errors, events, resources, prompts, logs, or browser persistence.
`WorkItemPatch`, `WorkDeferralCreate`, `WorkMoveCreate`, `WorkDeletionCreate`,
`RelationshipRemovalCreate`, and `LeaseReleaseCreate` require their nested
`actor` whenever the operation ID is present. Their unkeyed direct-REST form
remains valid and may remain unattributed.

Direct REST callers may omit `client_operation_id` for eligible non-closeout
writes; that makes no retry-safety promise. Every actual Pending → Done, Won’t
do, or Promoted transition requires it and an authored report. `merge_work`,
report dismissal, and report follow-up have no unkeyed form. Exactly eleven
canonical MCP mutation tools require it. Human-only deferral, gate resolution,
report dismissal, and follow-up creation have no MCP mutation tools. The
dashboard generates it for fourteen protected actions. Token-bearing lease
release and gate creation remain denied; the two token-free manual status lease
routes described below are outside the receipt ledger.
It freezes the entire request and retries only that exact in-memory intent.
Project create/update, project settings, claim, claim-and-recall, and
renew-claim remain outside this ledger. Claim recovery continues to use its
separate `claim_request_id` contract.

Receipts are private durable database state with no public list/get/delete
route and no TTL or cleanup task. They contain salted request
fingerprints and stored successful response bodies, so backups must preserve
and protect them. There is no compatibility header or alternate legacy
idempotency path.

## Projects

- `GET /projects?limit=100&offset=0` returns
  `{items: Project[], total, limit, offset}`.
- `POST /projects` accepts
  `{name, slug?, description?, repository_url?}` and returns a project (201).
- `GET /projects/{project_id}` returns a project.
- `PATCH /projects/{project_id}` updates name, slug, description, or repository URL.

Project fields are `id`, `name`, `slug`, `description`,
`repository_url`, `created_at`, and `updated_at`. Slugs are unique,
lowercase, and hyphen-separated; omitting one derives it from the name.

Project settings use `GET /projects/{project_id}/settings` and PATCH at the same
path. GET returns `{project_id, recall_pointer_template,
job_completion_report_prompt, revision, code_review_required_min_priority,
code_review_optional_min_priority, allow_remediation_code_reviews,
lease_default_minutes, lease_minimum_minutes, lease_maximum_minutes}`.
Lease defaults are 15, 10, and 120 minutes respectively for new and migrated projects.
The Workspace Project details card edits these durations. Values are strict whole
minutes from 1 through 2147483647, with minimum <= default <= maximum. PATCH
requires decimal-string `expected_revision` and at least one editable field.
Partial lease edits are checked against the saved values before committing; null
lease values are invalid and inconsistent bounds return `invalid_lease_settings`. Null recall clears its
override; null report prompt resets its effective nonblank default. Omission
preserves each omitted field. A real change increments revision once, and stale
edits fail with `project_settings_changed`. These human settings writes remain
outside the receipt ledger. New projects have a saved default report prompt.

### Project overview

MCP `get_project(project_id)` calls the safe read
`GET /projects/{project_id}/overview` and returns one project-wide snapshot:

| Field | Contents |
| --- | --- |
| `project_id` | The requested project UUID |
| `settings` | Existing MCP policy values: `project_id`, decimal-string `revision`, the three `lease_*_minutes` fields, both `code_review_*_min_priority` fields, and `allow_remediation_code_reviews` |
| `work_items_summary.total` | Number of work items included in the state counts |
| `work_items_summary.counts_by_state` | Counts keyed by current display state, including zero counts |
| `work_items_summary.active` | All Active items, each with `id`, `title`, `created_at`, `updated_at`, `session_id`, and current `tags` |
| `work_items_summary.counts_by_tag` | Current catalog tag names mapped to state-count objects with the same keys as `counts_by_state` |
| `needs_attention.open_count` | Number of open Needs Attention questions |
| `knowledge_domains` | Each current domain's `id`, `name`, `prefix`, and `decision_document_count` |

State keys are `pending`, `active`, `to-review`, `dropped`, `blocked`, `waiting`,
`deferred`, `done`, `wont-do`, `promoted`, `deadlocked`, and `duplicate`. These
follow current display-state rules, including lease expiry, review state,
dependencies and duplicate aliases; they are not raw stored lifecycle statuses.
Deleted work is excluded. Tag counts use current assignments, not checkpoint
history. For example, `work_items_summary.counts_by_tag["code-review"]["done"]`
gives the Done count for that tag without paging through work. An item with
multiple tags contributes to each tag, so tag totals need not add up to the
overall total. Unused catalog tags remain present with zero counts. Each Active
item's `session_id` identifies its current lease holder; its timestamps describe
the work item.

Domain counts exclude deleted documents and count each document once, regardless
of revision count. Empty domains remain present with zero documents. Open Needs
Attention counts exclude resolved questions. The Active array and summaries are
not paginated; no page of work, attention questions, or decision documents needs
to be retrieved to obtain these totals.

Release 0.112.0 removes the MCP name `get_project_settings`. Callers must use
`get_project` and read its nested `settings`. The existing REST project and
settings endpoints keep their representations. Authored prompt text is omitted
from the overview; retrieve it with `get_prompt`. This read does not claim work
or grant execution authority. Cold reviewers continue to use
`get_work(status_only=true)` before freezing findings.

## Prompt library

See [the prompt library](prompts.md) for the eight Markdown templates, storage,
migration, and macro behavior. Library templates are file-backed; the Workspace
priority rubric remains in PostgreSQL and is also available through `get_prompt`.

- `GET /projects/{project_id}/prompts` returns `{items, macros}`. Each item has
  `id`, `name`, `description`, `size_bytes`, `created_at`, `updated_at`, and the
  content SHA-256 `revision`.
- `GET /projects/{project_id}/prompts/{prompt_id}` adds the exact `content`.
- `PUT /projects/{project_id}/prompts/{prompt_id}` accepts `content` and
  `expected_revision`, returning the saved detail. Stale writes return
  `prompt_changed`. This human configuration write uses compare-and-set,
  outside the permanent work-mutation receipt ledger.
- `POST /projects/{project_id}/prompts/{prompt_id}/render` accepts optional
  `work_item_id` and `code_review_id`, and returns `project_id`, `prompt_id`, the
  requested context IDs (or null), `content`, source-template SHA-256 `revision`,
  and `prompt_revision`. The last field is the decimal closeout revision for
  `job-completion-report` and null for other prompts. It accepts the eight library
  IDs plus `priority-rubric`. This is the shared safe read behind MCP `get_prompt`
  and the `resume_work` MCP prompt; it does not claim work or invoke an LLM.

Settings GET additionally accepts an optional `work_item_id` for report macros.
Existing settings prompt fields remain a file-backed wire interface. Each
template PATCH must be submitted separately from other settings fields.

## Canonical work-item routes

Base path: `/projects/{project_id}/work-items`.

- `POST /` creates one work item, its initial context checkpoint, and optional
  initial relationships atomically, returning `WorkCreation` (201).
- `GET /` browses or searches `WorkSearchHit` rows, grouping aliases under
  their canonical root by default.
- `GET /{work_item_id}` returns `WorkItemDetailRead`, containing the exact
  `WorkItemRead`, an explicit canonical projection, current `readiness`, and
  `lease_settings: {default_minutes, minimum_minutes, maximum_minutes}`.
  `?status_only=true` returns `WorkStatusRead` containing only `work_item_id`,
  `project_id`, `status`, `version`, `readiness`, and `lease_settings`. It contains
  no authored prose or history, so cold reviewers may use it before findings freeze.
  `WorkContext` also includes the current project `lease_settings`.
- `PATCH /{work_item_id}` performs a version-protected work identity or
  lifecycle edit.
- `POST /{work_item_id}/defer` is the human control-plane action that parks
  Pending work outside the agent queue.
- `POST /{work_item_id}/move` relocates the same versioned work identity to a
  different project without changing its lifecycle status.
- `POST /{work_item_id}/delete` soft-deletes version-protected work and
  returns `DeletionResult`.
- `GET /{work_item_id}/checkpoints` returns a stable checkpoint page.
- `POST /{work_item_id}/checkpoints` appends an immutable `context` or
  `progress` checkpoint (201).
- `GET /{work_item_id}/context` returns bounded `WorkContext`.
- `GET /{work_item_id}/gates` cursor-pages exact request/answer history, including
  retained decisions after soft deletion.
- `GET /{work_item_id}/gates/{gate_id}/context` returns the exact unresolved-gate
  review context without placing the gate ID in a query string.
- `POST /{work_item_id}/gates` atomically requests human input (201).
- `POST /{work_item_id}/gates/{gate_id}/resolve` records one immutable human
  answer and its reviewed context revision.
- `GET /{work_item_id}/events` pages the immutable event timeline.
- `POST /{work_item_id}/events` appends one client-authored `progress` event
  (201); every authoritative event type is server-reserved.
- `POST /{work_item_id}/complete` atomically adds a completion checkpoint and
  marks Pending work done.
- `POST /{work_item_id}/claim` atomically acquires or replays an expiring lease.
- `POST /{work_item_id}/claim-and-recall` acquires/replays the lease and returns
  bounded context inside the same transaction.
- `POST /{work_item_id}/renew-claim` renews an unexpired matching capability.
- `POST /{work_item_id}/release-claim` releases a matching retained capability.
- `GET /{work_item_id}/relationships` pages immediate adjacent graph facts.
- `GET /{work_item_id}/children` pages subtree-aware direct child branches.
- `POST /{source_work_item_id}/merge` permanently merges that reviewed source
  root into one reviewed destination root and returns `WorkMergeResult` (201).
- `GET /projects/{project_id}/human-attention` cursor-pages unresolved gates and
  their work summaries; `limit=0` returns the exact text-free count.
- `POST /projects/{project_id}/duplicate-suggestions` compares one transient
  creation draft and returns canonical-grouped evidence without creating a
  receipt or domain event.

Fresh checkpoint and progress-event appends with an active implementation
`lease_token` renew that same lease atomically. The server captures database time
after locking the lease and sets expiry to that time plus the last granted
duration, clamped to the current project minimum/maximum. The existing
`lease_renewed` project activity entry
records the change. MCP `append_event` now accepts the optional `lease_token`
argument, as `add_checkpoint` already does. Token-free appends and exact permanent
receipt replays do not renew a lease. Invalid, expired, or review-purpose tokens
reject the fresh write; transaction failure rolls back both progress and renewal.
Response shapes remain unchanged and never include the token. Current expiry is
available through ordinary work context/readiness reads. Use `renew_claim` when
no new progress needs recording. Ordinary work edits do not renew ownership.

There are no checkpoint update/delete routes. PostgreSQL also rejects direct
`UPDATE` and `DELETE` against checkpoint rows.

There are no event update/delete routes. PostgreSQL rejects direct event
`UPDATE` and `DELETE` statements.

Current work-item responses never return `open`. Immutable event readers still
accept historical `open` snapshots written before migration `0012`; new events
use `pending` and `deferred`.

### Moving work between projects

`POST /projects/{source_project_id}/work-items/{work_item_id}/move` accepts:

```json
{
  "target_project_id": "22222222-2222-4222-8222-222222222222",
  "expected_version": 7,
  "actor": {
    "actor_client": "dashboard",
    "actor_session_id": "opaque-dashboard-session"
  },
  "client_operation_id": "33333333-3333-4333-8333-333333333333"
}
```

It returns `{source_project_id,target_project_id,preserved_status,work_item}`.
The returned work item has the same UUID, the requested target project, the
unchanged stored lifecycle status, and `version=expected_version+1`. An expired
retained lease is preserved, so the derived Dropped display state is preserved
too. An active lease, an unresolved human gate, duplicate membership, an
immutable duplicate alias, an unsealed legacy terminal report, or an unsealed
legacy Done episode prevents the move. Source and target must differ and both
projects must exist.

The receipt is permanently scoped to the source project and replays before
fresh source visibility checks. An exact same-key retry therefore returns its
stored result after the item has left the source. Fresh execution locks both
projects in UUID order, advances the work once, records one immutable
`work_item_moves` fact, and appends paired `work_moved` events to the source and
target activity streams. Existing events, resolved gates, completion evidence,
reports, and report provenance keep their original project-at-fact; per-work
history reads authorize the item's current project and then follow its stable
UUID across those historical facts. Relationships keep their stable IDs and
immutable recording projects; moving an endpoint simply makes the edge
cross-project.

Move is exposed only by this REST endpoint and the dashboard's protected
browser mutation. The MCP tool catalog and Claude plugin skills do not expose a
move write.

### Work-item requests

Fresh work creation requires top-level `tags`: existing catalog names chosen
after reading `list_tags`, or explicit null when none apply. Tag definitions are
human-managed; see [work tags](work-tags.md). Checkpoint tags are historical only.

`WorkItemCreate`:

```json
{
  "discovered_from_work_item_id": "11111111-1111-4111-8111-111111111111",
  "tags": null,
  "title": "Investigate stale cache entries",
  "summary": "Cached state survives invalidation after a branch switch.",
  "priority": 40,
  "status": "pending",
  "initial_checkpoint": {
    "prompt": "Exact complete cold-session context",
    "source_client": "claude-code",
    "source_session_id": "opaque-session-id",
    "source_model": null,
    "source_session_url": null,
    "repository_branch": "feature/cache",
    "verified_against": "abc1234",
    "affected_paths": ["app/services/**", "tests/test_cache.py"],
    "tags": [],
    "source_metadata": {}
  },
  "initial_relationships": [
    {
      "type": "discovered-from",
      "direction": "outgoing",
      "other_work_item_id": "11111111-1111-4111-8111-111111111111",
      "context_checkpoint_id": "22222222-2222-4222-8222-222222222222"
    }
  ]
}
```

`initial_relationships` is optional and contains at most ten entries expressed
relative to the new work item: `{type, direction: incoming|outgoing,
other_work_item_id, context_checkpoint_id?}`. The counterpart may belong to
another project. An initial `discovered-from` must be outgoing and cite a
checkpoint on its existing originating target. An
incoming `parent-child` makes the existing counterpart the parent; an incoming
`blocks` makes it the prerequisite. The request also accepts the optional
top-level `client_operation_id`. Work, checkpoint, and every requested edge
commit or roll back together, and relationship creator provenance is copied
from the supplied initial checkpoint.

Fresh `duplicate-of` initial relationships are rejected with
`409 duplicate_merge_required`; only `merge_work` may create new duplicate
evidence. The request shape still parses the literal so a completed pre-0016
`create_work` receipt can dispatch to the backend and replay before that
current-state guard.

`status` may initially be `pending`, `wont-do`, or `promoted`, never
`deferred` or `done`. Priority is an integer from 0 through 100 and defaults to
0.

`WorkItemPatch` contains `expected_version` and at least one of `title`,
`summary`, `priority`, or `status`. It may move Pending work to
`wont-do`/`promoted`, return Deferred or terminal work to `pending`, and cannot
set `deferred` or `done`. It may contain `lease_token`; a transition from
Pending to `wont-do` or `promoted` requires the matching token while an
unexpired lease exists and removes that lease atomically. Identity-only edits
remain version-controlled and do not require a token.

`WorkDeferralCreate` is
`{expected_version, actor?, client_operation_id?}`; actor is required when
the operation ID is present. The dedicated defer route is exposed to the
same-origin dashboard but deliberately absent from the agent MCP surface. It
accepts only Pending work, rejects an active lease with
`lease_held`, clears an expired retained lease, sets `deferred`, and increments
the work version atomically. Deferred work is excluded from ready discovery and
cannot be claimed or completed. A human can return it to Pending in the
dashboard; an agent may request the same `deferred -> pending` transition only
when the current human instruction explicitly asks it to work on that item.

`WorkItemPatch` also accepts optional top-level `client_operation_id` and nested
`actor: {actor_client, actor_session_id, actor_model?}`. Actor provenance is not
an editable work field: a patch containing only `expected_version` and `actor`
is rejected and cannot consume a version. Canonical MCP/dashboard callers send
both; actor is required when the operation ID is supplied. An unkeyed direct
REST caller may omit actor and emits an unattributed event.
`WorkDeletionCreate` accepts `expected_version`, optional `lease_token`,
optional `client_operation_id`, and the same nested `actor`. The token is
optional for unleased work and required when a lease is active. Actor is
required for a keyed operation, while omission remains valid for unkeyed direct
REST and is recorded as unattributed provenance.
Deletion returns `active_relationships` until every adjacent edge is removed.
An unresolved human gate independently returns `work_gated` for deletion and
for any transition to `done`, `wont-do`, or `promoted`; identity edits,
deferral, and restoration to Pending preserve the gate.
Successful deletion removes a matching lease and returns body-bearing JSON:

```json
{
  "deleted": true,
  "project_id": "...",
  "work_item_id": "...",
  "version": 3
}
```

### Checkpoint requests

Every checkpoint payload contains exact nonblank `prompt`,
`source_client`, and `source_session_id`, plus optional `source_model`,
`source_session_url`, `repository_branch`, `verified_against`, `affected_paths`,
`tags`, and `source_metadata`. Prompt text and path order/spelling/case are not
stripped or rewritten. Tags are
normalized, de-duplicated, and capped at 20; metadata must be a JSON object no
larger than 16 KiB. The append request additionally accepts optional top-level
`client_operation_id`.

`affected_paths` is an ordered declaration of version-control paths on which
the checkpoint's assertions depend—not merely files the author changed. It has
at most 64 exact, case-sensitive entries, 512 ASCII bytes per entry, and 16,384
bytes in total. Components permit only `A-Z a-z 0-9 . _ @ + = , ~ - *`, `/` is
the only separator, `*` spans bytes within one component, and `**` is valid only
as a complete component. Empty, dot/dot-dot, absolute, drive, UNC, whitespace,
non-ASCII, shell-syntax, raw pathspec-magic, and duplicate entries are rejected.
A literal names one file or gitlink; directory scope is written `directory/**`,
and `**` means every eligible repository path.

A non-empty declaration requires a non-null hex `verified_against` commit the
caller actually inspected. Omission and explicit `[]` both mean no dependency
scope was declared; they never mean that the entire repository was checked or
that nothing changed. Their canonical request fingerprints and response form
omit the property. Non-empty lists serialize in supplied order and participate
in receipt fingerprinting and response/request coherence. A response containing
an explicit empty array is noncanonical. Historical receipt request hashes and
stored response bodies therefore remain byte-for-byte unchanged at contract
version 1.

The append route adds `kind: "context" | "progress"`, defaulting to
`context`. Callers cannot append `completion` through this generic route.
Appending changes work activity time but not its version and remains allowed on
terminal work. An optional `lease_token` is validated when supplied but is not
required; checkpoint append records an observation and never acquires, steals,
or renews ownership.

Completion accepts:

```json
{
  "expected_version": 2,
  "job_completion_report": {
    "summary": "The requested change is complete and ready for review.",
    "fyi_items": [],
    "prompt_revision": "1"
  },
  "checkpoint": {
    "prompt": "What changed, verification observed, and remaining considerations",
    "source_client": "claude-code",
    "source_session_id": "opaque-completing-session",
    "tags": [],
    "source_metadata": {}
  },
  "lease_token": "opaque-capability-when-active",
  "client_operation_id": "55555555-5555-4555-8555-555555555555"
}
```

Only current `pending`, unblocked, ungated work can complete. Any other lifecycle
state returns `work_not_pending`, a stale expected version returns
`version_conflict`, an unresolved incoming blocker returns `work_blocked`, and
an unresolved human gate returns `work_gated`.
An active lease requires the matching token, and successful completion removes
the lease in the same transaction. An expired lease is not ownership;
presenting its stale token returns `lease_expired`.

### Lease requests and receipts

Both claim routes accept this strict JSON body:

```json
{
  "holder_client": "claude-code",
  "holder_session_id": "opaque-current-session",
  "claim_request_id": "client-generated-unique-attempt-id",
  "lease_minutes": 15,
  "session_transcript": null
}
```

Claims and renewals accept optional `lease_minutes`. Omission uses the current
project default; an explicit value is granted exactly when it lies within the
current project minimum and maximum (inclusive). Otherwise the server returns
`lease_minutes_out_of_range`. The server computes expiry from database time;
callers never supply an absolute timestamp. The first lease may use any allowed
duration. Skills recommend the Default for startup and investigation, then an
estimate of remaining session time for later requests. Changes to project settings
leave active expiry timestamps unchanged and apply to fresh claims and renewals.
`MNEMONIC_LEASE_TTL_SECONDS` is retired. A successful claim returns `ClaimReceipt`:

```text
work_item_id, holder_client, holder_session_id, claim_request_id,
acquired_at, renewed_at, expires_at, lease_token
```

The token is a server-generated 256-bit URL-safe capability. It is returned
only by claim/replay and renewal, and accepted only in JSON bodies. It never
appears in URLs, ordinary work/search/context models, resources, errors, logs,
or browser data. `claim-and-recall` returns a `ClaimAndRecall` object containing
the `ClaimReceipt` under `lease` and bounded `WorkContext` under `context`.

While retained and active, an identical holder/session/request replay returns
the retained token and timestamps without extending expiry, even if a blocker was
added or project lease settings changed after acquisition. Preserve the exact
`lease_minutes` argument (including omission) across claim retries; changing it
for the same active claim returns `claim_request_mismatch`. A different tuple returns `work_blocked` when an
unresolved blocker also exists and otherwise `lease_held`. Once that retained
request has expired, the identical
request returns `claim_request_expired`; a new request ID can replace the row
and acquire a fresh lease. This is bounded lost-response recovery, not general
idempotency.

Both claim routes also accept the optional strict boolean `force` (default
`false`). For a token lost during context compaction, first replay the original
claim if all exact arguments are available. Otherwise inspect current status and
holder metadata, confirm that no other active session is working on the same
item, and use `force=true` with a new `claim_request_id`. This confirmation is
agent guidance; the server permits replacing another session's active lease.
Force atomically rotates the token and generation and starts a new duration.
The old token can no longer renew, release, complete, or perform protected work
mutations. Force allows claiming otherwise eligible work with unresolved human
gates, including when the prior lease expired, was released, or never existed.
The questions remain unresolved, the item stays Waiting and outside ready
discovery, and gated completion, terminal transitions, and deletion remain blocked.
Blockers, lifecycle, canonical identity, review scope, transcript validation, and
duration bounds still apply. No additional execution authority is granted.

Preserve `force` and every argument on uncertain retries. An identical active
force request returns its current receipt without another rotation or extension.
Changing arguments returns `claim_request_mismatch`. Migration `0048_force_claims`
retains force request fingerprints and generation IDs in `work_force_claims`,
independently of the current lease. After release, expiry, or replacement, the
same force request returns `claim_request_expired`; it cannot take back a later
lease. Journal entries contain no capability tokens and are included in project
backups. Downgrade is refused while force requests are retained. No new tools,
work-event types, or protected mutation receipt kinds are introduced.

`renew-claim` accepts `{"lease_token": "...", "lease_minutes": 30}` (duration
optional) and requires a matching unexpired row. Renewal replaces expiry with
database time plus the requested duration; it does not add time to the old expiry. It returns the same token/request ID with database-timed renewal
and expiry values. `release-claim` accepts
`{lease_token, client_operation_id?,
actor?: {actor_client, actor_session_id, actor_model?}}`.
Canonical clients supply the operation ID and release actor; actor is required
when the ID is present. A token-only unkeyed direct REST release is valid and
recorded as unattributed. The retained holder appears only as the
released capability subject, never as the event actor. Release deletes a
matching retained row even after expiry. An absent row returns
`{work_item_id, released: false}`.
A different active replacement returns `lease_token_mismatch`; a different
expired row remains untouched and also returns `released: false`.

The dashboard-only, token-free Pending route sits beside those capability routes:

- `POST /projects/{project_id}/work-items/{work_item_id}/return-to-pending`
  accepts `{expected_version, expected_lease_state, expected_active_lease,
  actor}`. Active requires the exact five-field public lease the person
  reviewed; Dropped requires null. The row is locked before comparison, so a
  renewed or replacement lease fails with `409 lease_state_changed` instead of
  being cleared. Success returns `{work_item_id, released}`.

This route does not enter the durable receipt ledger. Returning an already-cleared
item is a convergent `released: false` no-op. A release emits the normal
`work_released` event with the asserted dashboard actor. This
is human-decision provenance under the shared bearer boundary, not a signed
identity.

Lease acquisition, replay, renewal, and release do not change work version or
`updated_at`. Only Pending work can be claimed. Deferred work stays outside
autonomous discovery and claim paths until a human returns it to Pending or
explicitly directs an agent to do so. Pending visible work is eligible for a
new or replacement claim only when no unexpired lease, no unresolved incoming
`blocks` edge, and no unresolved human gate exists. Exact active claim replay,
renewal, and release remain available after a gate is requested; gating does not
revoke a capability already issued.
Only a blocker source in `done` resolves that edge; `wont-do` and `promoted` do
not. A blocker added after acquisition makes work both active and blocked
without revoking the retained lease.

### Search and pagination

Work list/search accepts:

| Key | Contract |
| --- | --- |
| `q` | optional text, at most 500 characters |
| `semantic` | false by default; true opts into hybrid retrieval |
| `status` | `pending` by default; one lifecycle status, `active`, `to-review`, `dropped`, or `all` |
| `sort` | `updated` by default; `updated`, `created`, or `priority`, descending |
| `tag` | matches any checkpoint |
| `source_client` | matches any checkpoint |
| `source_session_id` | matches any checkpoint |
| `view` | `full` by default; `roots` for structural root browsing |
| `duplicate_scope` | `canonical` by default; `aliases` or `all` only for explicit audit |
| `canonical_work_item_id` | optional root UUID, valid only with `aliases` or `all` |
| `limit` | 30 by default, maximum 100 |
| `offset` | 0 by default |

`active` and `dropped` are derived lease filters, not lifecycle statuses. Both
match Pending work: `active` requires an unexpired lease, while `dropped`
requires a retained lease whose expiry has passed. The `pending` filter means
Pending work with no retained lease, keeping Pending, Active, and Dropped
visually distinct. `deferred` is a persisted lifecycle filter, and `all`
includes every lifecycle and lease state. Dropped work records an unexpectedly
terminated session; it has no active owner and may be ready for a new claim.

`to-review` matches Done work with a requested code review or a pending originating-session
review recommendation. These items use `readiness.display_state=to-review` in normal work
summaries, hierarchy cards, relationships, and context; the `done` filter excludes them.
The state persists while a reviewer holds a lease and after that lease expires. Completing
the review or declining the recommendation returns the item to Done; explicit reopening
supersedes the obligation and returns it to Pending. Stored implementation status and
completion evidence remain Done until reopening. This derived state adds no mutation or
migration and does not change implementation readiness or dependency resolution.

`duplicate_scope=canonical` omits aliases as independent rows and groups matches
from every visible member under its current root before offset pagination.
`duplicate_scope=aliases` returns only retained aliases, while `all` returns
roots and aliases separately. `canonical_work_item_id` narrows the latter two
scopes to one group and must itself name a visible root. Hierarchy
`view=roots` permits only `duplicate_scope=canonical`.

Blank `q` uses the selected ordering: most recently updated, most recently
created, or highest priority first. Updated time breaks priority ties. IDs
provide deterministic final tie-breaking. A nonblank query searches weighted work
title/summary, checkpoint text, and literal IDs/provenance/tags without
duplicating work rows. Lexical `total` is the number of matching work items.
Hybrid `total` retains the full lifecycle/metadata-qualified candidate count;
relevance controls its page order, with the selected sort as a deterministic
tie-breaker. Search results never contain prompt or
source-metadata bodies.

Opt-in semantic search shares a bounded process-wide model pool with duplicate
suggestions. Defaults are two independent models, one native thread per model,
eight FIFO waiters, and up to five seconds of waiting per embedding call. Capacity
is owned only during native calls; query inference runs before the database snapshot.
A full queue or expired capacity wait returns typed 503
`semantic_unavailable`; clients can retry as lexical search. Existing-work
semantic text is SQL-bounded to the first 1,500 initial-prompt characters and a
1,500-character tail across later checkpoints. Derived cache refresh occurs in
a separate post-snapshot transaction, skips locked work rows, and bounds cache
lock and statement waits; a bounded cache timeout retains the computed ranking.

`view=full` returns flat `WorkSearchHit` pages. Each hit has `summary`, the
returned root or explicitly scoped member's full `WorkSummary`, and
`matched_member`, the exact member whose stored text supplied that match. A
blank-query row matches itself. The pointer is retrieval evidence, not merge
authority and not permission to substitute its ID. Each summary carries a
bounded root-to-parent `ancestor_path` plus an `ancestor_path_truncated` flag.
A nonblank `q` requires `full`.
`view=roots` forbids free-text search and returns
`HierarchySummary` root branches. Root filters are subtree-aware: a structural
root remains when it or any descendant matches, and `total` counts qualifying
roots rather than descendants.

Checkpoint list accepts `order=oldest|newest`, `limit` up to 100, and
`offset`. Context accepts `recent_limit`, default 5 and maximum 20.
Child pages inherit `status`, `sort`, `tag`, `source_client`, and `source_session_id`,
with `limit` defaulting to 50 (maximum 100) and `offset=0`; totals count
qualifying direct child branches. Relationship pages use the filters documented
in the relationship contract below.

### Duplicate suggestions

`POST /projects/{project_id}/duplicate-suggestions` accepts exactly:

```json
{
  "title": "Verify backup restoration",
  "summary": "Check that the backup restores durable work.",
  "initial_prompt": "Restore into an isolated database and verify the selected records.",
  "tags": ["backup", "verification"],
  "exclude_work_item_id": null,
  "limit": 5
}
```

Text and tag limits and normalization match the valid creation fields. `tags`
defaults to `[]`, `exclude_work_item_id` to `null`, and `limit` to 5 with a
maximum of 10. No provenance, operation UUID, lease token, relationship,
canonical choice, create flag, unknown field, or silent truncation is accepted.
An exclusion must name visible same-project work and removes its complete
canonical group.

The strict response is:

```text
DuplicateSuggestionPage {
  items: [{
    canonical_work: {
      work_item_id, title, summary, status, updated_at,
      duplicate_member_count
    },
    matched_member: {id, title, status},
    rank,
    signals: [exact_title | lexical | semantic]
  }],
  limit,
  mode: hybrid_full | hybrid_shortlist | lexical,
  semantic_available,
  semantic_scope: full_project | lexical_shortlist | unavailable,
  composition_version,
  exact_title_group_total,
  omitted_exact_title_group_count
}
```

Ranks are contiguous from one; roots are unique; signals use the displayed
closed order with no duplicates. The mode, semantic availability, and scope
must agree. The candidate summary exposes no readiness, checkpoint body or
provenance, lease holder/session, gate detail, raw score, vector, merge control,
or operation capability. Candidate titles and summaries are returned exactly
as stored, including boundary whitespace; create-draft trimming and
normalization are not reapplied to retained work.

Selection is `duplicate-suggestion-v1`. The immutable PostgreSQL-17 title key
applies NFKC, trims and collapses POSIX whitespace, and lowercases under C
collation. All visible members participate in the indexed exact-title lane;
canonical groups reserve result slots before other lanes and exact total/omitted
counts describe the global lane. Weighted lexical search uses title, summary,
the 30 most-recent distinct normalized tags (chosen by latest checkpoint
occurrence and emitted lexicographically), the first 1,500 characters of the
initial prompt, and a SQL-bounded 1,500-character tail from later checkpoints,
then retains at most 200 non-exact groups. Optional local
`BAAI/bge-small-en-v1.5` rank uses RRF K=60 with lexical weight 3.0 and groups
before the public limit. The cache version includes `tags=recent-30` alongside
the composition, title-key, model, dimensions, text bounds, and rank weights.

Full semantic scope is reported only for a project of at most 10,000 visible
members when all current vectors are cached. Otherwise semantic work is limited
to the lexical shortlist and at most 128 missing vectors. The process-wide
model pool is shared with ordinary semantic search. Each embedding call waits
within the configured queue bound and remaining request deadline. Capacity,
model-load, inference, or vector failure returns deterministic lexical 200.
Completed ranking survives a derived-cache failure and reports it separately.
Database/system failure returns the typed 503.

One absolute 45-second response deadline begins before request admission and body
handling. Internal work reserves response time, retaining lexical results before
inference and completed ranking before cache publication. Expiry returns the
retained result, or typed unavailable if snapshot capture has not finished;
workers retain permits until actual completion. The MCP adapter has a separate
50-second ceiling, pinned below the client's default 60-second timer by a
cross-package test. See [response deadlines](duplicate-suggestion-deadlines.md).
The PostgreSQL-17 snapshot transaction sets
transaction, statement, and lock timeouts from the remaining route budget.
Existing-work cache updates occur afterward in a separate digest-checked
transaction, skip locked work rows, and cap cache lock waits at 50 ms within
that remaining budget. A cache-row lock timeout preserves completed ranking
without extending the transport deadline. The draft vector and result are never
persisted. The request creates no work, relationship, event, receipt,
version/activity change, or live invalidation.

### Ready-work discovery

`GET /projects/{project_id}/ready-work` accepts exactly `min_priority` (default
0), normalized exact `tag`, direct `parent_work_item_id`, `limit` (default 30,
maximum 100), and nonnegative `offset`. An unknown/cross-project parent returns
the same `work_item_not_found` 404 as other project-scoped work lookups.

A returned item is visible canonical `pending` work with no active lease, no
unresolved incoming `blocks` edge, no enforced dependency deadlock, and no unresolved human gate at one captured
database time. An alias is never ready. Only a blocker in `done` is resolved. A resolved gate no longer affects
readiness; its answer remains in gate/event history and bounded recall.

The exact order is `priority DESC, created_at ASC, id ASC`. `total` is the exact
filtered ready count from the same statement as the page. Offset pages are one
statement snapshot but can shift after concurrent claims, graph/lifecycle
changes, or new work; clients restart from zero when completeness matters.

The strict `ReadyWorkPage` reuses only `WorkSummaryMinimal`: compact work
identity, priority/version/activity time, checkpoint count, and a
`display_state` of `pending` or `dropped`. It never contains summary,
checkpoint/body/source
metadata, readiness internals, active-holder identity, or capabilities.

Ready discovery is advisory. It is separate from lexical/semantic retrieval,
does not reserve work, and cannot bypass the atomic readiness recheck performed
by `claim_work` or `claim_and_recall`.

### Phase 11 response shapes

`WorkItemRead` contains:

```text
id, project_id, title, summary, status, priority, initial_checkpoint_id,
version, created_at, updated_at
```

The exact detail route wraps that unchanged, receipt-bearing shape as
`WorkItemDetailRead={work_item,canonical}`. `CanonicalWorkProjection` contains
`is_duplicate`, nullable `direct_destination`, `canonical_work_item`, `path`,
and `duplicate_member_count`. Pointers contain only `id`, `title`, and stored
`status`. A root points to itself with no direct destination and an empty path;
an alias path begins with its direct destination, ends at its current root, and
has at most 50 hops. The member count excludes the root itself.

`CheckpointRead` contains:

```text
id, work_item_id, kind, prompt, source_client, source_session_id, source_model,
source_session_url, repository_branch, verified_against, tags, source_metadata,
migration_origin, legacy_record_id, created_at
```

It additionally contains optional `affected_paths` when and only when the
stored declaration is non-empty. Historical and newly explicit-empty values are
represented by property absence. Full create/add/complete responses, checkpoint
history, and bounded context preserve a non-empty list exactly.

`CheckpointPointer` omits prompt, source session URL, and source metadata. It
retains compact source/session/model, repository, tag, migration, kind, ID, and
time fields. It also omits `affected_paths`; search, hierarchy, relationships,
gates, readiness, events, embeddings, suggestions, and cache identity remain
scope-free. A compact pointer must be followed by a full recall before a local
freshness assessment.

### Repository freshness boundary

The REST API and MCP adapter validate, persist, authorize, and transport only
the caller's declaration. They accept no repository root, changed-path result,
or freshness state; expose no assessment endpoint or tool; execute no Git or
filesystem command; and persist no assessment. Project `repository_url` and
checkpoint `repository_branch` are display context, not repository identity or
revisions to resolve.

The installed plugin alone may compare a governing full checkpoint with the
explicitly selected current local workspace. Its advisory result is
`unchanged`, `changed`, or `indeterminate`. “Unchanged” means only that two
bounded, stable sweeps observed no relevant eligible Git change under all
required preconditions. It does not prove that the checkpoint is semantically
correct, current, verified, safe, or authorized. `changed` and `indeterminate`
require reinspection before relying on the checkpoint; no result changes work,
gates, claims, readiness, versions, events, or receipts.

`WorkSummary` contains `work_item`, `checkpoint_count`, `ancestor_path`,
`ancestor_path_truncated`, `current_context` as a pointer, and `readiness`.
`WorkSummaryMinimal` contains only a `work_item` pointer (`id`, `title`,
`status`, `priority`, `version`, `updated_at`), `checkpoint_count`, and
`display_state`.
The ancestor path is root-to-parent for every full flat result and empty only
for a structural root; hierarchy root/child summaries keep their documented
empty compact-summary path. `Readiness` contains lifecycle, terminal, active,
dropped, blocked, and ready booleans, unresolved blocker and human-gate counts,
`is_gated`, `is_duplicate`, `canonical_work_item_id`, display state, and an
optional safe active lease. An alias has `is_ready=false`; display precedence
is duplicate, To review for Done work with an outstanding review obligation,
deadlocked (for nonterminal work), other non-Pending lifecycle, waiting, blocked,
active, dropped, then Pending;
independent flags remain authoritative because gated, lease, and blocked facts
can overlap.

`LeasePublic` contains only holder client/session and acquired, renewed, and
expiry timestamps. `Readiness.active_lease` uses that safe projection and never
contains request ID or token. Its independent `has_active_lease`, `is_ready`,
and lifecycle fields remain authoritative.

`WorkCreation` contains `work_item`, `initial_checkpoint`, and the exact
`initial_relationships` edges created in the transaction (empty when omitted).

`WorkContext` contains:

```text
work_item
merge_review_revision
canonical
duplicate_members
duplicate_member_total
omitted_duplicate_member_count
initial_checkpoint
current_context
current_context_is_initial
recent_checkpoints
checkpoint_total
omitted_checkpoint_count
unresolved_gates
unresolved_gate_total
omitted_unresolved_gate_count
recent_resolved_gates
resolved_gate_total
omitted_resolved_gate_count
recent_events
event_total
omitted_event_count
pre_phase5_history_may_be_incomplete
readiness
incoming_relationships
outgoing_relationships
undirected_relationships
relationship_counts
omitted_relationship_counts
duplicate_merge_eligibility
```

`current_context` is the newest context-kind checkpoint, not the newest
progress or completion record. It is `null` when that checkpoint is the initial
one, in which case `current_context_is_initial` is `true` and the client reads
`initial_checkpoint`; no checkpoint body is ever serialized twice. Recent
checkpoints are chronological and exclude the initial/current IDs.
`checkpoint_total` counts the whole history and `omitted_checkpoint_count`
counts what this payload left out. Context returns at most 20 unresolved gates
and 20 recent resolved gates, with exact totals and omitted counts. The nested
`GET .../gates/{gate_id}/context` route guarantees its unresolved gate is
present in the bounded gate slice for a one-snapshot human review; ordinary
context accepts no focus-ID query. Page complete paired decisions through the
dedicated gate-history route. In ordinary bounded context, each immediate
relationship list contains at most 100 pointer-only counterparts,
`relationship_counts` covers all adjacent edges by direction, and
`omitted_relationship_counts` identifies what was not materialized. The
`merge_review_revision` contains positive `work_version`, non-null newest
context-checkpoint ID, and positive committed work-event count. Context returns
at most 20 alias pointers, placing the requested alias first when applicable,
with exact total and omission count. `duplicate_merge_eligibility` reports
source incident block count, incident parent-child count, unresolved-gate fact,
and `source_lease_state=none|expired|active`. The valid nested
review route is the deliberate exception: that same one-statement review
materializes every adjacent relationship, so drift review cannot be prepared from an omitted edge. Focused response size therefore grows with focal
work-item degree and clients must request it only for explicit human review;
invalid or resolved gate IDs are rejected.

`HierarchySummary` contains `summary` (a compact `WorkSummary`),
`self_matches_filter`, `has_matching_descendants`, and `presentation`. Root and
child summaries have empty ancestor paths. The flags distinguish a direct
filter match from an ancestor retained only to navigate to a matching
descendant. `presentation` contains exact direct-child and strict-descendant
counts; blocked, active, completed, and discovered descendant counts; an
inclusive branch unresolved-human-gate count; `branch_merged_duplicate_count`;
`is_discovered_work`;
`discovered_from_parent`; and the earliest active descendant lease expiry. All
fields come from one database statement and one database-time snapshot.

Offset pages contain `items`, `total`, `limit`, and `offset`. Human-attention
and per-work gate-history pages instead contain `items`, `total`, `limit`, and
`next_cursor`.
`WorkCompletionRead` contains `work_item`, `checkpoint`, and optional
`completion_evidence`. The evidence field is absent when no child rows exist;
it is never `null` and never an object with two empty families. A present object
always includes both `verification_results` and `artifact_references`, using
`[]` only for its empty family.

## Structured completion evidence

`POST /projects/{project_id}/work-items/{work_item_id}/complete` extends the
existing strict request with:

```json
{
  "expected_version": 7,
  "job_completion_report": {
    "summary": "The requested change is implemented and its backend checks passed. It is ready for review.",
    "fyi_items": [],
    "prompt_revision": "1"
  },
  "checkpoint": {
    "prompt": "Implemented and verified the requested change.",
    "source_client": "codex",
    "source_session_id": "opaque-current-session",
    "verified_against": "7ad62e4",
    "affected_paths": ["backend/**"],
    "tags": [],
    "source_metadata": {}
  },
  "client_operation_id": "11584ccf-c787-4c6a-bb89-a69a02c1554d",
  "completion_evidence": {
    "verification_results": [
      {
        "verification_type": "command",
        "name": "Backend tests",
        "outcome": "passed",
        "summary": "The PostgreSQL-backed suite passed without skips.",
        "command": "uv run pytest -q",
        "exit_code": 0,
        "observed_at": "2026-09-04T18:01:02Z",
        "observed_at_commit": "7ad62e4"
      }
    ],
    "artifact_references": [
      {
        "artifact_type": "pull_request",
        "label": "Reviewed change",
        "reference": "https://github.com/example/mnemonic/pull/123"
      }
    ]
  }
}
```

Omitting `completion_evidence`, supplying `{}`, or supplying only omitted/empty
arrays all canonicalize to field absence. Explicit `null` for the outer field,
either array, or any optional evidence value is invalid. Non-empty evidence has
1–20 total children and at most 32,768 charged UTF-8 string bytes. Order,
spelling, case, and internal whitespace are fingerprinted and preserved except
that a valid `observed_at` is emitted as the same instant in canonical UTC.

Verification is a strict discriminated union. Both `command` and `observation`
records require `name`, `outcome`, and `summary`; outcome is `passed`, `failed`,
`inconclusive`, or `skipped`. A command cannot be `skipped`: `passed` requires
`exit_code=0`, `failed` requires a nonzero signed 32-bit exit code, and
`inconclusive` omits the exit code. Observations forbid command fields.
`observed_at` is an exact bounded RFC 3339 timestamp and
`observed_at_commit`, when supplied, is 7–64 lowercase hexadecimal characters.

Artifact types are `commit`, `pull_request`, `branch`, `test_run`,
`repository_path`, `external_issue`, and `build_artifact`. Commit references
are 7–64 lowercase hexadecimal characters. Repository paths are exact relative
non-glob paths under the Phase 10 safe component grammar. Branches preserve
accepted case and internal whitespace but reject edge whitespace. URL-backed
types require an absolute ASCII lowercase-`https://` URL with a valid host and
no credentials, query, fragment, whitespace, or control characters. Bracketed
IPv6 literals require exact lowercase canonical compressed spelling. Duplicate
`(artifact_type, reference)` pairs within an episode are invalid. No first-party
component dereferences or executes any stored field.

The completion checkpoint, pending-to-done transition, completion event,
evidence children, lease departure, and optional durable receipt are one
transaction. Every child has a server UUID, exact work/checkpoint IDs,
zero-based contiguous family position, and `created_at` equal to the completion
checkpoint time. Exact completed receipt replay returns the original response
without creating another episode. Evidence cannot be inserted, changed,
moved, or deleted separately; correction requires an explicit reopen and later
new completion.

`GET /projects/{project_id}/work-items/{work_item_id}/completion-evidence`
accepts `limit=1..10` (default 10) and an opaque `cursor`. Its strict response is:

```text
work_item_id, work_version, lifecycle_status,
is_duplicate, canonical_work_item_id,
current_completion_checkpoint_id,
as_of_completion_event_id,
items, total, structured_completion_total, limit, next_cursor
```

Each item contains the decimal-string `completion_event_id`, a compact
`completion_checkpoint`, and both evidence arrays. The read returns every exact
completion episode newest first, including pre-0019/evidence-free episodes with
empty arrays. `structured_completion_total` counts episodes having at least one
child; `total` counts every episode at the stable first-page high-water mark.
The current checkpoint pointer is non-null only for visible canonical work that
is presently `done` and owns a completion episode. Work completed before
`0010_work_events` has no episode at all, so the pointer is `null` and `items`
is empty while `lifecycle_status` stays `done`; that is a complete answer, not
an error. An exact alias retains its own history and separately names
its canonical continuation; no redirect or history blending occurs. Soft-deleted
work is concealed from this ordinary read while its evidence rows remain intact
for receipt recovery and operator audit.

The API serializes the entire page before return and rejects a body over
3,145,728 UTF-8 bytes. Every first-party reader requests identity encoding,
rejects any non-identity or malformed `Content-Encoding` before consuming the
body, and incrementally rejects byte 3,145,729 before UTF-8 or JSON parsing.
Generated compact completion request/fingerprint/response/receipt and database
JSON representations remain at most 896 KiB; deployed REST/browser ingress is
independently capped at 1,048,576 raw bytes.

### Sparse, retry, and correction examples

The complete REST request documents
[`completion-with-evidence.json`](../examples/completion-with-evidence.json)
and
[`completion-without-evidence.json`](../examples/completion-without-evidence.json)
show the present and omitted field shapes. The latter contains no
`completion_evidence` member at all; its successful `WorkCompletionRead` also
omits that member. If the first non-empty request has an unknown outcome, send
that exact same body—including the same report, prompt revision, checkpoint, ordered nested evidence,
expected version, lease token if any, and `client_operation_id`—to the same
completion route. An exact retry returns the original response. Do not create
a new UUID or substitute the sparse request.

Correction is a new lifecycle, never an evidence edit. After the first
completion returns work version 8, a protected REST reopen uses a different
intent:

```json
{
  "expected_version": 8,
  "status": "pending",
  "actor": {
    "actor_client": "codex",
    "actor_session_id": "replacement-session"
  },
  "client_operation_id": "696f8c9a-c221-49fb-b61d-e334ee71ae95"
}
```

Its version-9 result can then be completed with the separate sparse request.
The resulting exact history page is
[`completion-evidence-history.json`](../examples/completion-evidence-history.json):
the version-10 current episode has two empty arrays, while the older episode
retains its structured command. Empty arrays assert only that no structured
rows were recorded for that episode.

The equivalent MCP sequence uses the same frozen-intent rule (illustrative
function-call notation; replace every value with facts from the exact work):

```text
first_intent = {
  project_id, work_item_id, expected_version: 7,
  checkpoint: first_checkpoint,
  job_completion_report: report_authored_from_current_settings,
  client_operation_id: "11584ccf-c787-4c6a-bb89-a69a02c1554d",
  completion_evidence: observed_evidence
}
complete_work(first_intent)
complete_work(first_intent)  # exact unknown-outcome retry; no mutation repeats

update_work(
  project_id, work_item_id, expected_version: 8,
  changes: {status: "pending"},
  actor_client: "codex", actor_session_id: "replacement-session",
  client_operation_id: "696f8c9a-c221-49fb-b61d-e334ee71ae95"
)
complete_work(
  project_id, work_item_id, expected_version: 9,
  checkpoint: replacement_checkpoint,
  job_completion_report: replacement_report_from_current_settings,
  client_operation_id: "573d6fe4-5bd0-452c-8400-bc29ee7bf1f7"
)  # completion_evidence omitted
list_completion_evidence(project_id, work_item_id, limit: 10)
```

MCP requires an operation UUID even for the sparse completion. A client that
lost any frozen argument must stop and reconcile safely rather than improvise
a retry.

## Human-gate contract

Only `gate_type="human"` exists. A request is valid only for visible Pending
work, including Pending work with an active or expired retained lease. Agents
must check existing unresolved gates and append any supporting `context`
checkpoint before requesting, because the request anchors the newest context,
work version, and relationship history.

`POST /projects/{project_id}/work-items/{work_item_id}/gates` accepts:

```json
{
  "gate_type": "human",
  "question": "Which rollout policy should this work use? Do not include secrets.",
  "requested_by_client": "claude-code",
  "requested_by_session_id": "opaque-current-session",
  "requested_by_model": null,
  "client_operation_id": "00000000-0000-4000-8000-000000000007"
}
```

`question` is exact nonblank text of 1–4,000 characters. Requester fields are
asserted provenance, not authenticated identity. Direct REST may omit the
operation UUID and then has no retry protection; MCP requires it. Exact
request-known credential or operation-control values in durable gate fields
return sanitized `422 gate_secret_echo`. Gate IDs are public references and
there is no database-wide retained-UUID content scan. This is not universal
secret detection: clients must still keep every credential, capability,
operation UUID, private chain-of-thought, and unnecessary transcript out of a
question or answer.

A new request locks the work, freezes its three-part revision, inserts one
gate with a monotonic `attention_sequence`, appends exactly one
`human_attention_requested` event, advances activity without consuming a work
version, and completes its optional receipt atomically. Completed receipt
replay and UUID conflict handling occur before current-state lookup.

Every `HumanGateRead` contains the latest question and requester provenance, the nested
`requested_context_revision` (`work_version`, `context_checkpoint_id`, and
`relationship_event_count`), status, `current_context_revision`, and four
backend-computed drift booleans. `context_changed_since_request` is the OR of the
work, context-checkpoint, and relationship drift flags. A resolved row
additionally contains the answer, resolver provenance/time,
`resolved_context_revision`, and backend-computed
`context_changed_at_resolution`. The resolution-drift boolean is derived from
the retained requested and resolved revisions rather than independently
persisted. Clients validate these fields and their status-dependent nullability;
they do not reconstruct the server-owned drift values. The response has no
acknowledgement field.

To rewrite an unresolved question, POST to the same `/gates` collection with
`gate_id` and `expected_question_version` together, the complete rewritten
`question`, requester provenance, and a new operation UUID. The response retains
the gate ID and queue position and returns the next `question_version` plus
chronological `previous_questions`. Each prior version retains its exact prose,
author, time, and context anchor. Agents updating related work must also refresh
affected question prose; the server does not generate prose. See
[Needs Attention](attention.md) for the workflow and migration boundary.

`POST .../gates/{gate_id}/resolve` accepts:

```json
{
  "resolution": "Use the staged rollout policy.",
  "expected_question_version": 1,
  "resolved_by_client": "mnemonic-dashboard",
  "resolved_by_session_id": "opaque-dashboard-session",
  "resolved_by_model": null,
  "reviewed_context_revision": {
    "work_version": 3,
    "context_checkpoint_id": "11111111-1111-4111-8111-111111111111",
    "relationship_event_count": 2
  },
  "client_operation_id": "00000000-0000-4000-8000-000000000008"
}
```

`reviewed_context_revision` is required on every resolution, even when no drift
occurred. The dashboard supplies its displayed current revision and
`expected_question_version` (default 1), while the person reads and answers the
current prose. No checkpoint or relationship review is required. Resolution
locks and revalidates both values. Intervening changes return
`409 gate_context_changed` or `409 gate_question_changed` and roll back the new
receipt reservation. The browser preserves the answer draft, refreshes the
question, and uses a new operation UUID on the next submission. Success changes the gate exactly once, appends
one `human_attention_resolved` event, and advances activity without changing the
work version. A resolved gate is immutable; another new intent returns
`409 gate_already_resolved`, while an exact completed receipt replay still
returns its frozen success.

`GET /projects/{project_id}/human-attention` returns unresolved gates in
`attention_sequence,id` order. Each item is exactly
`{gate: HumanGateRead, summary: WorkSummary}` with a current full summary. It accepts
optional `work_item_id`, `limit=0..100`, and opaque `cursor`; `limit=0` accepts no
cursor and returns an exact text-free count (`items=[]`, `next_cursor=null`).
The envelope is
`{items,total,limit,next_cursor}`. Pass `next_cursor` back unchanged. Sequence
allocation happens before commit, so a forward traversal can miss a lower
sequence that commits later; restart once without a cursor before concluding
the queue is drained. A malformed, foreign-scope, or filter-mismatched cursor
returns `422 invalid_cursor`; restart without a cursor.

`GET .../{work_item_id}/gates` accepts `status=all|unresolved|resolved`,
`limit=1..100`, and opaque `cursor`, with the same cursor envelope. It is newest
request first and remains available for an exact retained soft-deleted work ID.
The `all` traversal is stable across state changes; a state-filtered cursor can
be invalidated, in which case restart from the first page.

`GET .../{work_item_id}/gates/{gate_id}/context` accepts only `recent_limit` and
`recent_event_limit`, requires that gate to remain unresolved on visible work,
and returns the complete adjacent relationship review in the same WorkContext
statement. Ordinary context accepts no gate focus query.

An unresolved gate independently makes Pending work `waiting`, excludes it from
ready discovery and ordinary fresh/replacement claims, and rejects completion, terminal
transitions, and deletion with `work_gated`. It does not revoke an existing
lease: exact active replay, renewal, release, checkpoints, progress, identity
edits, deferral/Pending restoration, and relationship changes remain available.
An explicit `force=true` claim may acquire or replace a lease without resolving
the gate; the other claim eligibility checks still apply.
Deferral is an independent human hold; resolving a gate does not automatically
move Deferred work to Pending. Several gates may coexist and every one must be
resolved before waiting ends. Agents cannot withdraw or resolve a gate; if one
becomes moot, they append a visible context checkpoint and a person resolves it
as "No longer needed".

## MCP contract

The catalog is exactly 67 tools:

`search` is the shared safe read over work, artifacts, transcripts and decisions; see
[the request, ranking, facet, pagination and coverage contract](search.md).

Transcript tools: `list_transcripts`, `search_transcript_contents`, `get_transcript`,
`get_transcript_text`, and `download_transcript`. All five are safe reads. Claims
require `session_transcript: {client, path} | null`; agent closeouts require
`subagent_transcripts: [{client, path}, ...] | null`. See [transcripts](transcripts.md)
for indexing dispositions, paging, shared-filesystem limits, settings and rebuild receipts.

Artifact tools: `list_artifacts`, `get_artifact`, `list_artifact_history`,
`authorize_artifact_upload`, `upload_artifact`, `replace_artifact`, `download_artifact`, `delete_artifact`,
`get_artifact_text`, `update_artifact`, and `search_artifact_contents`. The four artifact
writes use retained operation UUIDs and their own durable filesystem recovery receipts.
`download_artifact` requires the current caller's `agent_session_id` and
`actor_client`, forwarded through `X-Artifact-Metadata` on the binary GET.
The download audit records asserted caller context at content opening, not proof
of delivery or authenticated identity. Downloads remain safe reads without an
operation UUID. Old two-argument MCP calls must supply both actor fields; direct
REST/browser attribution remains optional. See [download attribution](artifacts.md#download-attribution).
All eleven tools check the authenticated status endpoint before artifact access.
Enabled results include `artifact_library` with `enabled`, `max_bytes`,
`mcp_transfer_max_bytes`, `effective_upload_max_bytes`, and an explicit explanatory
message. The effective new MCP upload maximum is the smaller of the configured
limit and the 64 MiB decoded MCP transfer ceiling. Disabled calls fail explicitly;
unavailable or malformed status is not treated as an empty library or permission
to proceed. Search checks availability, then returns structured Tantivy matches.
`search_artifact_contents(project_id, query, fulltext=false, ...)` defaults to
current metadata only; true also matches current extracted content. Optional exact
artifact/work IDs, deleted-metadata inclusion and pagination are supported.
MCP results include compact artifact identity/content/extraction state, relevance
scores, plain-text content snippets, matched field categories and extraction
coverage. Search and download results omit the Tika property blob; full
`get_artifact`, list and history metadata retain it for non-sensitive artifacts.
Sensitive content requires the per-access human-approval challenge described in
[the sensitive-content contract](artifacts.md#sensitive-content-and-explicit-human-approval).
Search takes no operation UUID. See the [full search contract](artifacts.md#full-text-search).

`get_artifact_text(project_id, artifact_id, expected_revision, offset=0, limit=20000)`
is a safe read of current normalized text. The corresponding authenticated REST
route is `GET /api/v1/projects/{project_id}/artifacts/{artifact_id}/text`.
Every page requires `expected_revision`; `offset` is 0–8,000,000 Unicode
characters and `limit` is 1–20,000. Its response identifies the exact
project/artifact/revision/checksum with compact `extraction`, `text`, `offset`,
`limit`, `total_chars`, and `next_offset`. Follow the returned offset with the
same revision. Non-ready extraction has null text/count/next offset; ready empty
text is `""` with a zero count. Replacement conflicts and deletion refuses the
read. Truncation still means incomplete extraction after the last page.
See [extracted text](artifacts.md#read-extracted-text).

For local uploads/replacements, the [upload helper](artifact-upload-client.md)
freezes bytes and exact metadata, then the authenticated
`authorize_artifact_upload(intent)` tool issues a five-minute operation grant.
Its response carries the unchanged intent, `upload_url`, `upload_token`,
`expires_at`, and `artifact_library`. Save that result privately and pass its file
with `send --grant-file`; the helper needs no standing API key or API origin.
The gateway streams verified raw bytes to the existing REST mutation. The grant
binds project, operation UUID, target/revision, exact supplied metadata, size and
SHA-256; only its exact receipt may replay. It is stateless issuance, not an
additional protected mutation. See [the protocol](artifact-upload-grants.md)
for resource bounds, expiry and proxy/stdio deployment configuration.

The [client download helper](artifact-download-client.md) streams original bytes
from the existing binary REST content route to a new local destination, with
revision, size and checksum validation. It uses an explicitly provisioned client
API origin and `MNEMONIC_API_KEY` environment variable. It adds no MCP filesystem
write, credential lookup, pre-authenticated URL, or receipt-protected mutation.

`503 artifact_storage_unavailable` includes a controlled `context.cause` and a
strict boolean `context.attempt_not_committed`. Only upload/replacement staging
sets the flag true; it describes this invocation, not an earlier or concurrent
same-UUID attempt. Other storage boundaries make no non-commit assertion. MCP
uses local cause/remedy text, names `MNEMONIC_ARTIFACT_ROOT` without its value,
and halts automatic retries pending operator repair while retaining the exact
original intent. Unknown/malformed causes and unrelated failures retain the
ordinary uncertainty contract. See [storage fault semantics](artifacts.md#storage-faults-and-operator-repair).

```text
list_projects, list_tags, create_project,
create_work, search_work, list_ready_work, get_work, add_checkpoint,
list_checkpoints, recall_work, request_human_input, list_human_attention,
list_work_gates, append_event, list_work_events,
update_work, complete_work, list_completion_evidence, delete_work,
claim_work, claim_and_recall, renew_claim, release_claim,
add_relationship, get_relationship, list_relationships, remove_relationship,
merge_work, suggest_duplicate_work,
get_activity, get_project, get_prompt, list_job_completion_reports, get_job_completion_report,
list_work_follow_ups, get_work_follow_up, respond_to_work_follow_up,
list_code_reviews, get_code_review, complete_code_review
```

Exactly `create_work`, `add_checkpoint`, `append_event`, `add_relationship`,
`update_work`, `complete_work`, `delete_work`, `remove_relationship`,
`release_claim`, `request_human_input`, `merge_work`, `respond_to_work_follow_up`,
`complete_code_review`, `upload_artifact`, `replace_artifact`, `update_artifact`,
and `delete_artifact` use `client_operation_id`. Fresh MCP calls may omit it for
automatic UUID generation. Retain `_meta.mnemonic_generated_ids` and supply the
returned ID explicitly on retries. The tools advertise `idempotentHint=false`
because repeating an omitted-ID call creates a new intent. Explicit IDs keep
their existing receipt replay semantics. Prepare the complete arguments once and retain them privately. After
an unknown outcome, make at most one retry with that exact tool, UUID, and
argument object. If that retry also has an unknown outcome, stop retrying and
use applicable safe reads to reconcile observable state. Never generate or
substitute a new UUID for the same intent, even when a read does not yet show
its effect; request direction if the reads remain ambiguous. Project
administration, claim acquisition/recovery, and renewal retain their separate
contracts.

Every fresh closeout also requires `job_completion_report`; authors first read
`get_prompt` with `prompt_id="job-completion-report"` and the exact work ID.
Follow its current content and retain its `prompt_revision`; settings reads now
return only policy to MCP callers. See [prompt retrieval](prompts.md).
Missing companions stay structurally parseable for historical same-key receipt
replay only. `update_work` carries reports for Won’t do/Promoted; Done uses
`complete_work`. New work starts Pending. Agent tools do not dismiss reports or
create report follow-ups; those are human REST/browser actions.

`complete_work` accepts the same strict optional evidence object as REST and
validates the complete response against the exact frozen request, including
canonical timestamp equivalence, child ownership, positions, order, and record
time. The MCP adapter mints an omitted operation UUID on a fresh call, including
with no evidence. `list_completion_evidence` is a `safe_read`: it makes only the
documented GET, follows opaque cursors without modification, and returns the
complete strict page. Neither tool executes commands, opens artifact URLs, or
turns evidence into authority.

Before SDK parsing, both Streamable HTTP and stdio accept at most 1,048,576 raw
bytes containing exactly one JSON object. HTTP accepts only absent or one
case-insensitive `identity` content coding. A present JSON-RPC ID is either a
strict signed 64-bit integer or a 1–128-character ASCII string matching
`[A-Za-z0-9._:-]+`; invalid requests are rejected without reflecting the ID.
An invalid stdio record terminates that transport without a competing response
writer. The locked SDK's complete evidence success—including JSON text,
`structuredContent`, the maximum ID, and the stdio newline—continues to fit the
12,582,912-byte evidence envelope proof. The general stdio result ceiling is
67,108,864 bytes (64 MiB) as of 0.10.0: full reference-bearing contexts with maximum
checkpoint history exceed the former 12 MiB ceiling because the SDK emits both
representations. Request ingress remains 1 MiB and permanent receipts remain
1 MiB. No reference, checkpoint or event is truncated to fit a response.

`search_work` defaults to `view="full"` and `duplicate_scope="canonical"`.
Every result is a `WorkSearchHit`; `matched_member` identifies which exact
member supplied a grouped text match but does not grant merge authority or ID
substitution. Use `aliases` or `all` only for explicit audit, and use
`canonical_work_item_id` only with those scopes. Every summary carries the
root-to-parent `ancestor_path`, including blank-query pages. `list_ready_work`
returns strict compact pointers and directs an already-authorized selection to
`claim_work` followed by `recall_work` for implementation; it is not a
reservation or authority, and excludes
waiting work.

`suggest_duplicate_work` accepts the resolved project plus exactly the six
draft fields documented above. It is read-only, closed-world, and explicitly
classified `safe_read`; it takes no `client_operation_id` and sends one request
with a 50-second end-to-end budget above the API's 45-second ceiling.
MCP busy/unavailable errors include their documented code; adapter timeout and
unrecognized upstream 5xx use `duplicate_suggestion_unavailable`.
A timeout, transport failure, 429, or 503
permits an ordinary retry because no structural outcome is uncertain. Its
strict response validator binds project-independent candidate fields, unique
canonical groups, contiguous ranks, signal order, exact counts, and coherent
mode/scope/semantic state. It never exposes scores or turns a candidate into an
automatic create, redirect, relationship, or merge.

The `request_human_input` tool description requires its caller to check existing
open questions and write supporting context first. It sends one attempt; after
an unknown outcome, its caller follows the one-retry ceiling above with the
exact retained UUID and argument object, never a replacement. MCP exposes no
resolution or withdrawal tool: agents
direct a person to the dashboard and never infer, self-supply, or time out an
answer. `list_human_attention` is the human queue, supports text-free `limit=0`,
and requires a restart from the head before callers conclude a forward cursor
walk is drained. `list_work_gates` pages paired history newest first.

`append_event` fixes `event_type=progress`. Canonical actor/session provenance is
required for the protected mutation tools that carry an actor. Recall, resources,
and the `resume_work` prompt carry bounded gate/event slices with exact omitted
counts and untrusted-evidence warnings; none grants execution authority.

`merge_work` requires two distinct current roots, the complete
`merge_review_revision` from each exact `recall_work`, a nonblank rationale,
truthful merger provenance, and a mandatory operation UUID. The source must
have no unresolved gate or incident `blocks`/`parent-child` relationship. An
active source lease additionally requires its exact token; the destination's
lease and gate state do not transfer. Review direction as
`source duplicate -> destination canonical` and retain the complete frozen call
before the first attempt. A timeout or malformed/5xx outcome permits only the
same-key, same-arguments retry unless the typed response is
`duplicate_graph_invalid`. That integrity failure is definitive: stop
authority-changing work and involve an operator. The returned receipt is
historical; read the source and current canonical root again afterward.

Stable structured application errors are mapped to value-free guidance. A 404
names only reachable entity kinds (project, work item, checkpoint, or
relationship) when the backend supplies a typed code; otherwise it uses generic
scope wording. Structured 422 errors expose only allowlisted field paths and
error kinds. Rejected MCP inputs provide up to three specific prose repairs and
a count of further invalid fields, followed by an exact `help` call for the
relevant argument page. They do not append schemas. Local validation, explicit
input rejections, and API 422 responses use the same behavior over HTTP and stdio.
Execution conflicts, malformed successes, and uncertain outcomes retain their
existing guidance. The read-only `help(topic="")` tool lists the command catalog;
`help(topic="complete_work")` gives compact arguments, while
`help(topic="complete_work usage")` explains workflow. Subsequent field/variant
names navigate deeper. `help(topic="search details")` opens bounded complete
guidance with numbered continuations; advertised tool descriptions fit within
2,048 characters and semantic field schemas explain prerequisites and coverage.
Appending `schema` explicitly retrieves the complete registered input schema or a
field's subtree with only its referenced definitions. Plain-text help appears
once, with no duplicate structured output. All validation rules still apply,
including fresh-execution report/transcript requirements retained outside the
historically replayable schema. See [MCP help](mcp-help.md) for navigation examples.
Help and repairs use server-owned definitions and reviewed prose, never submitted
values or upstream schemas. Unknown/string-detail
conflicts are not guessed as slug or version conflicts. No adapter error renders
caller values, request IDs, operation IDs, lease tokens, prompts, or upstream detail.

Every top-level input rejects unknown fields. For a protected write, a
timeout/reset, upstream 5xx, malformed success, or
`client_operation_unavailable` is an unknown outcome and causes no second
outbound attempt, except that a typed `duplicate_graph_invalid` is a definitive
stop. Safe-read suggestion failures use the separate ordinary-retry rule above.
MCP validates protected success
against strict OpenAPI-aligned response properties, required fields, requested
scope, and request coherence. Its server and `httpx` logger run at WARNING so
query text, cursors, and URL identifiers are not emitted at INFO.

The resource
`mnemonic://projects/{project_id}/work-items/{work_item_id}` and prompt
`resume_work` return bounded context. Neither executes work or grants authority.

## Browser proxy

The same-origin proxy allowlists exact project, work/checkpoint/hierarchy,
human-attention, per-work gate-history/review, relationship, and event routes
with their documented query keys. It allows gate resolution only with the
answer, asserted dashboard resolver fields, required
`reviewed_context_revision`, and operation UUID. It denies gate creation: agents
request input through MCP or an authorized direct REST client, while a person
resolves it in the dashboard.

The proxy also admits the exact merge route with the two reviewed revisions,
rationale, dashboard provenance, and required operation UUID. The browser has
no lease-token surface, so it disables merge while the source has an active
lease and directs the person to release or finish that lease through an
authorized client. It never strips or invents a token.

The proxy admits the exact completion-evidence GET with only `limit` and
`cursor`. It sends `Accept-Encoding: identity`, checks response headers before
pulling a body, strips/replaces any accepted upstream coding marker, and
incrementally caps the identity body at 3 MiB before UTF-8/JSON validation.
Non-identity or malformed coding and over-limit bodies produce only a
content-free 502. The same-origin response explicitly emits
`Content-Encoding: identity`, `Cache-Control: no-store, no-transform`, and
`X-Content-Type-Options: nosniff`; it never publishes a live invalidation.

The exact duplicate-suggestion route is the sole safe POST in this area. Its
body allowlist is only `title`, `summary`, `initial_prompt`, `tags`,
`exclude_work_item_id`, and `limit`; operation IDs, lease tokens, headers,
cookies, query parameters, and nested additions are rejected. Only this route
raises the streaming proxy body cap to 2,097,152 bytes and the transport budget
to 60 seconds, above the API's 45-second ceiling. It forwards `Retry-After: 1` only for the typed busy response,
never enters the protected-intent registry, and publishes no live invalidation.

The fourteen covered browser writes require one top-level operation UUID and a frozen body.
The existing completion body alone may contain `completion_evidence`; it is
validated before registration and frozen with the rest of the intent. No
standalone evidence POST or browser mutation kind exists.
Event POST accepts `{event_type,body,metadata,actor,client_operation_id}` and
rejects `lease_token` rather than stripping it. Relationship DELETE carries the
serialized actor/key body. Project relationship GET-by-ID, project ready-work,
claim, renew, release, and every capability-bearing body are denied.

The proxy rejects arbitrary paths, unknown query keys, untrusted hosts/origins,
bodies over the route-specific cap, a `lease_token` at any depth, operation IDs outside their
allowed top-level bodies, and gate IDs outside typed path segments. Invalid UUIDs
and values equal to the server bearer are rejected without echo.

Frozen protected requests live only in dashboard memory. Timeout, network, 5xx,
and malformed-success outcomes permit only exact retry. A definite
`gate_context_changed` makes the reviewed revision obsolete: keep only the
editable answer draft, refresh the question, and prepare a new UUID
and complete body. Reload or tab close can lose an uncertain intent, so the UI
warns before unloading; it never stores gate text, mutation bodies, UUIDs, or
credentials in browser storage.

Merge freezes one intent under both source and destination work keys so neither
endpoint can begin a conflicting browser mutation while its outcome is unknown.
The confirmation renders source and destination in separate bidi-isolated
panels, shows their full UUIDs, and requires explicit acknowledgement that the
source becomes a permanent alias. A definite stale-context rejection requires
two fresh contexts and a new UUID; an ambiguous outcome permits only exact
retry of the retained body.

Move similarly freezes one intent under the work key in both its source and
target projects. Its exact allowlisted body is `target_project_id`,
`expected_version`, dashboard `actor`, and `client_operation_id`. Delete remains a standalone action. The existing Defer split menu exposes Move
as a nested action; hovering or focusing Move reveals the deterministically
ordered eligible target projects while omitting the source. Selecting a target
navigates to the same work UUID only after a coherent receipt-protected success. An ambiguous outcome retains only exact retry.

## Live invalidation

The authenticated dashboard WebSocket accepts only exact control objects:
`{"type":"ready","revision":n}` and
`{"type":"invalidate","revision":n,"scope":"projects"|"work-items"}`.
Frames contain no project, work, gate, receipt, count, question, or answer data.
A scope invalidation is intentionally conservative: the browser refetches its
currently selected project/list/attention/open-context views as applicable.

## Runtime configuration

API: `DATABASE_URL`, `MNEMONIC_API_KEY` (required, at least 32 characters),
`MNEMONIC_CLIENT_OPERATION_WAIT_SECONDS` (default 10, allowed 1 through 10),
`MNEMONIC_EMBEDDING_CACHE`, and `MNEMONIC_DASHBOARD_ORIGINS` for exact
browser/WebSocket origins. Advisory settings are
`MNEMONIC_DUPLICATE_SUGGESTION_BODY_MAX_BYTES`, `_REQUEST_SLOTS`,
`_REQUEST_WAIT_MS`, `_INFERENCE_SLOTS`, `_INFERENCE_WAIT_MS`,
`_INFERENCE_QUEUE_SIZE`, `_INFERENCE_THREADS`,
`_LEXICAL_SHORTLIST`, `_MISSING_VECTOR_LIMIT`,
`_FULL_POPULATION_CEILING`, and `_TIMEOUT_SECONDS`, where every abbreviated
name retains the `MNEMONIC_DUPLICATE_SUGGESTION` prefix. Their defaults are the
2 MiB/4/250 ms/2/5000 ms/8/1/200/128/10000/45-second limits documented above.
Inference slots allow 1–4, native threads 1–8 per model, queue size 0–16, and
wait 1–30000 ms. Timeout accepts 1–45 seconds; older explicit values above 45
must be reduced before recreating the API. Other explicit values remain effective; see
[semantic inference](semantic-inference.md) before upgrading an older `.env`.

MCP: `MNEMONIC_API_URL`, `MNEMONIC_API_KEY`, `MNEMONIC_MCP_HOST`,
`MNEMONIC_MCP_PORT`, `MNEMONIC_MCP_ALLOWED_HOSTS`, and
`MNEMONIC_MCP_ALLOWED_ORIGINS`.

Dashboard server: `MNEMONIC_API_URL`, `MNEMONIC_API_KEY`, and
`MNEMONIC_DASHBOARD_ORIGINS`. Credentials must never use a `NEXT_PUBLIC_*`
variable.

## Authoritative duplicate merge

`POST /projects/{project_id}/work-items/{source_work_item_id}/merge` accepts
this strict `WorkMergeCreate` shape:

```json
{
  "destination_work_item_id": "22222222-2222-4222-8222-222222222222",
  "reviewed_source_revision": {
    "work_version": 3,
    "context_checkpoint_id": "33333333-3333-4333-8333-333333333333",
    "work_event_count": 7
  },
  "reviewed_destination_revision": {
    "work_version": 5,
    "context_checkpoint_id": "44444444-4444-4444-8444-444444444444",
    "work_event_count": 12
  },
  "rationale": "These records describe the same durable objective.",
  "merged_by_client": "claude-code",
  "merged_by_session_id": "opaque-current-session",
  "merged_by_model": null,
  "lease_token": null,
  "client_operation_id": "00000000-0000-4000-8000-000000000010"
}
```

Direction is exact and irreversible: the path work item is the duplicate
source and `destination_work_item_id` is its direct canonical destination. Both
must be visible, distinct, same-project current roots at commit and both exact
three-field review revisions must still match. The source may retain any
lifecycle but must have no unresolved gate or incident `blocks` or
`parent-child` relationship. An active source lease requires its exact token; a
tokenless call clears an expired source lease. Destination lease, gate,
lifecycle, and incoming aliases do not block selection and nothing transfers.
The resulting authoritative path may not exceed 50 edges.

The operation reuses an exact historical source-to-destination `duplicate-of`
mark when present, otherwise creates it with its two endpoint events. In one
transaction it records the immutable merge, increments each endpoint version
once at one timestamp, consumes the source lease as applicable, appends one
source and one destination `work_merged` event, and completes the receipt.

`WorkMergeResult` contains exactly `merge`, the resulting source and destination
`WorkItemRead` values, `direct_destination`, `canonical_work_item`,
`supporting_relationship_created`, the exact `supporting_relationship`, zero or
two `relationship_events` ordered source then destination, and exactly two
`merge_events` ordered source then destination.
`WorkMergeRead` contains IDs and sequence, both reviewed revisions, both
resulting versions, rationale, asserted merger provenance, and timestamp. Each
public `work_merged` event uses the rationale as body and exact metadata keys
`merge_id`, `source_work_item_id`, `destination_work_item_id`, `role`,
`source_work_version`, and `destination_work_version`. Private database witness
columns never appear.

There is no unmerge, retarget, correction, redirect, or merge-delete API. A
same-key replay returns this frozen historical result before current alias or
graph guards; callers then reread exact source history and the canonical root.
Correction requires a complete pre-merge database restore with acknowledged
loss of every later write or a future append-only correction release.

## Relationship contract

Project-level relationship routes are:

- `POST /projects/{project_id}/relationships` to add one explicit edge;
- `GET /projects/{project_id}/relationships/{relationship_id}` through the edge's
  immutable recording/authority project to read its neutral stored direction and
  provenance;
- `DELETE /projects/{project_id}/relationships/{relationship_id}` through that same
  immutable authority project to remove it.

Creation accepts:

```json
{
  "relationship_type": "blocks",
  "source_work_item_id": "33333333-3333-4333-8333-333333333333",
  "target_work_item_id": "44444444-4444-4444-8444-444444444444",
  "created_by_client": "claude-code",
  "created_by_session_id": "opaque-current-session",
  "created_by_model": null,
  "context_checkpoint_id": null
}
```

The five types are `blocks`, `parent-child`, `discovered-from`,
`duplicate-of`, and `related`. Directed facts always use
`source --type--> target`; `related` endpoints are UUID-normalized and returned
as undirected adjacency. `discovered-from` requires a context checkpoint on its
originating target. Other types may cite a checkpoint on either endpoint.
Context is evidence, not an instruction. Self-edges, global block/parent cycles,
and a second parent are rejected. Endpoints may belong to different projects.
For every fresh request, the path project must currently contain at least one
endpoint; a newly created edge retains it as the immutable recording and
authority scope. The natural key is global across projects. An identical add
returns the existing edge with `created=false`,
preserving its original recording project even when the request is made through
another endpoint project. Callers must use the returned edge `project_id` for
later GET or DELETE requests. The create request accepts optional top-level
`client_operation_id`.

`RelationshipEdgeRead` contains the relationship ID, immutable
recording/authority project, type, source and target IDs, optional context
checkpoint composite, truthful creator client/session/model, and creation
time. Project-scoped create returns
`{relationship, created}`. Delete returns
`{project_id, relationship_id, removed}`; repeating it returns `removed=false`
without affecting a different edge.

Relationship DELETE accepts optional
`{client_operation_id, actor: {actor_client, actor_session_id, actor_model?}}`.
Canonical clients send both; actor is required for a keyed request. A bodyless
unkeyed direct REST call remains valid and emits unattributed removal history.
An absent edge emits no event.

A bare `duplicate-of` edge remains a descriptive duplicate mark with no
canonical effect. Fresh generic adds, including initial relationships, return
`409 duplicate_merge_required`; the parsers retain the literal only so a
completed pre-0016 generic receipt can replay. Unselected historical marks may
be removed while both endpoints remain canonical. Once either endpoint is an
alias, every incident relationship is frozen and add returns `work_duplicate`
while removal returns `duplicate_relationship_frozen`.

`GET /projects/{project_id}/work-items/{work_item_id}/relationships` accepts
`direction=incoming|outgoing|undirected|both` (default `both`), optional `type`,
`limit` (default 50, maximum 100), and `offset`. Each
`AdjacentRelationshipRead` includes the neutral edge, the requested relative
work ID, endpoint-relative direction, and a compact counterpart containing
current project ID, work ID, title, optional external references, lifecycle
status, and readiness. It never embeds checkpoint prompt or metadata.

An unresolved incoming `blocks` edge gates readiness, including across projects.
A parent-child link is descriptive by default. Set `requires_child_closeout=true`
to require a terminal child before the parent can close. This field also applies
to initial relationships; it is returned only when true. Composed cycles over
blocks and required child-to-parent closure are refused. Retained cycles expose
`dependency_issue` and `display_state=deadlocked` and prevent fresh claims and Done.
The separate authoritative merge ledger makes an alias non-actionable.

`replace_relationship_id` on a parent-child create atomically removes that exact
existing parent link of the same child and adds the proposed replacement. Use it
for reparenting or changing the closure requirement. Failure rolls back both
edges and their events. Success adds `replaced_relationship_id` to the result;
exact retry receipts remain historical. There is no cycle override. Relationship
events include `requires_child_closeout=true` only for explicit closure links.

`dependency_issue` distinguishes `deadlock` from a `planning-cycle` involving at
least one descriptive parent link. It contains `role` (`cycle_member` or
`depends_on_cycle`), `cycle_id`, `cycle_length`, and ordered `cycle` steps, each
with relationship ID/type and stored source/target IDs. Parent steps run child to
parent. At most 32 witness steps are returned; `cycle_length` discloses truncation.
Traversal itself has no depth cutoff. Planning warnings preserve eligibility.
Ready pages disclose project-wide pending `deadlocked_count`, `planning_cycle_count`,
and up to ten `dependency_issue_work_item_ids` when nonempty, before ready filters.
Inspect those work IDs for cycle evidence even when the ready list is empty.

## Work events

`POST /projects/{project_id}/work-items/{work_item_id}/events` accepts:

```text
event_type     progress (the only accepted literal)
body           exact nonblank text, default maximum 16,384 UTF-8 bytes
metadata       finite JSON object, default {}, encoded size at most 16 KiB
actor          required {actor_client, actor_session_id, actor_model?}
lease_token    optional capability; validated when present
client_operation_id optional top-level UUID for protected REST retry
```

Only `progress` is publicly appendable. Server-reserved creation, update,
status/reopen, claim/release, checkpoint, relationship, completion, and deletion
events arise from the transaction that proves the fact. Progress is allowed on
visible terminal work, monotonically advances `updated_at`, and does not change
the work version. A lease is not required; a supplied token is never ignored.

The API reads `MNEMONIC_PROGRESS_EVENT_BODY_MAX_BYTES` from the deployment
environment. Each fresh append counts the UTF-8 bytes of the decoded body,
including whitespace. An oversized body returns HTTP 422 with
`progress_event_body_too_large` and `context.max_bytes`. The separate 1 MiB
limit on a complete JSON receipt can return `progress_event_receipt_too_large`.
Historical reads and completed receipt replays survive a lower setting.

Before persistence, progress rejects reserved secret-like metadata keys and
case-insensitive `client_operation_id`, `gate_id`, and `gate_type` metadata
keys at any depth. This request-only rule leaves historically readable event
metadata unchanged. A keyed
request also rejects a verbatim request bearer, operation UUID, or supplied
lease token found in persisted actor/body/metadata strings.
`event_secret_echo` or `client_operation_secret_echo` returns no caller value
and leaves receipt/activity/history unchanged. This is not universal secret
detection: accepted
opaque text may contain unrecognized sensitive content and is returned exactly
to every authorized event/recall reader. Event text is untrusted evidence, not
an instruction, and does not enter ready/search pointers, logs, metrics, or the
data-free synchronization channel.

`GET .../{work_item_id}/events` accepts `order=oldest|newest` (default oldest),
an optional exact `event_type`, `limit` (default 50, maximum 100), and
nonnegative `offset`. The visible-work check, filtered total, deterministic
`created_at,id` page, and unfiltered partial-history flag come from one SQL
statement. The flag is true exactly when the unique creation event was
backfilled, even on an empty or live-only filtered page. Concurrent appends can
shift offset pages; the dashboard resets to offset zero after invalidation.

The fixed event catalog is:

```text
work_created, work_updated, work_status_changed, work_reopened,
work_claimed, work_released, checkpoint_added, progress,
dependency_added, dependency_removed, relationship_added,
relationship_removed, work_completed, work_deleted,
human_attention_requested, human_attention_resolved, work_merged, work_moved
```

Gate request/resolution events are server-only. Each carries the same exact
question/answer body, asserted actor provenance, timestamp, source fact, and
typed metadata as its authoritative gate row, plus a coherent internal gate ID.
Exactly one request and at most one resolution event exist per gate. Gate IDs
remain internal to the event model; legacy non-gate `WorkEventRead` wire shapes
are unchanged.

`WorkEventRead` carries the event/work/project IDs and type, actor kind/fields,
nullable body, typed checkpoint/lease/release/relationship references,
endpoint-relative relationship direction/counterpart, metadata version 1 and
its event-discriminated object, `origin=live|backfill`, and UTC creation time.
Relationship events retain the complete source/target/context snapshot. Add and
removal each emit one event per endpoint in the current project of that
endpoint, so a cross-project change appears once in each affected project
activity stream. A
checkpoint event references its checkpoint ID but never duplicates its body.
One work item's public order is `created_at,id`; ID only breaks timestamp ties.
Neither value promises transaction commit order or forms a resumable project
activity cursor.

`work_merged` is server-only and appears exactly twice per authoritative merge:
source first with role `source`, destination second with role `destination`.
Its body is the exact rationale and its version-1 metadata has only the six
public merge keys documented above. It has no checkpoint, lease, relationship,
release, or gate reference. Internal merge/witness foreign keys are excluded
from every public event and from preserved historical receipt shapes.

`work_moved` is server-only and also appears as a pair: role `source` in the
departing project's activity stream and role `target` in the receiving stream.
Both events share `move_id`, `source_project_id`, `target_project_id`, resulting
`work_version`, actor, and timestamp. Historical event pages remain one stable
work timeline even when their `project_id` values record different placements.

`WorkEventPage` has `items,total,limit,offset` plus
`pre_phase5_history_may_be_incomplete`. Reconstructed rows include only facts
provable from retained pre-Phase-5 state and use `origin=backfill`; the absence
of an old update/release/removal event is not proof that action never happened.

`WorkContext` adds:

```text
recent_events
event_total
omitted_event_count
pre_phase5_history_may_be_incomplete
```

`recent_events` is chronological, defaults to the newest ten, and is bounded by
`recent_event_limit=0..20`. `event_total` and `omitted_event_count` cover the
whole per-work timeline. The partial-history flag comes from the unique
creation-event origin and remains correct when no backfilled event is present
in the materialized slice. A referenced checkpoint body is never materialized
again inside an event.

## External references and caller-supplied comparison (0.10.0)

`external_references` is an ordered work-owned list of zero to ten entries. The
full shape is `{url, kind, state, label?, state_observed_at?}`. `kind` is
`tracked-by` (this objective) or `references` (supporting context); `state` is
`open`, `closed`, `merged`, or `unknown`, asserted by the caller. Neither links
nor state observations affect readiness, claims, or closeout requirements.
Known state without a timestamp means observation time unknown. Observations
are timezone-aware RFC 3339 strings normalized to UTC `Z`; absent optional
fields must be omitted, and explicit null is invalid.

URLs accept 1–2,000 ASCII bytes of absolute credential-free HTTP(S) URI grammar,
with a valid host and port. They retain exact accepted case, path, port spelling,
query, and fragment. Credentials, whitespace, backslashes, malformed percent
escapes and repairable invalid URLs are rejected. Labels are nonblank,
single-line plain text, at most 120 Unicode scalars and 480 UTF-8 bytes, without
controls or explicit bidi formatting. Exact URLs must be unique in each list;
order is authored and significant. Canonical compact sorted-key UTF-8 JSON is
bounded to 32,768 bytes. The cross-layer fixture corpus is
[`external-record-contract-v1.json`](../tests/fixtures/external-record-contract-v1.json).
Use stable permalinks without signed tokens. Existing request-known secret
checks extend to durable URL/label text; this is not a general secret detector.

Create omission and `[]` both mean no references and share a receipt fingerprint.
PATCH omission preserves the list; `[]` clears it and remains in the fingerprint.
A nonempty PATCH replaces the whole ordered list with `expected_version`.
Identical replacements keep existing version/event behavior. Freeze the complete
list and UUID for unknown-outcome retries; reconcile definitive version conflicts
against a reread list with a new intent. A reference-only edit requires no report
or lease, but validates a supplied lease token. A qualifying closeout in the same
PATCH still requires the existing nested report and operation UUID. `complete_work`
gains no reference-writing field. Mutable links never alter completion evidence.

All full work records and ready/relationship/canonical-suggestion pointers carry
the same sparse field: empty reads omit it. Ancestor/matched-member identities
stay minimal. References remain exact-row owned; merges freeze source lists and
leave destination lists unchanged. Old receipt snapshots retain their original
absence/presence and are never hydrated from current work. Reference content is
excluded from text search vectors and duplicate embedding composition.

`search_work(external_url=...)` and REST `GET /projects/{id}/work-items` apply an
exact owning-row JSONB containment filter, ANDed with other filters before totals
and pagination. Both kinds match; aliases never contribute their URL to roots.
An exhaustive inverse lookup sends `view=full&status=all&duplicate_scope=all`,
no text query, and paginates every match using an encoded query parameter.
`view=roots` with `external_url` is rejected. Read aliases and canonical work
explicitly before normal readiness/lease operations; multiple matches are valid.

The existing duplicate suggestion safe-read POST/tool accepts optional
`external_candidates`: up to 64 unique exact URLs with precisely `url`, `title`,
`body`, `state`. Titles are nonblank single-line plain text up to 500 Unicode
scalars; bodies allow multiline text including empty strings, up to 20,000 scalars.
Invalid Unicode, NUL, coercion and unknown fields are rejected. Omission or `[]`
omits every external response field. A nonempty request adds all three together:
`external_items`, `external_candidate_count` (supplied count), `external_scope`.
Each item has contiguous `rank`, ordered unique categorical `signals`, and a
`reference` containing only the submitted URL/title/state triple; bodies are never
returned. Both lanes independently return up to `limit` and exact external title
matches reserve a URL-sorted prefix. Scope is independently `hybrid`, `lexical`,
or `unavailable`; unavailable carries an explicit empty list and does not claim
successful comparison. Clients bind identity, count, presence, ranks, signals and
exact prefixes to the actual request. Results are advisory and authorize no write.

Internal ranking remains independent. External work gets at most five seconds
within the global 45-second deadline, reserving one second for serialization.
Failure preserves the completed internal page and any external lexical baseline;
owned worker permits remain retained until actual completion. No provider fetch,
external persistence, cache, event, activity, receipt, new tool or configuration is
added. REST/browser request bodies retain 2,097,152 bytes; complete MCP HTTP and
stdio JSON-RPC frames retain the stricter 1,048,576 bytes, including envelope and
escaping. Caller gathering must reduce bodies/count explicitly to fit its actual
transport. Creation remains available after an unavailable or stale comparison.

Creation events optionally snapshot nonempty lists; update events preserve full
`changes.external_references.before/after` arrays, including `[]` for clearing.
The four system events `work_created`, `work_updated`, `work_status_changed`, and
`work_reopened` allow 131,072 bytes of JSONB metadata text. All other events retain
16,384 bytes. SQL validates shape and creation source correspondence; ordinary
update before/after authenticity remains the transactional service's responsibility.
Neither bound authenticates the external observation. Permanent receipts retain
the existing 1 MiB response cap.

Title-key guards are pinned to PostgreSQL 17's Unicode 15.1 normalization,
including characters added in newer Python/browser runtimes. Packaged assigned
range tables are generated from the official
[Unicode 15.1 DerivedAge data](https://www.unicode.org/Public/15.1.0/ucd/DerivedAge.txt),
with its SHA-256 recorded in each helper.
[PostgreSQL 17 declares Unicode 15.1](https://github.com/postgres/postgres/blob/REL_17_STABLE/src/include/common/unicode_version.h).
Each scalar unassigned in that version remains unchanged and separates normalized
runs, preserving its old combining-class-zero boundary. This prevents newer
compatibility decompositions and combining-mark reordering from inventing an
exact match or rejecting a valid SQL result. Normalization stability for already
assigned characters permits native NFKC inside those runs on supported newer
runtimes; see [Unicode normalization stability](https://www.unicode.org/reports/tr15/#Versioning_and_Stability).
The shipped SQL key and draft-specific boundary trimming remain unchanged.

### Human review disposition

`PATCH /projects/{project_id}/work-items/{work_item_id}` accepts an exclusive
`review_decision` object: `resource_id`, `expected_decision_version` (initially 0),
`status` (`to-review`, `deferred`, `done`, `wont-do`, `promoted`), and a nested
`job_completion_report` for terminal choices. Include `expected_version`, a
client operation UUID and dashboard human actor. The response preserves the Done
work item and returns the exact `review_decision` snapshot. Review/recommendation
reads expose the latest `human_decision`; readiness exposes `review_status` for
a current episode. The old dashboard `/activate` route has been removed.

Human decision failures are definitive: `review_decision_requires_human` rejects
agent provenance, `review_decision_invalid` rejects mixed work edits,
`review_decision_unchanged` rejects an identical fresh status, and
`code_review_changed` rejects stale episode/decision identities. Existing report
required/prompt-changed and work version conflicts apply unchanged.

### Human-requested code reviews

`WorkItemPatch.request_code_review=true` is a dashboard-human-only, standalone
field inside the existing `update_work` operation. It requires `expected_version`,
`actor`, and `client_operation_id`; no other edits belong in that request. Its
response includes `manual_review_request`, also returned on ordinary work reads.
A request on Done work creates its code review immediately; other lifecycle states
retain an earmark until Done. Review requests carry `request_reason="manual"` and
the immutable `manual_request` authorship snapshot. A historical completion without
a stored policy has `policy_decision_id=null` and `policy_decision=null`.

Manual reviews may have null `scope_sha256`, scope, and handoff before preparation.
The first warm `WorkClaimCreate` supplies `code_review_handoff` to pin these in the
claim transaction. Exact retries must retain it; subsequent claims omit it. The
claim response always contains a pinned scope hash. `code_review_scope_required`
rejects claims and cold prompts without scope. Changed retry handoffs return
`claim_request_mismatch`; attempts to replace a pinned scope with another claim
return `code_review_scope_already_pinned`. Fresh human requests reject nonhuman
provenance (`review_request_requires_human`), mixed fields (`review_request_invalid`),
and an already requested/currently reviewed episode (`code_review_already_requested`).
Remediation depth and eligibility limits remain enforced. See [human review
requests](code-reviews.md#human-review-requests-0540) for the full workflow.

MCP callers may omit top-level retry IDs on fresh calls. The adapter mints and
returns them before using these unchanged REST receipt contracts. See
[Automatic MCP UUIDs](automatic-uuids.md) for recovery and `generate_uuid`.

### Dashboard knowledge management

Under `/api/mnemonic/projects/{project_id}/knowledge`, the dashboard admits:

- `PUT /decisions`: the existing decision write contract, restricted to human
  authorship. Uploads deduplicate; explicit-target human saves require the current
  `expected_revision` and always append a revision. Stale saves return
  `decision_revision_conflict` without changing the newer document.
- `GET /domains/{domain_id}/export`: coherent `.tar.gz` snapshot of all current
  documents as Markdown plus JSON metadata sidecars and `domain.json`.
- `GET /decisions/{decision_id}/download?revision=N`: UTF-8 attachment, optionally
  pinned to a retained revision.
- `GET /domains/{domain_id}/deletion-preview` and
  `GET /decisions/{decision_id}/deletion-preview`: exact graph fingerprints,
  current version/revision, document count, removed-edge counts and affected
  active review counts. `blocked_reason` explains system PDR protection.
- `POST /domains/{domain_id}/delete` and `POST /decisions/{decision_id}/delete`:
  receipt-protected, dashboard-only deletion with `client_operation_id`,
  `expected_preview`, `acknowledge_relationships`, and the relevant
  `expected_version` or `expected_revision`. The preview must still match;
  acknowledgement is required when any graph edge or active review is affected.

Deletion handlers are absent from `/api/v1` and MCP. The response records
`deleted_at`, `document_count`, `removed_relationship_count`,
`affected_review_count`, total `relationship_count`, and per-kind `relationships`.
Removed edges have immutable archival witnesses tied to that receipt; active
review snapshots retain their audit history and can still be completed.
`knowledge_deletion_preview_conflict` requires a fresh preview;
`knowledge_deletion_protected` rejects managed PDR records.
Exact reads/writes of deleted identities return HTTP 410 with
`knowledge_domain_deleted` or `decision_deleted` and an ISO `deleted_at` context.
The MCP adapter preserves that deletion timestamp. Completed operation receipts
remain replayable after deletion; replay does not restore a document or an edge.

### Automatic decision impact reviews

Knowledge domain reads expose `automatic_decision_reviews` (`on` or `off`,
default `off`) and `decision_review_priority` (integer 0–100, default 40).
Domain creation and the version-checked domain PATCH / MCP
`rename_knowledge_domain` accept both settings. The changed record's domain
governs review creation and priority. Global project settings no longer expose
or accept either setting. The managed prompt ID remains `decision-impact-review`.
Null and empty updates are rejected. Fresh `inherit` policy writes return 422;
historical operation receipts still replay their exact stored request/response.
Assessment capture and existing review obligations remain intact; toggles do not
backfill work. Migration 0065 resolves previous inheritance and priorities into
each existing domain before retiring the project controls.
Generated ordinary work exposes an immutable optional `decision_review_revision_id`.
One investigation per substantive decision change shares the existing impact-assessment
ledger. Done fails with 409 `decision_impact_review_incomplete` while pinned
code-impact candidates lack dispositions or change-required findings lack separate remediation
work; error context reports `missing_dispositions` and `untracked_changes` counts.
See [decision impact reviews](knowledge-graph.md#automatic-decision-impact-reviews).

Impact and assessment-detail GETs accept `kind=code-impact|context`, defaulting to
`code-impact`. Code-impact candidates are the origin and reverse `depends_on`
dependents; context contains outward `depends-on-prerequisite` and `related-only`
records. `candidate_count` counts code-impact records and `context_count` counts
context; `total`, `offset`, `limit`, and `next_offset` apply to the requested kind.
Context dispositions are optional, including retained historical related-only
records, but every recorded `change-required` result still needs remediation.
Existing assessment snapshots, dispositions, and receipts remain immutable.

Coverage exposes `warnings` with `code=origin_has_no_linked_commits`, the exact
origin `reference`, and an explanatory `message`. Live impact includes
`origin_author`; assessments include `before_author` and `after_author`. Each
author context identifies `reference`, `author_kind`, `agent_session_id`,
`model_id`, and `authored_at`. Separately timed `work_observed_at`, bounded
`active_work_items`, and `active_work_items_truncated` describe currently held
work, not historical ownership at authorship. Each work pointer includes ID,
title, holder client, lease purpose, and expiry. Generated investigations retain
the author/work observation made when their initial checkpoint was created.

Done provenance reuses a scope matching project, decision, exact revision,
repository identity, and full commit hash, regardless of the original work or
session. Missing repository identity never matches an explicit repository. The
existing scope remains immutable; the new report retains its own declaration.
Scope reads expose bounded `completion_citations` and
`completion_citations_truncated` when reports subsequently cite that scope.
This does not change manual append's metadata identity or delete old duplicate
rows. Agents may register each merged pull request before closing a larger work
item and must still declare its complete actual provenance at Done.
