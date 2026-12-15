"""Default user-level settings only. Never invoke a client or run a configured matcher."""
import json
import os
from pathlib import Path
import shlex
import shutil
import sqlite3
import tomllib

from .attribution import TOOLS
from .contracts import ImportProblem, ROOT, _unique_keys
from .receipts import EVENTS, SOURCES, status

STATE_NAMES = {'UserPromptSubmit': 'user_prompt_submit', 'PostToolUse': 'post_tool_use', 'Stop': 'stop'}


def _settings(path: Path) -> dict:
    if path.resolve() != path or (path.exists() and not path.is_file()):
        raise ValueError
    try:
        with path.open('rb') as stream:
            raw = stream.read(1024 * 1024 + 1)
    except FileNotFoundError:
        return {}
    if len(raw) > 1024 * 1024:
        raise ValueError
    text = raw.decode('utf-8')
    return tomllib.loads(text) if path.suffix == '.toml' else json.loads(text, object_pairs_hook=_unique_keys)


def _configuration(home: Path, source: str, launcher: Path) -> dict:
    codex = source == 'codex'
    path = home / ('.codex/hooks.json' if codex else '.claude/settings.json')
    settings = _settings(path)
    config = _settings(path.with_name('config.toml')) if codex else {}
    states = config.get('hooks', {}).get('state', {})
    disabled = (config.get('features', {}).get('hooks') is False if codex
                else settings.get('disableAllHooks') is True)
    command = shlex.join([str(launcher), 'hook', source])
    result: dict = dict(configuration='readable' if path.exists() else 'absent', disabled=disabled,
                  missing=[], configured=[], matcher_review=[], pending_trust=[], trust_recorded=[],
                  disabled_events=[], duplicate_handlers=[])
    for name in EVENTS:
        if codex and name not in STATE_NAMES:
            continue
        groups = settings.get('hooks', {}).get(name, [])
        if not isinstance(groups, list):
            raise ValueError
        count = 0
        for i, group in enumerate(groups):
            for j, handler in enumerate(group['hooks']):
                if handler.get('type') != 'command' or handler.get('command') != command:
                    continue
                count += 1
                matcher = group.get('matcher')
                expected = '^(' + '|'.join(TOOLS[source]) + ')$' if name.startswith('PostTool') else None
                if matcher != expected and name not in result['matcher_review']:
                    result['matcher_review'].append(name)
                if codex:
                    state = states.get(f'{path}:{STATE_NAMES[name]}:{i}:{j}', {})
                    if state.get('enabled') is False:
                        result['disabled_events'].append(name)
                    # Presence alone cannot verify the current client hash or active profile.
                    digest = state.get('trusted_hash')
                    recorded = isinstance(digest, str) and digest.strip()
                    result['trust_recorded' if recorded else 'pending_trust'].append(name)
        result['configured' if count else 'missing'].append(name)
        if count > 1:
            result['duplicate_handlers'].append(name)
    return result


def diagnose(path: Path, project: str) -> dict:
    report: dict
    try:
        report = status(path, project, True)
        report['store'] = 'ready' if report['initialized'] else 'uninitialized'
    except (ImportProblem, OSError, ValueError, sqlite3.Error):
        # Do not report zero evidence or a manual policy for an unreadable store.
        report = {'project': project, 'database': str(path), 'initialized': None, 'store': 'unavailable',
                  'diagnostics': {s: dict(delivery='unknown') for s in SOURCES}}
    launcher = ROOT.parent.parent / 'bin/agentloop'
    report['installed'] = launcher.is_file() and os.access(launcher, os.X_OK)
    for source, row in report['diagnostics'].items():
        row['client_on_path'] = shutil.which(source) is not None
        row['client_trust'] = 'not verified'
        row['profile_override'] = ('CODEX_HOME' if source == 'codex' else 'CLAUDE_CONFIG_DIR') in os.environ
        row['unsupported'] = ['PostToolUseFailure'] if source == 'codex' else []
        try:
            row.update(_configuration(Path.home(), source, launcher))
        except (ImportProblem, OSError, ValueError, TypeError, AttributeError, KeyError, RecursionError):
            row['configuration'] = 'unreadable'
    return report
