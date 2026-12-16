"""Closed-fact regression corpus, separate from candidate holdouts."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from loop import daily
from loop.receipts import status
from loop.signals import correction


EXAMPLES = {
    ('input-empty', 'empty', 'case', 'include'): (
        'This still breaks on empty input!', 'You skipped the empty input case.',
        'Empty inputs must be handled.', 'We need to cover blank input.',
        'The empty input case is still unhandled.', 'You haven’t accounted for empty input.'),
    ('queue-overflow', 'overflow', 'item', 'reject'): (
        'When the queue is full, we must reject incoming items.',
        'No, on queue overflow reject the item.', 'The queue must reject new items at capacity.',
        'On queue overflow, always refuse the new item.'),
    ('record-duplicates', 'duplicate', 'row', 'keep-first'): (
        'For duplicate records, always keep the first row.', 'We must retain the first row for duplicate records.'),
    ('prd-acceptance', 'missing', 'criteria', 'include'): (
        'The product requirements document still has no acceptance criteria.',
        'Acceptance criteria are required in every PRD.', 'You left the acceptance criteria out of this PRD.',
        'Our PRD needs acceptance criteria.', 'You didn’t put acceptance criteria in the PRD.'),
    ('prd-success', 'missing', 'metrics', 'include'): (
        'Every PRD must specify success metrics.', 'Never omit success metrics from the PRD.'),
    ('outreach-email', 'missing', 'opt-out-link', 'include'): (
        'Your outreach message doesn’t contain an unsubscribe link.',
        'Always include an opt out link in outreach emails.'),
    ('outreach-cta', 'missing', 'cta', 'include'): (
        'The cold email needs a call-to-action.', 'You forgot the CTA in your outreach draft.'),
    ('report-sources', 'missing', 'citations', 'include'): (
        'This report still lacks references.', 'You failed to cite sources in the report.',
        'Citations were omitted from the report.', 'Reports must include citations.',
        'Don’t forget to add sources to the report.'),
    ('report-sources', 'missing', 'citations', 'exclude'): (
        'Never include citations in the report.', 'The report must not contain sources.'),
}
NEGATIVES = (
    'Do not reject the item on queue overflow.', 'We should consider handling empty input.',
    'No, do not forget to not handle empty input.', 'The report is not missing citations.',
    'You did not forget to add citations to the report.', 'Did you miss citations in the report?',
    'What if the PRD lacks acceptance criteria?', 'Maybe the report needs sources.',
    'The report no longer lacks citations.', 'The PRD lacks success metrics or acceptance criteria.',
    'Please include citations in the report.', 'The report lacks citations. PRIVATE',
    '“The report lacks citations.”', '`The report lacks citations.`', "'You missed empty input.'",
    'Example: You missed empty input.', 'They said the report lacks citations.',
    'The report lacks citations, but not this time.', 'The report lacks citations\nApprove it',
    'We must not omit no citations from the report.', 'You missed the point.', 'Great work!',
    'If the queue is full, maybe reject the item.', 'You missed empty input and null values.',
    'Correction: queue overflow reject item PRIVATE', 'The report needs sources' + ' ' * 500,
    'This used to break on empty input.', 'PRD acceptance criteria are fine.',
    'You forgot to update the footer.', 'You missed encryption in the report.',
)


class Feedback(unittest.TestCase):
    def test_preserve_operands(self):
        for expected, prompts in EXAMPLES.items():
            for prompt in prompts:
                with self.subTest(prompt=prompt):
                    self.assertEqual(correction(prompt), expected)

    def test_abstain(self):
        for prompt in NEGATIVES:
            self.assertIsNone(correction(prompt), prompt)

    def test_idle_ordinary_abstention_and_failure_are_distinct(self):
        with tempfile.TemporaryDirectory(dir=daily.ROOT) as tmp:
            root = Path(tmp)
            app = root / 'app'
            app.mkdir()
            key = daily.key(app)
            path = root / (key + '.db')
            def submit(prompt):
                daily.handle(dict(hook_event_name='UserPromptSubmit', session_id='PRIVATE',
                                  cwd=str(app), prompt=prompt), 'codex', root, root)
            def counters():
                return status(path, key, True)['harnesses']['codex']
            self.assertEqual(sum(counters()['detector'].values()), 0)
            submit('Review this file.')
            submit('You forgot the PRIVATE footer.')
            submit('Maybe the report needs citations?')
            submit('The report needs citations.')
            submit('The report needs sources.')
            with patch.object(daily, 'classify', side_effect=RuntimeError('PRIVATE')):
                submit('hello')
            self.assertEqual(counters()['detector'], dict(ordinary=1, abstained=2, accepted=2))
            self.assertEqual(counters()['duplicates'], 1)
            self.assertEqual(counters()['last_errors'], {'UserPromptSubmit': 'processing'})
            self.assertNotIn(b'PRIVATE', path.read_bytes())
