# AgentLoop in daily development

**Open Claude Code or Codex normally.** After one-time setup the first prompt in a project initializes its private database. No wrapper command, background polling, or per-repo install. No tip on a new project is expected. This feature is separate from the [isolated coding benchmark](benchmarks.md).

## What happens during a task

```mermaid
flowchart TD
 A[Submit a prompt] --> B{Inside a project under ~/Projects?}
 B -- No --> Z[Continue without advice]
 B -- Yes --> C[Count delivery in private project database]
 C --> D{Recognized concrete feedback?}
 D -- Yes --> E[Keep only allowed facts and a hashed task key]
 E --> F[Repeated across sessions? Propose a rule]
 F --> G[Evaluation and activation policy]
 D -- No --> H[Look for matching trigger words]
 H --> I{Supported and approved tip within budget?}
 I -- Yes --> J[Add short advice to this prompt]
 I -- No --> Z
 G --> K[Available on future matching prompts]
```

1. In `~/Projects/shop`, ask Claude to fix queue overflow. If no approved rule exists, AgentLoop returns nothing.
2. Correct a real mistake in a standalone sentence, for example `No, reject the item on queue overflow.` A second independent session with the same correction can create a **proposal**, not an active tip. Repeating it in one session does not count twice. Do not manufacture extra sessions to qualify a rule.
3. After independent evaluation and personal approval, a Codex prompt such as `Fix queue overflow in the worker` can receive matching advice. `Fix a typo` does not. A second project does not inherit shop's advice.
4. No manual JSON, mining command or wrapper is needed for this path. The hook is not a test runner. It cannot infer failures from all edits, read your mind, or prove a suggestion helps. Run normal project checks. For automatic grading of small pure functions use [the explicit wrapper](../README.md#work-on-a-function-optional-consumes-subscription-quota).

### Recognition limits

No special prefix is required. The [closed sentence patterns](../loop/signals.py) include:

- `You forgot to handle empty input.` (include the case, not a guessed return value)
- `The PRD is missing acceptance criteria.` / `You forgot to include success metrics in the PRD.`
- `You left out the opt-out link in the outreach email.` / `The outreach draft lacks a CTA.`
- `You omitted the sources from the report.`

`Maybe add sources?`, praise, ordinary requests, quoted examples, unsupported wording, silence and successful checks are not corrections. This intentionally misses many paraphrases. The original `Correction: ranking ties top-tie keep-last winner.` syntax also works. See the [allowed vocabulary](../loop/learning.py). A session per harness approximates a distinct task, not proof of independence. Review the evidence. Triggers like `prd-acceptance` require both words in the new prompt. At most 160 bytes of advice plus a fixed prefix are returned. Repeated injections can cost tokens; no savings are promised.

### Launch directory versus tool target

Launch at home or inside a checkout. A supported tool can establish scope from
its structured workdir, file/directory path, patch headers, literal `cd DIR &&`
or direct file operands (for example `cat /absolute/path`). All project signals
must agree. Nested non-Git directories share their parent project. Symlinks,
parent traversal, remote flags, diagnostics, mixed roots and unsupported shell
syntax can drop events. No command is executed. Prompts and Stops still need a
project cwd. A path in prose never selects a project; explicit path references
can suppress a prompt entirely. No home prompt gets a tip or a correction from
the preceding tool, even with the same session ID. Project cwd is not proof of
user intent; ordinary names in prose are not a reliable workspace indicator.

### Checks and usage

Shell hooks classify a small set of direct test, lint, typecheck and build commands such as `pytest`, `python -m unittest`, `npm test`, `npm run lint` and `cargo build`. Retry matching uses the resolved execution directory. A check result describes the **tool**, not task correctness. Claude distinguishes foreground Bash success from `PostToolUseFailure`; a failure can also mean a tool error. Codex needs an explicit result such as an exit code or recognized client envelope, not just `PostToolUse`. Conflicting or incomplete results may be `unknown`. Tool output prose and `Stop` never establish a pass.

The same tool call ID within a harness/session/project counts once for checks. A failed check followed by a pass of that same command in the same session and directory counts as a recovery, not proof of a fix. Delivery order matters. Repeated failures of a check family across sessions are diagnostics only; they never enter learning or evaluation. `last_stop_tokens` is the most recent Stop usage snapshot, **not** a cumulative bill. Only an explicit nonnegative `usage.total_tokens` or complete input/output counters (including both cache buckets for Claude) qualify. Missing or invalid is `null`, measured zero is `0`. Many client versions expose no such field. No transcript fallback or estimates.

## One-time installation

Linux with `/usr/bin/python3` 3.11+ and a trusted checkout. Review `install_daily.py` and `loop/daily.py` first. Run from the AgentLoop checkout, never an unknown project:

```sh
/usr/bin/python3 -ISB install_daily.py
~/.local/bin/agentloop status
```

This copies a snapshot to `~/.local/share/agentloop` and creates `~/.local/bin/agentloop`. It refuses to overwrite an existing install. `status` runs inside a project; it prints the project key, database path and proposals. Outside `~/Projects/<name>` it is silent. `ensure` is idempotent and initializes storage only. Project roots are the nearest nested Git checkout or the first directory beneath `~/Projects`. Plain nested directories share that first directory. Renames change the key; different worktrees are separate. Do not reuse project paths for unrelated work without first archiving their databases.

### Connect your CLIs

Back up your settings. Merge these groups into the **existing `hooks` object** of `~/.claude/settings.json`, without duplicating commands. Replace `/ABSOLUTE/HOME` with your home path. Use a shell-quoted absolute executable path if it contains spaces. For `~/.codex/hooks.json`, use `hook codex`, omit `PostToolUseFailure` and use matcher `^(Bash|exec_command|shell_command|shell|apply_patch|exec|Read|Write|Edit|MultiEdit|Glob|Grep|read_file|write_file|list_dir|grep_files)$`. These are user-level settings: new projects under `~/Projects` need no configuration files.

```json
{
  "UserPromptSubmit": [{"hooks": [{"type":"command", "command":"/ABSOLUTE/HOME/.local/bin/agentloop hook claude", "timeout":2}]}],
  "PostToolUse": [{"matcher":"^(Bash|Read|Write|Edit|MultiEdit|NotebookEdit|Glob|Grep|LS)$", "hooks": [{"type":"command", "command":"/ABSOLUTE/HOME/.local/bin/agentloop hook claude", "timeout":2}]}],
  "PostToolUseFailure": [{"matcher":"^(Bash|Read|Write|Edit|MultiEdit|NotebookEdit|Glob|Grep|LS)$", "hooks": [{"type":"command", "command":"/ABSOLUTE/HOME/.local/bin/agentloop hook claude", "timeout":2}]}],
  "Stop": [{"hooks": [{"type":"command", "command":"/ABSOLUTE/HOME/.local/bin/agentloop hook claude", "timeout":2}]}]
}
```

Restart both clients. Inspect `/hooks` and approve the exact local command if prompted. Never bypass trust. A client that disables hooks, uses a different profile, or ignores user settings will not run this integration. Only Claude Code and Codex have these event handlers. For other tools that read global instructions, add this fallback line:

> For new projects under ~/Projects, run `~/.local/bin/agentloop ensure` from the project root once. If absent, follow the trusted AgentLoop installation guide.

This fallback initializes storage, not prompt capture. A global instruction is guidance, not an enforcement mechanism.

## Auto-apply (optional, per project)

Manual approval is the default, including for new projects. In a project terminal:

```sh
agentloop activation          # check mode
agentloop activation auto     # enable for this project only
agentloop activation manual   # require approval again
```

Auto mode activates a **newly evaluated** instruction only when it passes the existing evidence, quality, cost, support and version checks. It does not evaluate proposals for you, spend quota, activate older results or re-enable rolled-back versions. Enable it only for trusted evaluation data. The next matching prompt can use the lesson. Audit entries identify `agentloop-auto`. Switching to manual stops future automatic activations; use `rollback` to retire an active version. Use `agentloop status` to find the database for this project.

## Check and manage it

`agentloop status` and `agentloop doctor` are read-only, even before the first event. `initialized: true` only means a database exists. Check `harnesses.claude` and `harnesses.codex` separately: `events` counts deliveries (including replays and scoped errors), `last_seen` is UTC, `duplicates` counts repeated evidence, `last_errors` contains fixed categories, and `tips`/`tip_bytes` count advice responses and bytes excluding the prefix, not proof it was followed. The learning counts can all stay zero during normal use.

For a one-time live check, compare `agentloop doctor` before and after a normal prompt in each restarted client. Look for an increment in that client's `UserPromptSubmit`, not just a Stop or a file. `unseen_events` are not necessarily errors. If unchanged, inspect `/hooks`, trust, account/profile, permissions and cwd. Offline: `python3 -B -S -m unittest tests.test_daily tests.test_daily_hooks`. On Linux with bubblewrap, `python3 -B -S -m tests.installed_daily` exercises the actual installed launcher with disposable data, not a live client.

For review, change directory to `~/.local/share/agentloop` and use the project key and DB from `status` with the [personal CLI workflow](../README.md#personal-workflow). Review via `show`, evaluate on fresh paired tasks, then in manual mode approve from a terminal **only** if the checks qualify. `audit` gives history and `rollback` retires a version. The hook does not run paid experiments, auto-approve, publish, or train a model. Previous pilot tips are not automatically active.

For a home-launched session, compare `PostToolUse` inside the target project
after a normal file operation. A matcher cannot make the client emit an event.
Codex may expose a normalized shell tool, intercepted patch, outer code-mode
call, or no supported payload. Neither a schema nor historical data proves delivery.

## Offline recovery

Optional and separate from hooks. Stop clients and make private backups of
the runtime, settings and existing personal databases (SQLite backup API).
Only with permission to inspect local sessions for **both** selected roots,
from the trusted installed directory `~/.local/share/agentloop`:

```sh
python3 -B -S -m loop.recovery "$UTC_CUTOFF" "$ROOT_A" "$ROOT_B"
# Review counts, then repeat the identical command with --apply and the top-level digest.
python3 -B -S -m loop.recovery "$UTC_CUTOFF" "$ROOT_A" "$ROOT_B" --apply "$DIGEST"
python3 -B -S -m loop.recovery "$UTC_CUTOFF" "$ROOT_A" "$ROOT_B"
```

Use a fixed past ISO timestamp with zone, and two different absolute direct
children of `~/Projects`. The preview is read-only. Both plans are checked
under ordered write locks before insert. Commits are per database: after an
interruption, preview again; expect `new: 0` for completed roots. Verify
integrity, activation and `agentloop doctor` in each root. `historical` is not
`harnesses`: no live receipt, retry, usage, approval, evaluation or lesson is
created. Supported explicit feedback stays as closed facts for review only.
The optional `history_evidence` table retains native-ID hashes, source, UTC
event time, import time, cutoff, basis, nested flag and optional facts/checks.
Older v5 readers ignore it. To undo, disable imports and restore prior code
and only the affected matchers. Keep newer data; restore DB snapshots to fresh
names for comparison, never overwrite intervening live activity.

The reader locally filters regular top-level Claude project JSONL sessions
and Codex CLI/editor rollouts (active and archived). Only home or selected
cwd records qualify. No global prompt history, logs, subagent folders or
project file contents. Tool evidence requires a matching result ID; a result
does not establish success. One Codex user text per stable turn or Claude
user message UUID can qualify. Missing IDs, compound commands, metadata,
forks, ambiguity, truncation, moved roots, unsupported versions, lines over
8 MiB and live overlap can reduce coverage. Existing live receipts or work
exclude the entire affected source in that project because legacy counters
cannot identify individual deliveries. The summary is a lower bound.

`cwd-exec` means an outer Codex call in a project session, not proof of any
inner file operation. `named-workdir` recognizes one narrow literal helper
definition and an explicit named invocation, never executing program text.
Offline only, a paired definition may supply the named binding later in the
same turn, not after a new store, turn or session. Live hooks never carry it
over. No inner status is inferred. Treat local history as unauthenticated.

## Privacy, recovery and removal

Live hooks use only the supplied event in memory. They store aggregate receipts, closed facts and one row per recognized check with scoped digests for retry/session/call matching. No raw prompt, transcript, command, output or session ID is saved. Digests are not encryption. Protect these local plaintext files. Never supply credentials as feedback. No test result is implied by a correction (`not_run`, no tokens, zero execution time). The CLI still sees your prompt and returned advice. Input over 512 KiB, invalid JSON, unsupported scope or a database unavailable after a short lock wait can leave **no receipt**. Hooks return no context on errors and do not block work.

To pause, remove only AgentLoop's hook entries and the optional global fallback line; restart your clients. Keep your databases. To upgrade, stop sessions, back up the private installation including databases and hook settings, inspect changes, move the old installation and launcher aside, run the installer from the trusted revision and restore a **copy** of the saved `.agentloop/daily` directory. Check permissions and status before re-enabling. Older v5 code ignores the new diagnostic tables but may not understand newer correction vocabulary. Keep the newer data; do not replace it with a stale backup. Do not use a demo database for personal work.