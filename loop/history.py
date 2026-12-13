"""Offline session adapters. Yield only scoped, reduced evidence; never emit raw exceptions."""
from datetime import datetime, timezone
import json
from pathlib import Path
import re
from typing import NamedTuple

from .attribution import DIAGNOSTIC, key, normalized, resolve
from .code_mode import binding
from .contracts import ImportProblem, _unique_keys
from .receipts import _key
from .signals import check, correction


class Evidence(NamedTuple):
    project: str
    source: str
    event_id: str
    session_key: str
    at: str
    kind: str
    basis: str
    family: str | None
    outcome: str | None
    fact: str | None
    nested: bool


def utc(value: str) -> str:
    stamp = datetime.fromisoformat(value)
    if stamp.tzinfo is None:
        raise ValueError
    return stamp.astimezone(timezone.utc).isoformat(timespec='microseconds')


def _id(value) -> bool:
    return isinstance(value, str) and bool(value.strip()) and len(value) <= 256


def _lines(path: Path, cutoff: str, *, claude=False):
    if path.resolve() != path or not path.is_file() or path.stat().st_nlink != 1:
        return
    limit = 8 * 1024 * 1024
    with path.open('rb') as stream:
        while raw := stream.readline(limit + 1):
            if len(raw) > limit or not raw.endswith(b'\n'):
                break  # no carrying turn/call state across an unreadable gap
            try:
                row = json.loads(raw, object_pairs_hook=_unique_keys)
                if claude and isinstance(row, dict) and row.get('type') not in ('assistant', 'user'):
                    continue  # non-event Claude bookkeeping often lacks timestamps
                at = utc(row['timestamp'])
            except (ImportProblem, ValueError, OverflowError, TypeError, KeyError, RecursionError):
                break
            if at <= cutoff:
                yield at, row


def _prompt(cwd, text):
    if isinstance(text, str) and 0 < len(text) <= 16000 and not text.lstrip().startswith(('<', '# AGENTS', '/')):
        return dict(cwd=cwd, hook_event_name='UserPromptSubmit', prompt=text)
    return None


def _codex(path, cutoff, allowed):
    session = turn = cwd = bound = None
    pending = {}
    blocked = False
    for at, row in _lines(path, cutoff):
        p = row.get('payload')
        if not isinstance(p, dict):
            continue
        kind = p.get('type')
        if row['type'] == 'session_meta':
            if (session or not _id(p.get('id')) or not path.stem.endswith('-' + p['id'])
                    or p.get('source') not in ('cli', 'vscode') or p.get('forked_from_id')
                    or not allowed(p.get('cwd'))):
                return
            session, cwd = p['id'], p['cwd']
        elif not session:
            return
        elif row['type'] == 'turn_context':
            if turn != p.get('turn_id') or cwd != p.get('cwd'):
                bound = None
                blocked = False
            turn, cwd = p.get('turn_id'), p.get('cwd')
        elif row['type'] == 'event_msg' and kind in ('task_complete', 'turn_aborted', 'task_started'):
            bound = turn = None
            blocked = False
        elif row['type'] == 'response_item' and allowed(cwd):
            call = p.get('call_id')
            if kind == 'message' and p.get('role') == 'user' and _id(turn):
                parts = p.get('content')
                if not isinstance(parts, list) or len(parts) != 1 or parts[0].get('type') != 'input_text':
                    continue
                event = _prompt(cwd, parts[0].get('text'))
                if event:
                    blocked = bool(DIAGNOSTIC.search(event['prompt']))
                    if not blocked:
                        yield session, turn, at, event, None
            elif _id(call) and not blocked and kind in ('function_call', 'custom_tool_call'):
                if kind == 'function_call':
                    try:
                        args = json.loads(p['arguments'], object_pairs_hook=_unique_keys)
                    except (ImportProblem, ValueError, TypeError, KeyError, RecursionError):
                        continue
                else:
                    args = p.get('input')
                define = None
                if p.get('name') == 'exec' and isinstance(args, str) and re.search(r'\bstore\s*\(', args):
                    bound = None
                    if _id(turn) and len(args) <= 65536:
                        # A following unrelated invocation never becomes evidence.
                        # Inspect just the definition for an explicit later reference.
                        text = args.strip()
                        candidate, tail = binding(text)
                        if candidate and not DIAGNOSTIC.search(text.removesuffix(tail)) and not re.search(r'\bstore\s*\(', tail):
                            define = candidate
                event = dict(cwd=cwd, hook_event_name='PostToolUse', tool_name=p.get('name'),
                             tool_input=args, tool_target_is_remote=p.get('tool_target_is_remote'))
                pending[call] = (kind + '_output', at, event, bound, define, turn) if call not in pending else None
            elif _id(call) and kind in ('function_call_output', 'custom_tool_call_output'):
                pair = pending.pop(call, None)
                if not pair or pair[0] != kind or pair[1] > at or p.get('output') is None:
                    continue
                _, started, event, previous, define, owner = pair
                if define and turn == owner and isinstance(p['output'], list) and p['output']:
                    bound = define
                event['tool_response'] = p['output']
                yield session, call, started, event, previous


