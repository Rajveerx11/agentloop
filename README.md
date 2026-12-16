# AgentLoop

Turn repeated coding corrections into short, project-specific tips for Claude Code and Codex. Compare each tip against a baseline before it can affect future prompts. **Manual approval is the default.**

[Daily setup](docs/daily-workflow.md) · [Architecture](docs/architecture.md) · [Benchmarks](docs/benchmarks.md) · [Contribute](CONTRIBUTING.md) · [Security](SECURITY.md) · [MIT](LICENSE)

## Try it without an account

```sh
git clone https://github.com/Rajveerx11/agentloop.git
cd agentloop
python3 -B -S examples/demo.py
```

The demo creates a temporary SQLite database, compares two rules, blocks the harmful one, simulates approval and rolls back. It makes no model calls and installs no hooks.

For the daily learning path, `python3 -B -S examples/phase4.py` runs real local checks
and feeds their outcomes to a launcher installed under a temporary home. It does
not touch client settings. [Phase 4 results and limitations](PHASE4_REPORT.md)
distinguish offline fixture checks from real paired agent evaluations.

## How it works

1. **Capture** limited signals from supported tools and recurring feedback. No model training.
2. **Propose** a lesson from repeated evidence. A proposal is not a live instruction.
3. **Compare** the same tasks with and without the lesson. Reject regressions and incomplete evidence.
4. **Apply** approved tips only when the project, trigger and byte budget match. Audit or roll back a version locally.

Use a trusted checkout, one operator per SQLite database, Python 3.11+ and Linux. The full grading suite requires Bubblewrap. This is an experimental local developer tool, not a hosted sandbox or enterprise access-control system.

