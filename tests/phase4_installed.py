"""Run the existing bubblewrap launcher suite against a throwaway installation."""
from pathlib import Path
import subprocess
import sys
import tempfile

from loop.contracts import ROOT


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as folder:
        home = str(Path(folder).resolve())
        env = dict(HOME=home, TMPDIR=home, PATH='/usr/bin')
        subprocess.run(['/usr/bin/python3', '-ISB', 'install_daily.py'], env=env, cwd=ROOT,
                       check=True, stdout=subprocess.DEVNULL, timeout=10)
        subprocess.run([sys.executable, '-B', '-S', '-m', 'unittest', 'tests.installed_daily'],
                       env=env, cwd=ROOT, check=True, timeout=180)
