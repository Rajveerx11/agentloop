# Local design and input contracts · 2026-12-13

## Daily hook boundary · 2026-12-14

2026-12-16: [Phase 4](../PHASE4_REPORT.md) adds closed-fact parsing in
`loop.feedback`, narrow check provenance in `loop.links` and provisional fixture
evaluation in `loop.provisional` and `loop.holdouts`. Its optional v5 tables are
separate from release evidence. The approval contract below is unchanged.

`loop.daily` dispatches bounded events. `loop.signals`
reduces them to allowlisted facts or diagnostics. Because a failed tool isn't
a user correction or held-out comparison, `loop.receipts` keeps aggregate
deliveries and deduplicated check results in separate optional tables on v5.
The first accepted delivery creates them inside the same short write transaction;
a processing error rolls back to a savepoint before recording a fixed error code.
`status` and `doctor` open existing v5 stores read-only and never initialize them.
Only concrete feedback enters the existing correction/mining path. No change to
evaluation, manual approval, opt-in activation or rollback. See [event formats,
limits and recovery](daily-workflow.md). The explicit wrapper below is separate.

2026-12-14: A client cwd can be a launch directory, not the tool target.
`loop.attribution` resolves each event independently. Workdir, file operands,
patch headers and simple directory changes must not conflict. Prompts never
inherit a previous target. A missed receipt is preferable to cross-project advice.
`loop.history` and `loop.recovery` are offline only. A separate optional v5
table protects the meaning of live deliveries and prevents a transcript replay
from proposing lessons or changing approval state. Native IDs, not content,
identify events. Hashing is for matching, not confidentiality or authentication.

## Phase 3: opt-in coding path

`loop.work run` is a one-shot, subscription-only function request. No global
installation or session access. The input is a single UTF-8 JSON object on
stdin, at most 65,536 bytes. CLI `--project` must equal `project`; `--task` is
a fresh opaque label. These and `trigger` use the v1 label grammar below.
`brief` is nonempty, up to 6,000 bytes, and **sent as supplied**. Don't include
secrets, personal context or private code. The caller decides what to disclose.
`cases` contains 1–64 `[input, expected]` pairs of finite JSON values. Only the
fixed function instruction, brief and selected tip go into AgentLoop's prompt.
`run` emits source as JSON data, not a safe patch to apply. Don't log stdout.

`subjects.login` checks Claude.ai first-party subscription or ChatGPT login
(not a billing-tier guarantee) without surfacing account fields. Trusted PATH
launchers, fresh empty working directories, allowlisted environment, fixed low
effort, no tool use requested or accepted. Claude uses safe/restricted print
mode, no tools or session persistence. Codex uses ephemeral read-only JSON
exec, no user config, ChatGPT-only, shell/hooks/memories/web search disabled.
Vendor processes need network and their own login. They are **not** sandboxed
by AgentLoop: policies, hidden context, internal retries, caches and provider
retention are not independently controlled. No direct API or credential reads.

`sandbox.check` handles code, not the vendor client. A fresh `/usr/bin/bwrap`
instance unshares namespaces including user, PID and network, disables nested
user namespaces, drops capabilities, clears environment and creates an empty
work directory. Mounts expose the trusted interpreter, runtime libraries,
standard library (site-packages masked) and reviewed worker read-only, not
home, repo, /proc, devices or host sockets. Requires a trusted, clean x86-64
glibc Python installation and kernel; not a VM or defense against kernel bugs.
The isolated worker caps CPU (1 s), address space (128 MiB), files and processes;
parent timeout 4 s. Inside only: parse one `solve` function, disallow imports
and private attributes, limit built-ins, run against arguments and return at
most 65,536 characters of JSON results. Restrictions supplement the OS boundary.
Expected values remain outside. Comparison uses sorted JSON serialization
(including type distinctions). A syntax/runtime failure, unavailable built-in,
resource kill after startup or oversized output can fail all cases. Missing
isolation fails closed, including a self-check before spending quota.

### Evidence and release

An optional `corrections` array must align with `cases`. Use null for controls
(at least one), otherwise a unique edge/object with five exact enum operands:
`domain`, `concern`, `edge`, `object`, `effect`. See `loop.learning.FIELDS` for
the vocabulary. Domain + hyphen + concern must equal trigger. No free-form
instruction fragments or arbitrary identifiers become advice. Auto-capture
requires all controls to pass and the tagged check to fail. A human can instead
submit a single fact with `loop.work correct` on completed unassisted work,
including a passing task whose checks missed something. Matching facts replay
idempotently; conflicting edits on the same task are refused. Monitoring and
held-out tasks cannot become discovery. The operator is responsible for labels,
truth and unique task identity; a renamed duplicate cannot be detected.

