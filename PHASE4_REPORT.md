# Phase 4 P0 — daily learning, 2026-12-16

Base: `0222965`. **Local checkout only; live installation pending.** No live
client, provider, credential, trust, history, project database, production
installation or remote repository was used for the experiment. No new dependency,
model download or model training. This measures offline behavior, not field impact.

## Try it without installing anything in your account

Use a trusted checkout on Linux with Python 3.11+, SQLite with `unixepoch()`
(3.38+), and `/usr/bin/python3`. The original sandbox tests require x86-64 glibc,
user namespaces and `/usr/bin/bwrap` supporting `--disable-userns`. No pip setup.
Run from the repository root. The following commands use disposable data:

```sh
python3.14 -B -S examples/phase4.py
python3.14 -B -S -m tests.phase4_metrics
python3.11 -B -S -m tests.phase4_metrics
python3.11 -B -S -m tests.phase4_installed
python3.14 -B -S -m tests.phase4_installed
python3.14 -B -S -m unittest tests.test_daily tests.test_daily_hooks tests.test_recovery
python3.11 -B -S examples/demo.py
python3.11 -B -S -m tests.clean
python3.14 -B -S -m tests.clean
git diff --check 0222965
```

`tests.clean` tests the Git index, not unstaged files. `phase4_installed` runs
`tests.installed_daily` under a new temporary HOME with a newly copied launcher;
it never selects the operator's installation. The launcher uses `/usr/bin/python3`
(3.14.10 here) regardless of the calling test interpreter. The demos and test
helpers own and clean their temporary directories. For a manual check, look for
four `[1,0]` exit pairs, four links, two passed fixture results and zero eligible
lessons or tips. Timing varies. `examples/demo.py` is the separate legacy
simulation, not the new daily flow.

## Results observed

| Check | Result |
|---|---|
| Baseline daily and daily_hooks before edits, Python 3.11 | 29/29 passed, 14.361 s |
| Full clean-index suite, Python 3.11.18 | 124/124 passed, 57.627 s |
| Full clean-index suite, Python 3.14.10 | 124/124 passed, 33.629 s |
| Original daily, daily_hooks and recovery, Python 3.14 | 34/34 passed, 15.469 s |
| Additional isolated pinned-launcher suite, 3.11 / 3.14 drivers | 22/22 in 15.234 s / 22/22 in 15.706 s |
| Classifier development regressions | exact operands 30/30 positives; 0/30 negative false positives |
| Separate authored challenge, after writing the grammar | exact 16/20 positives, 4/20 abstentions, 0/20 wrong facts; 0/20 negative false positives |
| Eight v1 fixture suites with their reference policies | 16/16 expected changes, 0/18 unintended changes on controls |
| Warm classifier, 4,000 calls per version, one run | 45.14 ms total on 3.11; 42.09 ms on 3.14 |
| Phase 4 demo, 22 launcher processes | 81.21 ms median, 101.65 ms maximum, 0 hook errors |

These are small, manually authored samples, not random draws or independent
research validation. The challenge includes wording such as “The function falls
over when the input is empty” which this grammar misses. Zero observed false
positives is not a guarantee. The timing sample includes startup/SQLite in the
launcher row, not in the warm classifier row. No production-scale DB benchmark.

The Phase 4 demo runs **real Python unit checks** on four reviewed local fixture
tasks: comma parsing, path segment counting, item capacity and byte capacity.
Each failed an assertion before a local edit and passed the same check afterwards.
The harness constructed Claude/Codex-shaped deliveries using those exit statuses;
it did not observe actual client delivery or ask an agent to make the edits.
4/4 chains linked to their corrections. Two distinct task sessions per concern
produced two proposals; both passed provisional checks (4 positives, 6 negatives),
0/2 eligible, zero tips, manual mode. A second quiet project had zero corrections.
The legacy CLI simulation separately rejected the bad rule with two regressions
in six pairs and returned no tip after rollback. Its units are simulated words.

Red/green examples: before implementation the feedback test reported missing
`detector` and missed an empty-input paraphrase; link tests lacked `corroborated`;
a same-session reversal left `supported=True`; a daily correction mined unrelated
imports; queue tests lacked `offline`; a named test selector produced zero links
instead of one. The new tests pass with these changes. Other checks cover replay,
concurrent writers, ambiguous outcomes, wrong sessions/directories/projects,
failed or replayed edits, test-file edits, unrelated commands, expiry, malformed
payloads, locks, unsupported and multi-assertion cases, a deliberately wrong
queue policy, overbroad trigger mutation, retry exhaustion, privacy markers,
manual/opt-in activation, reservation overlap and rollback. A populated pre-Phase-4
v5 fixture retained old receipts and check rows; read-only inspection left its
bytes unchanged and post-write integrity/foreign-key checks were clean.

## What happens automatically and why

