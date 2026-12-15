"""Resolve one delivery at a time. No session-to-project cache, shell or file reads."""
from hashlib import sha256
import os
from pathlib import Path
import re
import shlex
from typing import NamedTuple

from .code_mode import Binding, binding, invocation, literal_call
from .signals import runner


class Target(NamedTuple):
    root: Path
    directory: Path
    basis: str
    command: str | None = None


def key(root: Path) -> str:
    return 'p-' + sha256(os.fsencode(root)).hexdigest()[:32]


def _path(value: str, base: Path, projects: Path) -> Path:
    if not isinstance(value, str) or not value.strip() or any(c in value for c in '\0\r\n'):
        raise ValueError
    if value.startswith('~/'):
        path = projects.parent / value[2:]
    else:
        path = base / value
    if '..' in path.parts or not path.is_absolute() or path.resolve() != path:
        raise ValueError
    return path


def _root(directory: Path, projects: Path) -> Path | None:
    if directory == projects or not directory.is_relative_to(projects):
        return None
    top = projects / directory.relative_to(projects).parts[0]
    if not top.is_dir():
        raise ValueError
    while directory != top:
        marker = directory / '.git'
        if marker.is_symlink():
            raise ValueError
        if marker.exists():
            break
        directory = directory.parent
    return directory


def scope(cwd: str, projects: Path) -> str | None:
    if not isinstance(cwd, str) or not os.path.isabs(cwd):
        return None
    directory = Path(cwd)
    if directory.resolve() != directory or not directory.is_dir():
        return None
    root = _root(directory, projects)
    return key(root) if root else None


SHELL = ('Bash', 'exec_command', 'shell_command', 'shell')
CLAUDE_FILES = ('Read', 'Write', 'Edit', 'MultiEdit', 'NotebookEdit', 'Glob', 'Grep', 'LS')
CODEX_FILES = ('Read', 'Write', 'Edit', 'MultiEdit', 'Glob', 'Grep', 'read_file', 'write_file', 'list_dir', 'grep_files')
TOOLS = {'claude': ('Bash', *CLAUDE_FILES), 'codex': (*SHELL, 'apply_patch', 'exec', *CODEX_FILES)}
FILES = CLAUDE_FILES + CODEX_FILES
PATHS = ('file_path', 'path', 'notebook_path', 'absolute_path', 'dir_path')
DIAGNOSTIC = re.compile(r'\bagentloop(?:\s|$)|(?:^|/)\.(?:claude|codex|agentloop)(?:/|$)', re.I)
WRAPPED = re.compile(r'''(?:(?:/usr)?/bin/)?(?:bash|sh|zsh) -l?c (?:'([^']+)'|"([^"$`\\]+)")''')


def _argv(words: list) -> str:
    if not words or not all(isinstance(w, str) for w in words):
        raise ValueError
    if re.fullmatch(r'(?:(?:/usr)?/bin/)?(?:bash|sh|zsh)', words[0]):
        if len(words) != 3 or words[1] not in ('-c', '-lc'):
            raise ValueError
        return words[2]
    if not all(re.fullmatch(r'[a-zA-Z0-9_./:=@+-]+', w) for w in words):
        raise ValueError
    return ' '.join(words)


def _shell(command: str) -> tuple[str | None, str, list[str]]:
    # A tiny literal grammar. shlex only splits quotes, never expands or executes.
    if not isinstance(command, str) or len(command) > 8192 or DIAGNOSTIC.search(command):
        raise ValueError
    wrapper = WRAPPED.fullmatch(command)
    if wrapper:
        command = wrapper[1] or wrapper[2]
    cd = None
    if command.strip().startswith('cd '):
        left, sep, command = command.strip().partition('&&')
        tokens = shlex.split(left)
        if (len(tokens) != 2 or tokens[1].startswith('-') or re.search(r'[;&|<>`$\\\n*?{}()]', left)
                or (sep and not command.strip())):
            raise ValueError
        cd = tokens[1]
    command = command.strip(' ')
    if re.search(r'[;&|<>`$\\\r\n*?{}()#\[\]]', command):
        raise ValueError
    words = shlex.split(command)
    if not words:
        if cd:
            return cd, '', []
        raise ValueError
    if len(words) > 128:
        raise ValueError
    verb, args = words[0], words[1:]
    if verb in ('cd', 'pushd', 'popd', 'ssh', 'eval', 'bash', 'sh', 'zsh', 'env', 'sudo'):
        raise ValueError
    paths = []
    # Only actual operands of file commands can establish scope from a path.
    if verb in ('cat', 'ls', 'stat', 'wc', 'head', 'tail', 'mkdir', 'touch', 'cp', 'mv', 'rm', 'du', 'file'):
        for arg in args:
            if arg.startswith('-') and '/' not in arg or arg.isdigit() and verb in ('head', 'tail'):
                continue
            paths.append(arg)
    elif verb in ('rg', 'grep', 'sed'):
        operands = [a for a in args if not a.startswith('-')]
        if not operands or '/' in operands[0] or any('/' in a and a.startswith('-') for a in args):
            raise ValueError
        paths = operands[1:]
    elif verb == 'git' and args[:1] == ['-C'] and len(args) >= 3:
        paths = [args[1]]
        if any('/' in arg or arg == '-C' for arg in args[2:]):
            raise ValueError
    elif parsed := runner(command):
        operands = parsed[1]
        # Option values can be patterns or change the effective workdir. Never
        # promote them to file operands, even when they contain an absolute path.
        if any(a.partition('=')[0] in ('--rootdir', '--prefix', '--cwd', '-C', '--directory') for a in operands):
            raise ValueError
        paths = [a for a in operands if '/' in a or a == '..']
        if paths and (any('=' in a or a.startswith('-') for a in paths)
                      or any(a in ('-k', '-m', '--grep', '--match', '--filter') for a in operands)):
            raise ValueError
    elif any('/' in a or a == '..' for a in words):
        raise ValueError
    return cd, command, paths


