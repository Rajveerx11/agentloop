"""Static recognition of a narrow Codex code-mode envelope. Never evaluate it."""
import re
from typing import NamedTuple


class Binding(NamedTuple):
    name: str
    directory: str


# A literal helper definition with a single, unconditional workdir call.
# Don't search program strings, comments or output for snippets of evidence.
STORE = re.compile(
    r'''store\(\s*(["'])(\w+)\1\s*,\s*`\s*\(?\s*async\s*\(cmd[\w,=\s]*\)\s*=>\s*\{\s*'''
    r'''(?:const|let|var)\s+\w+\s*=\s*await tools\.exec_command\(\s*\{\s*cmd\s*,\s*'''
    r'''workdir\s*:\s*(["'])(/[^"'`$\\\n]+)\3[\w\s,:.]*\}\s*\)'''
    r'''[^`]*\}\s*\)?`\s*\)\s*;?\s*''')
USE = re.compile(r'''await\s+eval\(load\(\s*(["'])(\w+)\1\s*\)\)\(\s*'''
                 r'''(?:"([^"\\]*)"|'([^'\\]*)'|`([^`\\]*)`)\s*(?:,\s*\d+\s*)*\)\s*;?''')


def binding(text: str) -> tuple[Binding | None, str]:
    match = STORE.match(text)
    if match and match[0].count('workdir') == match[0].count('tools.') == 1 and not re.search(
            r'\.\.\.|\$\{|\b(?:store|load|eval)\(', match[0][6:]):
        return Binding(match[2], match[4]), text[match.end():]
    return None, text


def invocation(text: str, bound: Binding | None) -> str | None:
    call = USE.fullmatch(text)
    if not call or not bound or call[2] != bound.name:
        return None
    command = call[3] or call[4] or call[5]
    if not command or re.search(r'\$\{|(?:^|[\s;|&])(?:cd|pushd|ssh)\s|/home/|/tmp/|~/|\.\./|/Projects/', command):
        return None
    return bound.directory