`learning.derive` groups per project/trigger/edge/object, retaining only
uncontested effects supported by at least two different tasks. It composes the
common assertions, not whole prewritten rules. `lessons.mine` snapshots the
supporting task sets into immutable `derived-<trigger>` revisions. `show` joins
the exact snapshot to check outcomes and sources for private review. A new
contradiction blocks approval and retrieval without rewriting the earlier
snapshot or release pointer. Coherent combinations still need human review:
this small grammar doesn't infer intent or prove that a correction was causal.

For a derived revision the `evaluate` contract below **also requires** `harness`
(`claude`/`codex`), `model` (concrete reported ID, not `default`) and `effort`
(`low`) on every row. Reject missing/mixed profiles. Collect real independent
pairs externally; use exactly `trigger: action check` after one newline on the
candidate arm, never expose tests, and keep unapproved trials out of daily
work. Do not convert a blocked benchmark into personal evidence. Imported
profiles are operator assertions, not attestations. The dedicated `loop.transfer`
benchmark never installs lessons or writes to the operator's DB. See the
[run report](benchmarks.md) for the split, cached-token arithmetic and gates.

`work.select` uses the exact project and task trigger, no fuzzy matching or
project fallback. Only one fitting active lesson, including the leading newline,
within 0–192 UTF-8 bytes, otherwise none. Larger proposals can remain unusable.
Before calling the model, `BEGIN IMMEDIATE` commits a unique `dispatch` and its
selected revision. No DB lock spans inference. Afterward `work` records source,
scope, outcome, graded indices, usage, timing, status and exposure; no briefs,
cases, source code, logs or session IDs. `correct` and automatic captures link
back through `corrections`. A completed assisted result records an observation
for the revision actually sent, even if rollback intervened. Technical failures
are ungraded, not quality observations. `inspect` with null outcome means the
request may still be running or may have been interrupted; its task ID stays
spent. No implicit resume, quota refund, or recreation of discarded code.

## Trust boundary for the local importer and release CLI

Run reviewed code in a trusted checkout, with regular files under the repository
root, outside `.git`. No agent configuration, raw transcripts, credentials, SQL,
scripts or prompt text as inputs. Store only opaque, nonsecret IDs: labels may
still encode sensitive information. Dropping all correction detail is safer
than guessing which substrings are sensitive. The input remains untouched.
Use a private directory with a dedicated DB filename and **reserve that name and
its SQLite sidecars**. Do not put unrelated files there. New databases request
0600 on POSIX; existing permissions are unchanged. No encryption. Link checks
are guardrails, not a sandbox against hostile directories, concurrent path swaps,
SQLite files, local users or Python environments.

The database belongs to one local operator. The project key is an exact logical
filter, not authentication. Source, reviewer and evidence provenance are operator
assertions. A process controlling the terminal, files or Python can impersonate
the owner. No shared/team scope or company ACL exists. Before sharing, require
separate authenticated authors and reviewers, explicit team/project grants,
revocation, retention, signed evidence and tamper-resistant audit. None are
implemented here. Never share the SQLite file as a substitute.

## Strict v1 JSONL (loop/contracts.py)

UTF-8, one object per line, no blank lines or duplicate keys, at most 65,536
bytes per line including terminator. `ingest` and `evaluate` accept 1–1,000
lines, `import` exactly one event. Unknown fields rejected. Counts are integer
0 through 2^63−1, not float, boolean or null. Version fields are integer 1.
Labels match `[a-z0-9][a-z0-9_-]{0,63}`. Use stable project-wide task IDs even
when harnesses disagree about their native names. Only reusing an entire
sanitized identity and payload is a harmless replay; conflicts abort the batch.

The two adapters are file protocols for independent build-runner and code-review
harnesses, **not** native parsers for a vendor's private sessions. Export these
fields from the harness; no process attaches to it. Select one format per file:

