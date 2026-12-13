"""Fixed simulated order processor. No plugins, shell, model or submitted code."""
from pathlib import Path
import shutil
import tempfile

from .contracts import ImportProblem, ROOT
from .evaluation import Trial
from .lessons import BAD_DEMO, CATALOG, Key, Tip

# Each letter is a request ID. All requests in one task belong to one customer.
# Distinct workloads per experiment; no relabelling a spent set as unseen.
SUITES = {
    ('test-double-submit', 1): ('ab', 'abc', 'aa', 'aba', 'aabb', 'abcb'),
    ('test-double-submit', 2): ('abcd', 'abcde', 'abb', 'abbc', 'abca', 'aabcc'),
    ('dedupe-customer', 1): ('abcdef', 'abcdefg', 'aaa', 'abab', 'aabc', 'abbcc'),
}


def _run(directory: Path, tip: Tip | None) -> tuple[bool, int, int]:
    requests = (directory / 'requests').read_text().splitlines()
    expected = list(dict.fromkeys(requests))
    trace = [] if tip is None else list(tip)
    receipt = directory / 'orders'
    for attempt in range(2):
        seen = set()
        with receipt.open('w') as out:
            for request in requests:
                trace.append(f'customer submitted order request {request}')
                identity = 'customer' if tip == BAD_DEMO else request
                if tip and identity in seen:
                    trace.append('duplicate skipped')
                    continue
                seen.add(identity)
                print(request, file=out)
                trace.append(f'created order for request {request}')
        passed = receipt.read_text().splitlines() == expected
        if passed:
            break
    return passed, attempt, len(' '.join(trace).split())


def replay(key: Key, tip: Tip) -> list[Trial]:
    suite = SUITES.get((key.rule, key.version))
    if not suite or tip not in (CATALOG['test-double-submit'], BAD_DEMO):
        raise ImportProblem('no controlled suite for this version')
    trials = []
    with tempfile.TemporaryDirectory(dir=ROOT) as work:
        for sequence in suite:
            seed = Path(work) / sequence
            seed.mkdir()
            (seed / 'requests').write_text('\n'.join(sequence))
            for arm, policy in [('baseline', None), ('candidate', tip)]:
                copy = shutil.copytree(seed, Path(work) / f'{sequence}-{arm}')
                trials.append(Trial('sim-' + sequence, 'simulation', arm, *_run(copy, policy)))
    return trials
