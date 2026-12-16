"""Install a private, pinned copy. Does not edit user hooks or download anything."""
import os
from pathlib import Path
import shutil
import sys


def install(home: Path):
    os.umask(0o077)
    root = Path(__file__).resolve().parent
    target = home / '.local/share/agentloop'
    command = home / '.local/bin/agentloop'
    if target.exists() or command.exists() or command.is_symlink():
        raise SystemExit('Existing installation or name collision. Nothing overwritten.')
    target.mkdir(mode=0o700, parents=True)
    (target / 'loop').mkdir()
    (target / '.agentloop/daily').mkdir(parents=True)
    for name in ['agentloop.py', 'loop/__init__.py', 'loop/contracts.py', 'loop/store.py', 'loop/links.py',
                 'loop/holdouts.py', 'loop/provisional.py',
                 'loop/learning.py', 'loop/subjects.py', 'loop/lessons.py', 'loop/release.py',
                 'loop/evaluation.py', 'loop/experiment.py', 'loop/signals.py', 'loop/receipts.py', 'loop/feedback.py',
                 'loop/attribution.py', 'loop/code_mode.py', 'loop/history.py', 'loop/recovery.py', 'loop/doctor.py']:
        shutil.copyfile(root / name, target / name)
    shutil.copyfile(root / 'loop/daily.py', target / 'loop/daily.py')
    command.parent.mkdir(parents=True, exist_ok=True)
    with command.open('x') as f:
        f.write('#!/usr/bin/python3 -ISB\nimport sys\nsys.path.insert(0, ' + repr(str(target)) + ')\nfrom loop.daily import main\nmain()\n')
    command.chmod(0o700)
    print(command)


if __name__ == '__main__':
    install(Path.home())