- `event` (default): [v1 event](../examples/event.jsonl), [contract](../README.md#version-1-contract).
- `runner`: [example](../examples/runner.jsonl). `v`→version, `repo`→project,
  `run`→event_id, `issue`→task_id, boolean `ok`→passed/failed, label `fix`→correction
  code, positive `attempts` minus one→retries, optional `usage`→tokens. Source `runner`.
- `review`: [example](../examples/review.jsonl). `schema`→version, `workspace`→project,
  `review`→event_id, `ticket`→task_id, `tests`→test_outcome, `request`→correction
  object, `retries` unchanged, optional `tokens` unchanged. Source `review`.

`(project, source, event_id)` identifies an event. Omitting tokens preserves
unknown cost. Task/event/source fields and correction codes are labels. Discovery
can include failed tests and `not_run`; it is not proof of effectiveness.

## Propose and measure

For legacy events `agentloop.run` validates inputs before their use. `loop.lessons.mine` groups by
project and code across sources and deduplicates task IDs. At least two tasks
select a small reviewed template. Current mappings: `test-double-submit` →
`order-form`, `guard-local-db` → `sqlite-write`, `protect-private-data` →
`local-cli`; `dedupe-customer` is a negative demo only. Unknown codes remain
as data. A new distinct evidence set or changed template gives a new immutable
revision, even if wording hasn't changed. Each stores trigger/action/check and
sorted task IDs linking to events. Lookup verifies the text against the catalog:
a changed/removed template fails closed, not silent replacement. No free-form
rule execution, automatic prompt editing, training or model calls.

`evaluate` expects [one row per arm per task](../evidence/comparison.jsonl).
Required fields: `version` (schema 1), `project`, `rule`, `revision` (positive
lesson version matching `--version`), `task_id`, `kind`, `arm` (`baseline` or
`candidate`), `test_outcome` (`passed` or `failed`), `retries`. `tokens` optional
for recording but required on **every** arm for eligibility. `kind` is
`instruction-pair` for actual measured with/without instruction runs or
`code-comparison` for code changes (never eligible). No other fields. For
real pairs, freeze a disjoint task list, checkout, model, tools and success
criteria, reset between arms, vary only the instruction, include failed attempts
in totals, and record every pair. Do not pass secrets. The software can match
IDs, not verify experimental discipline, renamed tasks or the veracity of counts.

`loop.evaluation` rejects malformed or duplicate arm input before recording.
A well-formed evaluation, **including a blocked one**, seals the version. Identical
replay is order-independent; changing the data is refused. New trials need a new
mined revision and fresh tasks. Every spent task is reserved within its project;
discovery, earlier trials (even other rules) and monitoring cannot be recycled.
The decision requires all of the following:

1. Uniform eligible provenance, identical arm ID sets, at least three pairs,
   no discovery or prior-use overlap.
2. More successes, no pass→fail, no individual retry increase.
3. Known costs and at least one success on each arm. Total cost including failures
   divided by successes must not increase. Integer cross-products avoid rounding;
   displayed ratios alone use floating point. Three is a minimum, not significance.

`loop.experiment.replay` only operates in a separate demo DB. It copies a fixed
request stream into fresh independent directories per arm and runs a built-in
file-backed order writer. Baseline writes all; the typed candidate policy keys by
request ID or, incorrectly, customer. Read-back orders must match ordered unique
request IDs. A mismatch triggers one actual rerun. Cost here counts whitespace
words in the tip and operation trace, including retries, **not model tokens**.
Distinct streams exist for good v1/v2 and bad v1 only. This checks the machinery,
not instruction following by an agent. There is no submitted program runner.

## State, monitoring and recovery

`loop.store.transaction` uses `BEGIN IMMEDIATE` for initialization, migrations,
validation of state and mutation. Simplicity over throughput: even reads and an
interactive approval take the writer lock. After a timeout retry the same command
and inspect `audit` before retrying a rollback. No remote writes. Input validation
and SQL parameters are separate from text rendering. Exit 2 indicates a rejected
command; empty DB files can remain. `PRAGMA application_id` selects AgentLoop.
The original `events` schema and rows remain intact; user_version 0 (original,
personal only) and 1 (mode metadata) upgrade transactionally through 2 (original
lesson/release tables), 3 (work and corrections), 4 (dispatch) and 5 (optional
metrics and dispatch immutability); newer versions are refused. Old work lacks
metrics. Back up a **closed**, dedicated DB before upgrading. After a failure
keep the original, inspect `PRAGMA integrity_check` and `PRAGMA foreign_key_check`
and restore a known-good complete backup under a fresh in-repo name. Do not mix
old binaries with migrated DBs or manually delete journals. Use the original
binary only with an original-format copy.

`loop.release` derives the live pointer from append-only approval and rollback
records. The latest eligible proposal still needs explicit approval for the
exact project/rule/revision; stale or retired versions cannot be activated anew.
Demo simulation cannot cross into personal storage. Audit records proposal,
decision and reasons, approval reviewer/scope, observations and rollback. They
are local, not signed; SQLite triggers deter updates/deletes, not an administrator.
`audit` is private operator output, never context for a harness.

`tips` filters project, exact trigger and active version, sorted by rule. Whole
lines only. `--source` identifies the consumer but never grants rights. Report
one new task ID per observation for the active revision. Identical replay while
active is idempotent; other reuse is rejected. `status` compares cumulative
observed pass rate, retries/task and cost/success with the evaluated candidate.
Missing or undefined cost alerts instead of assuming zero. Small samples can be
noisy; no automatic rollback. `rollback --confirm ROLLBACK` targets the current
revision and restores its prior approved pointer or none; records remain intact.