1. **Detection.** `loop/feedback.py` reduces one short English statement to
   allowed trigger, edge, object and effect values. A local grammar was chosen
   over model inference for predictable latency and no external disclosure.
   It handles explicit constraints, omissions, some negations and paraphrases,
   not general conversation. Supported topics include empty input, queue
   overflow, duplicate records, PRDs, outreach and report sources. Quotes,
   questions, ambiguous multi-clause statements and unsupported requests should
   not become instructions. The explicit closed `Correction:` format remains.
2. **Evidence.** `loop/links.py` requires an observed focused failure (explicit
   exit 1), fresh compatible correction, successful structured single-module
   edit (`success: true`) and same-command recheck (explicit exit 0). The
   project, harness, session and effective directory must agree. The 15-minute
   window ends on Stop, a different processed prompt, mismatched edit or another
   check. Only narrow pytest/unittest names for `empty_input`, `queue_overflow`
   and `duplicate_records` qualify, including named selectors. Broad runs,
   arbitrary patch text, shell edits and many real client response formats cannot
   corroborate. A link is supporting history in `show`, **not** proof of cause,
   a graded correction or another vote. A retry alone stays diagnostic.
3. **Mining.** The hook mines the corrected trigger only. The established
   structured miner requires two distinct tasks agreeing on an assertion.
   A harness/session per operand is a proxy for task identity; mirrored or
   renamed sessions can inflate support. Replays do not add support. Immutable
   snapshots retain evidence IDs. An opposing effect, even in the same session,
   vetoes support without changing the previous snapshot. Same-session dissent
   has a separate immutable conflict row, not another independent task vote.
   No backfill from private history or queueing of unrelated legacy imports.
4. **Offline queue.** `loop/provisional.py` stores one job per daily rule/version.
   Under the existing SQLite write transaction it runs at most one job per
   processed delivery. A runner exception retries on later deliveries, up to
   three attempts. No daemon. A single valid assertion, at most 16 KiB of
   evidence, a 160-byte tip and a matching reviewed suite are required.
   `loop/holdouts.py` has fixed, separate request/state/oracle examples, not
   discovery inputs. It checks the actual trigger matcher and a small typed
   interpretation of the assertion against expected changes and no-change
   controls. It cannot evaluate arbitrary text or code, invoke a shell, read
   project files or demonstrate instruction following. The same suite can be
   reused across revisions; repeats are not new independent agent evidence.
   Fixture semantics (e.g. first row wins) may differ from the desired project
   policy. Unknown effects or missing fixtures are `unsupported`, not passes.
5. **Release.** `offline` results are always `kind: provisional, eligible: false`.
   They neither seal a revision nor write `evaluations`, `reserved` or approval
   history. Real paired `instruction-pair` evidence still requires fresh disjoint
   tasks, a consistent profile, quality/retry/cost gates, current support and
   version checks. Operator-submitted evidence is not authenticated. Manual is
   the default; project opt-in only affects qualifying fresh real evaluations.
   No automatic opt-in, changes to rollback, or increased injection budget.

## Diagnosing a quiet project

After a separately authorized installation, compare read-only `agentloop status`
and `agentloop doctor` before/after normal work in the same project. Check store
availability and per-harness prompt delivery before conclusions about learning.
No delivery is not a detector miss. `detector.ordinary` means no recognized cue;
`abstained` includes unsupported cues and long prompts; `accepted` includes
replays. Check errors, last_errors, duplicates, distinct corrections,
corroborated and proposals separately. A classifier exception rolls back the
partial delivery and records a fixed error when storage is available. Unsupported
scope and lock timeouts can leave no receipt. Old receipts have no retrospective
detector breakdown. Counts cannot establish recall without labeled examples.
`offline` distinguishes pending, passed, failed, unsupported, error, superseded
and contradicted jobs. A proposal is not an approved lesson.

## Storage, deployment and recovery

Optional v5 tables: `hook_detector`, `hook_pending`, `hook_edits`, `hook_links`,
`hook_trials`. Created transactionally on delivery, not by status/doctor.
No user-version bump. The new stored fields are counts, closed labels, IDs,
scoped digests, timestamps and links, not prompts, project code, commands,
logs or session strings. Digests are not encryption. Protect the private DB;
receipts, edit IDs, snapshots and results accumulate. Older/newer incompatible
schemas remain refused by hooks. No pip packages or external model service.

For **future authorized** installation or upgrade, follow the backup and
snapshot instructions in [daily workflow](docs/daily-workflow.md); a checkout
commit does not refresh a pinned launcher. Stop clients and preserve the private
runtime, SQLite backups and settings before changes. Never bypass trust. To
pause, disable only this integration. To retire an active version use the
existing scoped `rollback` workflow; switching to manual alone does not retire
it. To revert code, use the prior reviewed runtime with a separate compatible
copy of the DB after checking integrity and newer activity. Older v5 readers
ignore optional tables. Keep newer data; never overwrite a live DB or remove
sidecars to clear errors. No live deployment or recovery was attempted.

No real paired agent tasks, production lesson reuse, token savings or measured
reduction in repeated errors were established. **100 real tasks, 20 lessons,
10 reused, 30% fewer repeated errors and 20% fewer tokens remain long-term
targets**, not acceptance quotas or measured gains.
