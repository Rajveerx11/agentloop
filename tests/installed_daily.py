"""Opt-in smoke test of the pinned launcher. No real database mount or network."""
from pathlib import Path
import unittest

from tests import test_daily_hooks


class Installed(test_daily_hooks.Hooks):
    def launcher(self):
        local = Path.home() / '.local'
        cli = local / 'bin/agentloop'
        runtime = local / 'share/agentloop'
        self.data = self.home / 'daily'
        self.data.mkdir(mode=0o700)
        projects = self.home / 'Projects'
        return ['/usr/bin/bwrap', '--unshare-all', '--die-with-parent', '--ro-bind', '/usr', '/usr',
                '--symlink', 'usr/lib', '/lib', '--symlink', 'usr/lib', '/lib64', '--dev', '/dev',
                '--ro-bind', projects, projects, '--ro-bind', cli, cli,
                '--ro-bind', self.home / '.codex', self.home / '.codex',
                '--ro-bind', self.home / '.claude', self.home / '.claude',
                '--ro-bind', runtime / 'loop', runtime / 'loop',
                '--bind', self.data, runtime / '.agentloop/daily', '--', cli]

    def status(self, cwd=None, command='status'):
        report = super().status(cwd, command)
        # Assertions and the intentional lock in the parent must target scratch too.
        report['database'] = str(self.data / Path(report['database']).name)
        return report


if __name__ == '__main__':
    unittest.main(verbosity=2)