def _claude(path, cutoff, allowed):
    pending = {}
    blocked = False
    for at, row in _lines(path, cutoff, claude=True):
        session, cwd = row.get('sessionId'), row.get('cwd')
        if (row.get('isSidechain') or row.get('isMeta') or row.get('isCompactSummary') or row.get('isApiErrorMessage')
                or row.get('agentId') or session != path.stem or not allowed(cwd)):
            continue
        message = row.get('message')
        if not isinstance(message, dict) or message.get('role') != row.get('type'):
            continue
        content = message.get('content')
        if row['type'] == 'user' and isinstance(content, str):
            blocked = bool(DIAGNOSTIC.search(content))
            event = _prompt(cwd, content)
            if event and not blocked and _id(row.get('uuid')):
                yield session, row['uuid'], at, event, None
        elif not blocked and isinstance(content, list):
            for part in content:
                if not isinstance(part, dict):
                    continue
                if row['type'] == 'assistant' and part.get('type') == 'tool_use' and _id(part.get('id')):
                    call = part['id']
                    event = dict(cwd=cwd, tool_name=part.get('name'), tool_input=part.get('input'),
                                 hook_event_name='PostToolUse')
                    pending[call] = (at, event) if call not in pending else None
                if row['type'] == 'user' and part.get('type') == 'tool_result':
                    call = part.get('tool_use_id')
                    pair = pending.pop(call, None)
                    if not pair or pair[0] > at or pair[1]['cwd'] != cwd:
                        continue
                    started, event = pair
                    # Transcript is_error can include cancellation. Require actual status metadata.
                    result = row.get('toolUseResult')
                    if isinstance(result, dict) and not part.get('is_error') and 'exit_code' in result:
                        event['tool_response'] = result
                    yield session, call, started, event, None


def scan(home: Path, roots: list[Path], cutoff: str):
    def allowed(cwd):
        return isinstance(cwd, str) and (cwd == str(home) or any(
            cwd == str(r) or cwd.startswith(str(r) + '/') for r in roots))

    prefixes = [str(p).replace('/', '-') for p in roots]
    locations = [('claude', '.claude/projects', '*/????????-????-????-????-????????????.jsonl'),
                 ('codex', '.codex/sessions', '*/*/*/rollout-*.jsonl'),
                 ('codex', '.codex/archived_sessions', 'rollout-*.jsonl')]
    for source, folder, pattern in locations:
        directory = home / folder
        if directory.resolve() != directory:
            continue
        for path in sorted(directory.glob(pattern)):
            if source == 'claude' and path.parent.name != str(home).replace('/', '-') and not any(
                    path.parent.name == prefix or path.parent.name.startswith(prefix + '-') for prefix in prefixes):
                continue
            adapter = _claude if source == 'claude' else _codex
            try:
                for session, native, at, event, bound in adapter(path, cutoff, allowed):
                    target = resolve(event, home / 'Projects', bound)
                    if not target or target.root not in roots:
                        continue
                    project = key(target.root)
                    prompt = event.get('prompt')
                    fact = correction(prompt.strip().lower()) if prompt else None
                    result = check(normalized(event, target), source) if target.command else None
                    kind = 'prompts' if prompt else 'tools'
                    yield Evidence(project, source, _key(source, kind, native), _key(project, source, session),
                                   at, kind, target.basis, result.family if result else None,
                                   result.outcome if result else None, json.dumps(fact) if fact else None,
                                   target.directory.is_relative_to(target.root) and target.directory != target.root)
            except (OSError, KeyError, ValueError, TypeError, AttributeError, RecursionError, IndexError):
                continue  # unsupported/corrupt session; never log client data