The optional Claude Code and Codex hooks record private per-project activity counts,
notice supported check failures and retries, recognize concrete feedback such as
“The PRD is missing acceptance criteria.” and retrieve matching approved advice.
Use `agentloop doctor` to distinguish an initialized database from an observed prompt.
Hooks never read transcripts. Home-launched tools can count without attaching later
prompts to that project. [Offline recovery](docs/daily-workflow.md#offline-recovery)
is separate, explicit and dry-run first. The core CLI works without hooks.

Offline replay needs neither accounts nor network. The optional live wrapper
asks a signed-in CLI for a Python function, checks it in isolation, records
minimal feedback and returns source for human review. It is **not** a background
hook, session reader or autonomous repository editor. Never run returned source
on the host. See [benchmark limits](docs/benchmarks.md).

## Quickstart

Back up existing closed databases first: opening with this checkout upgrades
them to schema 5. No pip packages. From the repository root:

```sh
python3 -B -S -m loop.transfer replay evidence/phase3.jsonl
python3 -B -S -m loop.tasks
python3 -B -S -m tests.clean
```

Replay reconstructs the paired results and proposals, **not** discarded model
outputs. Expect 18 requests in the historical ledger, both gates false and zero
active bytes. `loop.tasks` actually runs positive and negative controls on 30
tasks (93 cases); it and the full tests require x86-64 glibc Linux, usable user
namespaces and `/usr/bin/bwrap` supporting `--disable-userns`. No unsafe fallback.

### Work on a function (optional, consumes subscription quota)

Use a private, dedicated project DB and stable nonsecret labels. Review the
one-line JSON in [queue](examples/queue.jsonl) and [drain](examples/drain.jsonl).
Only run with authorization to send the brief externally. Each `run` spends at
most one AgentLoop attempt; use a fresh task label per distinct task, not per retry.

```sh
mkdir -m 700 .agentloop  # only if absent
work() { python3 -B -S -m loop.work "$@" --project dispatch --db .agentloop/dispatch.db; }
work run claude --task enqueue --subscription-only --budget 160 < examples/queue.jsonl
work run codex --task dequeue --subscription-only --budget 160 < examples/drain.jsonl
work inspect --task enqueue
python3 -B -S -m agentloop mine --project dispatch --db .agentloop/dispatch.db
```

Replace `brief` with your **nonprivate** specification or small snippet. The
response must implement `solve(x)` with built-ins, no imports or I/O. `cases`
contains `[x, expected]` pairs held back from the agent. The optional aligned
`corrections` list labels specific checks; `null` marks a control. Exit 0 means
passed, 1 means failed or ungraded (inspect `status`), 2 means rejected/error.
`run` emits untrusted `source` in JSON; avoid logging it. `inspect` is local and
shows only metadata. An interrupted dispatch stays reserved; check before retrying.

If a completed **unassisted** task needs a human correction, pipe just the
structured fact, not prose. For example, only if this really is the correction:

```sh
printf '%s\n' '{"domain":"queue","concern":"overflow","edge":"overflow","object":"item","effect":"reject"}' | work correct --task enqueue
```

Two distinct supporting tasks are required; the examples may pass and produce
no lesson. Inspect an actual proposal with `python3 -B -S -m agentloop show
--project dispatch --db .agentloop/dispatch.db --rule derived-queue-overflow
--version 1` (substitute its real key). Evaluation requires separately measured
fresh pairs with matching harness/model/effort; see [contracts](docs/architecture.md).
Use the [personal approval and rollback flow](#personal-workflow), never the demo
for real work. `run` adds only supported, approved, matching advice within
0–192 bytes including the newline; the outcome and alerts are recorded automatically.

### Offline examples

```sh
python3 -B -S examples/demo.py
python3 -B -S -m unittest discover -s tests -v
```

The first example uses an empty disposable demo DB. A runner's corrections
lead to a tip for a different consumer (review); a harmful alternative is
blocked. The approval and adverse observation are simulations.

For a clean offline CI run, `python3 -B -S -m tests.clean` tests a disposable
copy of the Git **index**, not unstaged changes. Requires Git with
`--no-lazy-fetch`. The optional manual hosted workflow would require network
access for checkout and interpreter setup if dispatched; it is not run locally.

### Walk through the simulated CLI manually

Use a fresh in-repo filename for each walkthrough. Do not reuse the original
import database. Only `--demo` allows built-in replay and simulated approval.

```sh
al() { python3 -B -S -m agentloop "$@" --demo --db shop-demo.db; }
al ingest examples/runner.jsonl --format runner
al ingest examples/review.jsonl --format review
al ingest examples/bad.jsonl
al mine --project shop
al replay --project shop --rule dedupe-customer --version 1
al replay --project shop --rule test-double-submit --version 1
al tips --project shop --source reviewer --trigger order-form --budget 128
al approve --project shop --rule test-double-submit --version 1 --reviewer simulation --confirm SIMULATE
al tips --project shop --source reviewer --trigger order-form --budget 128
al observe --project shop --rule test-double-submit --version 1 --task demo-post --source reviewer --outcome failed --retries 1
al status --project shop --rule test-double-submit --version 1
al rollback --project shop --rule test-double-submit --version 1 --reviewer simulation --confirm ROLLBACK
al tips --project shop --source reviewer --trigger order-form --budget 128
al audit --project shop
```

The three `tips` responses should have empty, nonempty, then empty `text`.
Only pass `text` to the consumer, as advice. Its complete UTF-8 bytes including
separators must fit `--budget`; `versions` is metadata for reporting outcomes,
not text to inject. No source histories, owner names or examples in tips.

### Personal workflow

Lesson activation defaults to **manual**. For the installed daily integration,
see [per-project auto-apply](docs/daily-workflow.md#auto-apply-optional-per-project).
It changes only the final activation step, never the evaluation checks.

Omit `--demo`. Use a private directory under `.agentloop/` for sanitized
exports and a dedicated DB. Keep tasks unique across discovery, evaluation
and monitoring within a project. `ingest` then `mine` as above. Replace
`replay` with `evaluate PAIRS.jsonl --project PROJECT --rule CODE --version N
--db DB`. Use real, separately measured with/without-instruction runs, not
the supplied comparison as positive evidence. Check the JSON `eligible` and
`reasons` even on exit 0: a successfully recorded rejection is not approval.

Only after inspecting the version and evidence should the local human invoke
`approve --project PROJECT --rule CODE --version N --reviewer LABEL --confirm
APPROVE --db DB`. This also requires typing the exact displayed scope at a
terminal. Do not automate it. `tips`, `observe`, `status`, `audit` and
`rollback` follow the same syntax as above without demo mode. For observations
add `--tokens N` only when measured (`--words N` is simulation-only).

See [contracts, gates, trust and recovery](docs/architecture.md) for all
fields and limitations. The manual CI workflow is not needed locally.

## Original one-event command (compatible)

```sh
python3 -B -m unittest discover -s tests -v
python3 -B -S -m agentloop import examples/event.jsonl --db agentloop-demo.db
python3 -B -S -m agentloop import examples/event.jsonl --db agentloop-demo.db
sqlite3 -readonly -header -column agentloop-demo.db 'SELECT * FROM events; SELECT COUNT(*) AS rows FROM events; PRAGMA integrity_check;'
```

The optional last command uses the SQLite shell. A fresh DB gives `imported`,
then `duplicate`, with one row and integrity `ok`. If the DB already contains
the example, both runs give `duplicate`. Use a new local filename to start
fresh. Invalid input, write failures and conflicting replays exit with code 2.

### Version 1 contract

Supply exactly one UTF-8 JSON object on one line, at most 65,536 bytes including
any line ending. See [the synthetic example](examples/event.jsonl). Unknown
fields, duplicate keys and missing required fields are rejected.

- `version`: integer 1.
- `project`, `source`, `event_id`, `task_id`: synthetic labels matching
  `[a-z0-9][a-z0-9_-]{0,63}`. Use a stable event ID within each project/source.
- `test_outcome`: `passed`, `failed` or `not_run`.
- `correction`: object with a label `code` and optional string `detail`.
  The database stores only the code in `correction`; the input file is unchanged.
- `retries` and optional `tokens`: nonnegative signed 64-bit integers, not
  booleans. Omitted tokens become SQL NULL, not zero.

`(project, source, event_id)` identifies an event. Matching sanitized data is
a replay; changed retained data under the same identity is an error. No update
is performed. After a lock error, retry the same input against the same DB.

Use sanitized opaque labels only: a secret shaped like a label could survive validation.
Use trusted regular files in this checkout and a dedicated DB, not a shared or
untrusted SQLite file. Paths are checked, not sandboxed. The DB is plaintext;
filesystem permissions apply. `import` alone cannot activate anything.
