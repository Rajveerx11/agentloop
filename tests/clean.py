"""Offline CI entry point: test only the staged/committed project in a fresh copy."""
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    with tempfile.TemporaryDirectory(dir=ROOT) as folder:
        paths = subprocess.check_output(['git', 'ls-files', '-z', '--', 'agentloop.py', 'install_daily.py', 'loop',
                                         'tests', 'examples', 'evidence'], cwd=ROOT)
        subprocess.run(['git', '--no-lazy-fetch', 'checkout-index', '--prefix=' + folder + '/',
                        '-z', '--stdin'], input=paths, cwd=ROOT, check=True)
        cmd = [sys.executable, '-B', '-S', '-m', 'unittest', 'discover', '-s', 'tests', '-v']
        subprocess.run(cmd, cwd=folder, check=True, timeout=300)


if __name__ == '__main__':
    main()
