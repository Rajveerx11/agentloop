# Contributing to AgentLoop

Start with an issue describing the problem and a small, synthetic example. For security concerns use [private reporting](SECURITY.md), not a public issue.

1. Fork the repository and create a branch off `main`. Keep each change focused.
2. Use Python 3.11+ with SQLite on Linux. No pip install, credentials, hooks or model calls are needed for offline development. For the full suite use x86-64 glibc Linux with user namespaces enabled and `/usr/bin/bwrap` supporting `--disable-userns`. Never disable isolation to pass a test.
3. Add a regression test and run the commands below. Run tests only in a trusted checkout. For changes to hook handling, use disposable projects, not real logs.

```sh
python3 -B -S examples/demo.py
python3 -B -S -m unittest discover -s tests -v
git diff --check
```

`python3 -B -S -m tests.clean` tests the Git index in a fresh directory. Stage your intended changes first. If a platform check is unavailable, say so in the pull request.

4. Explain what changed, why, which tests ran and any privacy or compatibility impact. Include documentation for changes to commands or storage. Submit a pull request to `main`.

Never commit local databases, credentials, transcripts, personal prompts, raw tool output, private paths or live run receipts. Keep the manual default, project isolation and evidence checks intact. By contributing you agree that your contribution is licensed under the [MIT License](LICENSE).
