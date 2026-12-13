"""Disposable, synthetic walkthrough. Only the CLI touches SQLite."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def demo(db: Path) -> dict:
    def cli(*args: str) -> dict:
        cmd = [sys.executable, '-B', '-S', '-m', 'agentloop', *args, '--db', db, '--demo']
        return json.loads(subprocess.check_output(cmd, cwd=ROOT, stdin=subprocess.DEVNULL, timeout=10))

    project = ('--project', 'shop')
    rule = (*project, '--rule', 'test-double-submit', '--version', '1')
    other_agent = ('tips', *project, '--source', 'review', '--trigger', 'order-form', '--budget', '128')
    cli('ingest', 'examples/runner.jsonl', '--format', 'runner')
    cli('ingest', 'examples/bad.jsonl')
    cli('mine', *project)
    good = cli('replay', *rule)
    bad = cli('replay', *project, '--rule', 'dedupe-customer', '--version', '1')
    before = cli(*other_agent)
    cli('approve', *rule, '--reviewer', 'simulation', '--confirm', 'SIMULATE')
    retrieved = cli(*other_agent)
    # Deliberately adverse synthetic observation to exercise monitoring.
    post = cli('observe', *rule, '--task', 'demo-post', '--source', 'review',
               '--outcome', 'failed', '--retries', '1')
    cli('rollback', *rule, '--reviewer', 'simulation', '--confirm', 'ROLLBACK')
    history = cli('audit', *project)['history']
    return dict(simulation=True, good=good, bad=bad, before=before, retrieved=retrieved,
                alerts=post['alerts'], rolled_back=cli(*other_agent), audit=[e['kind'] for e in history])


if __name__ == '__main__':
    with tempfile.TemporaryDirectory(dir=ROOT) as folder:
        print(json.dumps(demo(Path(folder) / 'simulation.db'), indent=2))
