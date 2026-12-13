"""Python function grading on Linux x86-64. No fallback to host execution."""
import json
from pathlib import Path
import subprocess
import sys
import sysconfig

from .contracts import ImportProblem


def command() -> list[str]:
    loader = '/lib64/ld-linux-x86-64.so.2'
    lib = Path(sysconfig.get_path('stdlib')).resolve()
    target = '/usr/lib/' + lib.name
    args = ['/usr/bin/bwrap', '--unshare-all', '--unshare-user', '--disable-userns',
            '--die-with-parent', '--new-session', '--cap-drop', 'ALL', '--clearenv',
            '--hostname', 'grader', '--ro-bind', loader, loader,
            '--ro-bind', str(Path(sys.executable).resolve()), '/usr/bin/python3',
            '--ro-bind', str(lib), target, '--tmpfs', target + '/site-packages',
            '--remount-ro', target + '/site-packages',
            '--ro-bind', str(Path(__file__).with_name('_worker.py')), '/worker.py']
    for name in ('libpthread.so.0', 'libdl.so.2', 'libutil.so.1', 'librt.so.1', 'libm.so.6', 'libc.so.6'):
        path = next((p / name for p in (Path('/usr/lib'), Path('/lib/x86_64-linux-gnu'))
                     if (p / name).is_file()), None)
        if not path:
            raise ImportProblem('missing sandbox runtime')
        args.extend(['--ro-bind', str(path), '/usr/lib/' + name])
    for path in lib.parent.glob('lib' + lib.name + '.so*'):
        args.extend(['--ro-bind', str(path.resolve()), '/usr/lib/' + path.name])
    return args + ['--dir', '/work', '--chdir', '/work', '--remount-ro', '/', '--',
                   loader, '--library-path', '/usr/lib', '/usr/bin/python3', '-I', '-B', '-S', '/worker.py']


def check(source: str, cases: list) -> list[int]:
    """Only arguments cross the boundary. Compare JSON types and values outside."""
    if not cases or len(source.encode()) > 8192:
        raise ImportProblem('invalid function or cases')
    payload = json.dumps([source, [x for x, _ in cases]], allow_nan=False).encode()
    try:
        child = subprocess.run(command(), input=payload, stdout=subprocess.PIPE,
                               stderr=subprocess.DEVNULL, env={}, cwd='/', timeout=4)
    except (OSError, subprocess.TimeoutExpired):
        raise ImportProblem('sandbox unavailable or timed out') from None
    if not child.stdout.startswith(b'ready\n'):
        raise ImportProblem('sandbox did not initialize')
    try:
        values = json.loads(child.stdout[6:])
        if not child.returncode and isinstance(values, list) and len(values) == len(cases):
            return [i for i, (_, expected) in enumerate(cases)
                    if json.dumps(values[i], sort_keys=True) != json.dumps(expected, sort_keys=True)]
    except (ValueError, RecursionError):
        pass
    return list(range(len(cases)))


def probe() -> None:
    if check('def solve(x): return x + 1', [(3, 4)]):
        raise ImportProblem('sandbox self-test failed')
