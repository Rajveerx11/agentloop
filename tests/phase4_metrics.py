"""Reproducible offline measurements. No DB, files, models or real user text."""
import json
from time import perf_counter

from loop.feedback import classify
from loop.holdouts import SUITES, score
from tests.test_feedback import EXAMPLES, NEGATIVES

# Additional challenge set written after the grammar, not used by the runner.
# These are authored examples, not a blind field estimate. Count misses too.
CHALLENGE = {
    ('input-empty', 'empty', 'case', 'include'): (
        'You overlooked empty inputs.', 'The parser crashes with blank input.',
        'The function falls over when the input is empty.', 'You still failed to cover the empty input case.'),
    ('queue-overflow', 'overflow', 'item', 'reject'): (
        'We have to refuse new items when the queue overflows.',
        'Wrong, reject incoming items on queue overflow.',
        'A full queue should reject incoming items.'),
    ('record-duplicates', 'duplicate', 'row', 'keep-last'): (
        'For duplicate records, you must retain the last row.', 'Actually, keep the last row for duplicate records.'),
    ('prd-acceptance', 'missing', 'criteria', 'include'): (
        'Each PRD requires acceptance criteria.', 'Your PRD still lacks acceptance criteria.',
        'The acceptance criteria section is absent from this PRD.'),
    ('prd-success', 'missing', 'metrics', 'include'): (
        'The PRD does not list success metrics.', 'You still left success metrics out of our PRD.'),
    ('report-sources', 'missing', 'citations', 'include'): (
        'References are absent from this report.', 'You have not included sources in our report.',
        'No citations anywhere in this report.'),
    ('outreach-email', 'missing', 'opt-out-link', 'include'): (
        'Each outreach email must contain an unsubscribe link.', 'An opt-out link is required for cold emails.'),
    ('outreach-cta', 'missing', 'cta', 'include'): ('The outreach message has no call to action.',),
}
CONTROLS = (
    'You never missed empty input.', 'What did you mean by "you skipped empty input"?',
    'Did the function crash on empty input?', 'You should not have to check empty input.',
    'This no longer breaks with blank input.', 'You missed empty input, or maybe not.',
    'In the example the PRD still lacks acceptance criteria.', 'Pretend the report lacks citations.',
    'The PRD is missing something.', 'The PRD needs neither acceptance criteria nor metrics.',
    'I disagree that our PRD needs success metrics.', 'I was wrong, the report already has sources.',
    'No changes needed to the report sources.', 'Check if the report lacks references.',
    'You did not fail to include references in this report.', 'Remove the word “CTA” from the glossary.',
    'The outreach draft lacks nothing.', 'Thanks for adding an unsubscribe link to our outreach email.',
    'We must not refuse the item on queue overflow.', 'We must choose the first or last duplicate row.',
)


def measure(groups, negatives):
    outcomes = [(classify(p).values, expected) for expected, prompts in groups.items() for p in prompts]
    return dict(positives=len(outcomes), exact=sum(a == b for a, b in outcomes),
                wrong=sum(a is not None and a != b for a, b in outcomes),
                abstentions=sum(a is None for a, _ in outcomes), negatives=len(negatives),
                false_positives=sum(classify(p).values is not None for p in negatives))


def main():
    regression = measure(EXAMPLES, NEGATIVES)
    challenge = measure(CHALLENGE, CONTROLS)
    results = []
    for trigger, edge, obj in SUITES:
        effect = {'overflow': 'reject', 'duplicate': 'keep-first'}.get(edge, 'include')
        result = score((trigger, edge, obj, effect))
        assert result is not None
        results.append(result)
    prompts = [p for group in CHALLENGE.values() for p in group] + list(CONTROLS)
    start = perf_counter()
    rounds = 100
    for _ in range(rounds):
        for prompt in prompts:
            classify(prompt)
    elapsed = perf_counter() - start
    print(json.dumps(dict(regression=regression, challenge=challenge, suites=len(results),
                          fixture_totals=dict(zip(('positives', 'negatives', 'misses', 'false_positives'),
                                                  map(sum, zip(*results)))),
                          calls=len(prompts) * rounds, elapsed_ms=round(1000 * elapsed, 2)), sort_keys=True))


if __name__ == '__main__':
    main()
