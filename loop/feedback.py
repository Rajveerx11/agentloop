"""Bounded English feedback grammar. Only enum operands leave this module."""
import re
from typing import NamedTuple

from .learning import FIELDS, fact

Fact = tuple[str, str, str, str]


class Decision(NamedTuple):
    category: str
    values: Fact | None


# Reduce document and item phrases to roles before interpreting polarity.
# Only one compatible pair may consume the entire statement.
DOCUMENTS = (
    (r'prd|product requirements document', 'prd', (
        (r'acceptance criteria', 'acceptance', 'criteria'),
        (r'success metrics', 'success', 'metrics'))),
    (r'(?:outreach|cold) (?:email|message|draft)', 'outreach', (
        (r'(?:opt[- ]out|unsubscribe) link', 'email', 'opt-out-link'),
        (r'call[- ]to[- ]action|cta', 'cta', 'cta'))),
    (r'report', 'report', ((r'sources|references|citations', 'sources', 'citations'),)),
)
OMISSION = r"you (?:still )?(?:missed|skipped|overlooked|omitted|left out|forgot(?: to VERB)?|(?:failed to|did not|didn't) VERB)"
REQUIRED = r"(?:always|(?:we|you) (?:must|need to|have to)|(?:don't|do not) forget to)"
ADD = r'(?:include|add|put|specify|provide|contain|list|have)'
INCLUDE = (
    OMISSION.replace('VERB', ADD) + r' ITEM (?:in|from|to|of) DOC',
    r"you (?:still )?(?:haven't|have not) (?:included|added|provided) ITEM (?:in|to) DOC",
    r'you (?:still )?left ITEM out of DOC',
    r"DOC (?:is (?:still )?missing|(?:still )?(?:lacks|needs|requires|has no|does not ADD|doesn't ADD|must ADD)) ITEM".replace('ADD', ADD),
    r'ITEM (?:is|are|was|were) (?:still )?(?:absent|missing|omitted|left out|required|mandatory) (?:in|from|for) DOC',
    REQUIRED + ' ' + ADD + r' ITEM (?:in|to|for) DOC',
    r"(?:never|don't|do not) (?:omit|remove|leave out) ITEM (?:in|from|of) DOC",
    r'(?:in|for) DOC,? ' + REQUIRED + ' ' + ADD + r' ITEM',
)
EXCLUDE = (r"(?:never|don't|do not) (?:include|add|list) ITEM (?:in|to) DOC",
           r'DOC must not (?:include|contain|list) ITEM')


def _document(text: str) -> Fact | None:
    # Internal role markers are uppercase; input has already been lowercased.
    for document, domain, items in DOCUMENTS:
        reduced, n = re.subn(rf'\b(?:(?:the|this|your|our|every|each) )?(?:{document})s?\b', 'DOC', text)
        if n != 1:
            continue
        for item, concern, obj in items:
            roles, n = re.subn(rf'\b(?:(?:the|an|a) )?(?:{item})\b', 'ITEM', reduced)
            if n != 1:
                continue
            if obj == 'citations':
                roles = roles.replace('cite ITEM', 'include ITEM')
            for effect, patterns in (('include', INCLUDE), ('exclude', EXCLUDE)):
                if any(re.fullmatch(pattern, roles) for pattern in patterns):
                    return fact(dict(domain=domain, concern=concern, edge='missing', object=obj, effect=effect))
    return None


HANDLE = r'(?:handle|cover|check|account for|test|support)'
EMPTY = r'(?:the )?(?:empty|blank) inputs?(?: case)?'
EMPTY_CASES = (
    (OMISSION.replace('VERB', HANDLE) + ' ' + EMPTY), REQUIRED + ' ' + HANDLE + ' ' + EMPTY,
    r"you (?:still )?(?:haven't|have not) (?:handled|covered|accounted for|tested) " + EMPTY,
    EMPTY + r" (?:is|are) (?:still )?(?:unhandled|not (?:handled|covered|supported))",
    EMPTY + r' must be (?:handled|covered|supported|tested)',
    r'(?:it|this|the (?:parser|function|code)) (?:still )?(?:breaks|fails|crashes) (?:on|with|for) ' + EMPTY,
)
FULL = r'(?:(?:on|in case of) queue overflow|(?:when|if) (?:the )?queue (?:is full|overflows|reaches capacity))'
REJECT = r'(?:reject|refuse) (?:the |an )?(?:(?:incoming|new) )?items?'


def _code(text: str, corrective: bool) -> Fact | None:
    if any(re.fullmatch(pattern, text) for pattern in EMPTY_CASES):
        return ('input-empty', 'empty', 'case', 'include')
    modal = rf'(?:{REQUIRED} )?' if corrective else REQUIRED + ' '
    if (re.fullmatch(FULL + r',? ' + modal + REJECT, text)
            or re.fullmatch(modal + REJECT + ' ' + FULL, text)
            or re.fullmatch(r'the queue must ' + REJECT + r' (?:at capacity|when full|on overflow)', text)):
        return ('queue-overflow', 'overflow', 'item', 'reject')
    action = modal + r'(?:keep|retain) the (first|last) row'
    match = (re.fullmatch(r'for duplicate records,? ' + action, text)
             or re.fullmatch(action + ' for duplicate records', text))
    if match:
        return ('record-duplicates', 'duplicate', 'row', 'keep-' + match[1])
    return None


def correction(prompt: str) -> Fact | None:
    if len(prompt) > 240 or len(prompt.splitlines()) != 1:
        return None
    text = ' '.join(prompt.lower().replace('’', "'").split()).rstrip('.!')
    if text.startswith('correction:'):
        words = [w for w in text[11:].split() if w not in ('on', 'the', 'a')]
        if len(words) == 4 and words[1] in FIELDS['edge'].split():
            words.insert(2, words[1])
        if len(words) == 5:
            domain, concern, edge, effect, obj = words
            fields = dict(domain=domain, concern=concern, edge=edge, object=obj, effect=effect)
            if all(v in FIELDS[k].split() for k, v in fields.items()):
                return fact(fields)
        return None
    corrective = text.startswith(('no, ', 'wrong, ', 'actually, '))
    if corrective:
        text = text.partition(', ')[2].removeprefix('please ')
    text = text.removesuffix(' again')
    return _code(text, corrective) or _document(text)


def classify(prompt: str) -> Decision:
    values = correction(prompt)
    if values:
        return Decision('accepted', values)
    # A cue is diagnostic only. It never supplies a fact or proves a miss.
    cue = re.search(r"\b(?:correction|no|wrong|still|again|forgot|missed|missing|omitted|lacks|"
                    r"failed|must|always|never|needs?|should|didn't|don't|instead|breaks)\b", prompt, re.I)
    return Decision('abstained' if cue or len(prompt) > 240 else 'ordinary', None)
