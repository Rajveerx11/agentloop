"""Reduce untrusted hook fields to closed facts, never instructions or output text."""
import re
from typing import NamedTuple

from .feedback import correction as correction


def matches(trigger: str, words: set[str]) -> bool:
    return set(trigger.split('-')).issubset(words)


def _valid(n: object) -> bool:
    return type(n) is int and 0 <= n < 2**63


def stop_tokens(event: dict, source: str) -> int | None:
    # No inference from transcript paths, assistant prose, or tool output. This
    # is a snapshot, not a delta: repeated/cumulative reports must not be summed.
    usage = event.get('usage')
    if not isinstance(usage, dict):
        return None
    if 'total_tokens' in usage:
        total = usage['total_tokens']
    else:
        keys = ['input_tokens', 'output_tokens']
        if source == 'claude':
            keys.extend(['cache_creation_input_tokens', 'cache_read_input_tokens'])
        if not all(_valid(usage.get(key)) for key in keys):
            return None
        total = sum(usage[key] for key in keys)
    return total if _valid(total) else None


class Check(NamedTuple):
    family: str
    command: str  # transient only, used for exact retry matching
    outcome: str


RUNNERS = {
    'test': r'(?:python(?:3(?:\.\d+)?)?(?: -[BIS]+)* -m (?:pytest|unittest)|pytest|(?:npm|pnpm|yarn|bun) (?:run )?test|go test|cargo test|make test|(?:npx )?(?:jest|vitest run))',
    'lint': r'(?:(?:npm|pnpm|yarn|bun) (?:run )?lint|ruff check|(?:npx )?eslint|make lint)',
    'typecheck': r'(?:(?:npm|pnpm|yarn|bun) (?:run )?typecheck|(?:npx )?tsc --noEmit|mypy|pyright)',
    'build': r'(?:(?:npm|pnpm|yarn|bun) (?:run )?build|make build|cargo build|go build)',
}


def runner(command: str) -> tuple[str, list[str]] | None:
    """Share one literal grammar between scope and check classification."""
    for family, prefix in RUNNERS.items():
        match = re.fullmatch(prefix + r'((?: +[a-zA-Z0-9_./:=@+-]+)*)', command)
        if match:
            return family, match[1].split()
    return None


# Only the client envelope, before the output boundary. Never search stdout for
# a status line, or treat the tool's output-length estimate as model usage.
CODEX_HEADER = re.compile(
    r'(?:Chunk ID: [0-9a-f]+\n)?Wall time: [0-9]+(?:\.[0-9]+)? seconds\n'
    r'Process exited with code (-?\d{1,3})\n(?:Original token count: [0-9]+\n)?Output:\n'
    r'|Exit code: (-?\d{1,3})\nWall time: [0-9]+(?:\.[0-9]+)? seconds\nOutput:\n')


def _outcome(event: dict, source: str) -> str:
    response = event.get('tool_response')
    failed = event['hook_event_name'] == 'PostToolUseFailure'
    if event.get('is_interrupt', False) is not False or event['tool_input'].get('run_in_background', False) is not False:
        return 'unknown'
    if failed and source == 'claude' and not isinstance(response, dict):
        return 'failed'  # tool failure, not necessarily a failing assertion
    if source == 'codex' and isinstance(response, str):
        header = CODEX_HEADER.match(response[:256])
        if header:
            code = int(header[1] or header[2])
            if -255 <= code <= 255:
                return 'passed' if code == 0 else 'failed'
    if not isinstance(response, dict):
        return 'unknown'
    outcomes = set()
    for meta in (response, response.get('metadata', {})):
        if (not isinstance(meta, dict) or meta.get('backgroundTaskId') or meta.get('session_id') is not None
                or any(meta.get(k, False) is not False for k in
                       ('interrupted', 'timed_out', 'timedOut', 'is_error', 'isError', 'cancelled'))):
            return 'unknown'
        for key in ('exit_code', 'exitCode'):
            if key in meta:
                code = meta[key]
                if type(code) is not int or not -255 <= code <= 255:
                    return 'unknown'
                outcomes.add(code == 0)
        if 'success' in meta:
            if type(meta['success']) is not bool:
                return 'unknown'
            outcomes.add(meta['success'])
    if outcomes:
        if len(outcomes) != 1 or (failed and True in outcomes):
            return 'unknown'
        return 'passed' if True in outcomes else 'failed'
    if failed and source == 'claude':
        return 'failed'
    # Claude separates successful foreground Bash results from PostToolUseFailure.
    # Codex PostToolUse alone does NOT imply success.
    if (source == 'claude' and response.get('interrupted') is False
            and all(isinstance(response.get(k), str) for k in ('stdout', 'stderr'))
            and not response.get('exitCodeInterpretation')):
        return 'passed'
    return 'unknown'


def check(event: dict, source: str) -> Check | None:
    tool = event.get('tool_name')
    allowed = ('Bash',) if source == 'claude' else ('Bash', 'exec_command', 'shell_command', 'shell')
    if tool not in allowed or event.get('tool_target_is_remote'):
        return None
    args = event.get('tool_input')
    if not isinstance(args, dict):
        raise ValueError('invalid tool input')
    if args.get('workdir') not in (None, '.', event['cwd']):
        return None
    command = args.get('command', args.get('cmd'))
    if not isinstance(command, str) or len(command) > 2048:
        return None
    command = command.strip(' ')
    if {'--help', '-h', '--version', '--collect-only', '--dry-run'}.intersection(command.split()):
        return None
    parsed = runner(command)
    if parsed:
        return Check(parsed[0], command, _outcome(event, source))
    return None
