# Cross-agent pilot

Six paired coding tasks tested whether one CLI could use a convention learned from the other. Each arm ran once. The conventions were deliberately missing from the baseline prompts. This measures a specific transfer of information, not general coding ability.

| Target | Convention | Tests passed without → with | Reported tokens without → with |
|---|---|---|---|
| Claude Code | Keep the last winner on a tie | 0/3 → 3/3 | 2,415 → 2,776 |
| Codex | Exclude the left endpoint | 0/3 → 2/3 | 46,899 → 43,313 |

**Neither lesson qualified.** With no successful baseline, tokens per baseline success are undefined; the Codex backend model also could not be confirmed. No savings or general productivity improvement have been established. Claude counts input, cache creation, cache reads and output. Codex cache reads are already part of input; reasoning is part of output. These numbers are not billing estimates.

The [sanitized measurements](../evidence/phase3.jsonl) contain outcomes and usage, not source responses. Reproduce scoring from the repository root without calling a provider:

```sh
python3 -B -S -m loop.transfer replay evidence/phase3.jsonl
```

The other evidence files are regression fixtures for earlier negative results. Do not use any of these fixtures as approval evidence. Assess new tips on fresh, independent tasks. See [evaluation contracts](architecture.md).