def _patch(text: str) -> list[str]:
    lines = text.strip().splitlines()
    if not lines or lines[0] != '*** Begin Patch' or lines[-1] != '*** End Patch':
        raise ValueError
    targets = []
    for line in lines[1:-1]:
        if line.startswith('*** ') and line != '*** End of File':
            match = re.fullmatch(r'\*\*\* (?:(?:Add|Update|Delete) File|Move to): (.+)', line)
            if not match:
                raise ValueError
            targets.append(match[1])
    if not targets:
        raise ValueError
    return targets


def _resolve(event: dict, projects: Path, bound: Binding | None) -> Target | None:
    if event.get('tool_target_is_remote') is not None and event['tool_target_is_remote'] is not False:
        return None
    cwd = event.get('cwd')
    if not isinstance(cwd, str) or not os.path.isabs(cwd):
        return None
    base = _path(cwd, projects.parent, projects)
    if not base.is_dir():
        return None
    root = _root(base, projects)
    roots = {root} if root else set()
    workspace = event.get('workspace_cwd')
    other = None
    if workspace is not None:
        if not isinstance(workspace, str) or not os.path.isabs(workspace):
            return None
        owner = _path(workspace, projects.parent, projects)
        other = _root(owner, projects)
        if not owner.is_dir() or (other and other != root):
            return None
    if event['hook_event_name'] in ('UserPromptSubmit', 'Stop'):
        prompt = event.get('prompt')
        # Text never selects a project. Explicit path references veto advice.
        if not root or workspace and not other:
            return None
        if isinstance(prompt, str) and (DIAGNOSTIC.search(prompt) or re.search(r'(?:^|[\s"\'(])(?:/|~/|\.\./)|Projects/', prompt)):
            return None
        return Target(root, base, 'cwd')

    tool, args = event.get('tool_name'), event.get('tool_input')
    outer = tool == 'exec'
    named = False
    if tool == 'exec':
        if isinstance(args, dict) and set(args) not in ({'input'}, {'code'}):
            return None
        text = args.get('input', args.get('code')) if isinstance(args, dict) else args
        if not isinstance(text, str) or len(text) > 65536 or DIAGNOSTIC.search(text):
            return None
        defined, tail = binding(text.strip())
        helper = defined or bound
        cmd = invocation(tail, helper)
        if helper and cmd:
            named = True
            tool, args = 'exec_command', {'cmd': cmd, 'workdir': helper.directory}
        else:
            call = literal_call(text.strip())
            if not call:
                return None
            tool, args = call
    if tool == 'apply_patch' and isinstance(args, str):
        args = {'input': args}
    if not isinstance(args, dict):
        return None
    if tool not in FILES and any(k in args for k in PATHS):
        return None
    if tool not in SHELL and ('cmd' in args or 'command' in args):
        return None
    basis = 'cwd'
    for field in ('workdir', 'cwd'):
        if args.get(field) is not None:
            directory = _path(args[field], Path(cwd), projects)
            work = _root(directory, projects)
            if not directory.is_dir() or (basis == 'workdir' and directory != base):
                return None
            if work:
                roots.add(work)
            elif directory != base:
                return None
            base, basis = directory, 'workdir'
    command = None
    if tool in SHELL:
        if 'command' in args and 'cmd' in args:
            return None
        raw = args.get('command', args.get('cmd'))
        cd, command, paths = _shell(_argv(raw) if isinstance(raw, list) else raw)
        if cd:
            base = _path(cd, base, projects)
            work = _root(base, projects)
            if not work or not base.is_dir():
                return None
            roots.add(work)
            basis = 'cd'
        # Bare relative check operands can name a nested checkout or a link.
        if parsed := runner(command):
            for word in parsed[1]:
                if '/' not in word and not word.startswith('-') and ((base / word).is_symlink() or (base / word).is_dir()):
                    paths.append(word)
    elif tool in FILES:
        paths = [args[k] for k in PATHS if args.get(k) is not None]
        if not paths and tool not in ('Grep', 'Glob', 'LS'):
            return None
    elif tool == 'apply_patch':
        if 'input' in args and 'patch' in args:
            return None
        paths = _patch(args.get('input', args.get('patch', '')))
    else:
        return None
    if len(paths) > 128:
        return None
    for value in paths:
        path = _path(value, base, projects)
        target = _root(path if path.is_dir() else path.parent, projects)
        if not target or {'.codex', '.claude', '.agentloop'}.intersection(path.parts):
            return None
        roots.add(target)
        if not command or basis == 'cwd':
            basis = 'path'
        if tool in FILES and len(paths) == 1:
            base = path if path.is_dir() else path.parent
    if len(roots) != 1:
        return None
    if outer:
        # The outer result is not an exit status for the inner command.
        return Target(roots.pop(), base, 'named-workdir' if named else 'literal-exec')
    return Target(roots.pop(), base, basis, command)


def resolve(event: dict, projects: Path, bound: Binding | None = None) -> Target | None:
    try:
        return _resolve(event, projects, bound)
    except (OSError, ValueError, RuntimeError, TypeError, AttributeError, KeyError):
        return None


def normalized(event: dict, target: Target) -> dict:
    if not target.command:
        return event
    args = dict(event['tool_input'], command=target.command, workdir=str(target.directory))
    return dict(event, cwd=str(target.directory), tool_input=args)
