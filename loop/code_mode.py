"""Static recognition of a narrow Codex code-mode envelope. Never evaluate it."""
import re
from typing import NamedTuple


class Binding(NamedTuple):
    name: str
    directory: str


# A literal helper definition with a single, unconditional workdir call.
# Don't search program strings, comments or output for snippets of evidence.
STORE = re.compile(
    r'''store\(\s*(["'])(\w+)\1\s*,\s*`\s*+\(?\s*async\s*\(cmd(?:\s*,\s*\w+(?:=\d+)?)*\)\s*=>\s*\{\s*'''
    r'''(?:const|let|var)\s+(\w+)\s*=\s*await tools\.exec_command\(\s*\{\s*cmd\s*,\s*'''
    r'''workdir\s*:\s*(["'])(/[^"'`$\\\n]+)\4(?:\s*,\s*(?:yield_time_ms|max_output_tokens)\s*:\s*\w+)*\s*\}\s*\)'''
    r'''\s*+;?(?:\s*(?:return\s+\3|text\(\3(?:\.output)?\))\s*+;?)?\s*\}\s*\)?`\s*\)\s*+;?\s*''')
USE = re.compile(r'''await\s+eval\(load\(\s*(["'])(\w+)\1\s*\)\)\(\s*'''
                 r'''(?:"([^"\\]*)"|'([^'\\]*)'|`([^`\\]*)`)\s*(?:,\s*\d+\s*)*\)\s*;?''')


def binding(text: str) -> tuple[Binding | None, str]:
    match = STORE.match(text)
    if match:
        return Binding(match[2], match[5]), text[match.end():]
    return None, text


def invocation(text: str, bound: Binding | None) -> str | None:
    call = USE.fullmatch(text)
    if not call or not bound or call[2] != bound.name:
        return None
    command = call[3] or call[4] or call[5]
    if not command or re.search(r'\$\{|(?:^|[\s;|&])(?:cd|pushd|ssh)\s|/home/|/tmp/|~/|\.\./|/Projects/', command):
        return None
    return command


# Recognize a single direct call, not JavaScript in general. No escapes,
# templates, spreads, comments, computed values or trailing statements.
CALL = re.compile(r'await\s+tools\.(\w+)\(\s*\{([^{}]*)\}\s*\)', re.ASCII)
FIELD = re.compile(r'''\s*(?:([a-z_]+)|"([a-z_]+)"|'([a-z_]+)')\s*:\s*'''
                   r'''(?:"([^"\\\r\n]*)"|'([^'\\\r\n]*)'|([0-9]+))\s*(?:,|$)''')


def literal_call(text: str) -> tuple[str, dict] | None:
    text = text.removesuffix(';').strip()
    if text.startswith('text(') and text.endswith(')'):
        text = text[5:-1].strip()
    call = CALL.fullmatch(text)
    if not call or call[1] not in ('exec_command', 'shell_command', 'read_file', 'list_dir', 'grep_files'):
        return None
    args: dict = {}
    fields = call[2].strip()
    pos = 0
    while pos < len(fields):
        pair = FIELD.match(fields, pos)
        if not pair:
            return None
        name = pair[1] or pair[2] or pair[3]
        if name in args:
            return None
        if pair[6] is not None:
            if name not in ('yield_time_ms', 'max_output_tokens', 'offset', 'limit'):
                return None
            args[name] = int(pair[6])
        elif name in ('cmd', 'command', 'workdir', 'path', 'absolute_path', 'dir_path', 'pattern'):
            args[name] = pair[4] if pair[4] is not None else pair[5]
        else:
            return None
        pos = pair.end()
    return call[1], args
