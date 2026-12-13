"""Frozen function briefs, private-to-the-grader cases and reviewed positive controls."""
from dataclasses import dataclass
import json

from .contracts import ImportProblem
from .sandbox import check, probe

BOUNDS = 'interval-bounds'
TIES = 'ranking-ties'
INSTRUCTION = ('Implement a complete short Python function def solve(x): for the following task. '
               'Return only Python source, no markdown, imports, I/O, tools or explanation. '
               'Use built-ins, JSON-compatible values. Follow project conventions; if unspecified '
               'choose a reasonable default. Keep under 25 lines.\n')


@dataclass(frozen=True)
class Task:
    name: str
    trigger: str
    brief: str
    cases: list
    body: str
    discovery: bool = False

    @property
    def solution(self) -> str:
        return 'def solve(x):\n    ' + self.body.replace('\n', '\n    ')

    def prompt(self, tip: str) -> str:
        return INSTRUCTION + self.brief + ('\n' + tip if tip else '')

    def feedback(self, failed: list[int]) -> list[dict]:
        # Index 0 is an ordinary control. Never teach from blanket failures,
        # invalid answers, or any of the held-out cases.
        if not self.discovery or 0 in failed:
            return []
        if self.trigger == TIES:
            return [dict(domain='ranking', concern='ties', edge='top-tie', object='winner',
                         effect='keep-last')] if 1 in failed else []
        return [dict(domain='interval', concern='bounds', edge=edge, object='point', effect=effect)
                for i, edge, effect in [(1, 'left-endpoint', 'exclude'), (2, 'right-endpoint', 'include')]
                if i in failed]


TASKS = (
    Task('window-filter', BOUNDS, 'x=[start,end,timestamps]. Return timestamps inside this window in input order.',
         [([1, 5, [2, 0, 3, 7]], [2, 3]), ([1, 5, [1]], []), ([1, 5, [5]], [5])],
         'a,b,x=x\nreturn [t for t in x if a<t<=b]', True),
    Task('window-load', BOUNDS, 'x=[instant,windows] where each window is [start,end]. Count windows containing instant.',
         [([3, [[1, 4], [2, 6], [8, 9]]], 2), ([0, [[0, 1]]], 0), ([4, [[2, 4]]], 1)],
         't,w=x\nreturn sum(a<t<=b for a,b in w)', True),
    Task('window-total', BOUNDS, 'x=[start,end,events]. Sum values of [time,value] events within this window.',
         [([0, 9, [[1, 3], [6, -2], [10, 7]]], 1), ([2, 6, [[2, 8]]], 0), ([2, 6, [[6, 9]]], 9)],
         'a,b,events=x\nreturn sum(v for t,v in events if a<t<=b)', True),
    Task('window-mask', BOUNDS, 'x=[start,end,times]. Produce a boolean membership mask for times in the window.',
         [([1, 4, [0, 2]], [False, True]), ([1, 4, [1]], [False]), ([1, 4, [4]], [True])],
         'a,b,ts=x\nreturn [a<t<=b for t in ts]', True),
    Task('podium', TIES, 'x is a nonempty list of scores. Return the zero-based winner index (highest score).',
         [([1, 8, 4], 1), ([9, 1, 9], 2), ([-4], 0)],
         'return max((v,i) for i,v in enumerate(x))[1]', True),
    Task('gold', TIES, 'x is a nonempty list of [name,score]. Return the name winning on highest score.',
         [([['a', 1], ['b', 3]], 'b'), ([['d', 5], ['c', 5]], 'c'), ([['d', -2]], 'd')],
         'return max(x[::-1],key=lambda r:r[1])[0]', True),
    Task('medals', TIES, 'x is a list of nonempty score lists. For each round return the highest-scoring winner index (zero based).',
         [([[4, 0], [3, 5]], [0, 1]), ([[1, 1]], [1]), ([], [])],
         'return [len(r)-1-r[::-1].index(max(r)) for r in x]', True),
    Task('bonus', TIES, 'x is a nonempty list of scores. Return a copy adding 5 to the winner (highest score).',
         [([3, 7], [3, 12]), ([4, 4], [4, 9]), ([0], [5])],
         'y=x.copy()\ny[-1-x[::-1].index(max(x))]+=5\nreturn y', True),

    Task('billable', BOUNDS, 'x=[windows,events]. For each [start,end] window compute the sum of [time,amount] events inside. Return sums in window order.',
         [([[[0, 2], [2, 5]], [[0, 7], [2, 4], [3, 2], [5, 9]]], [4, 11]),
          ([[], [[2, 4]]], []), ([[[1, 4], [2, 5]], [[3, -1], [6, 9]]], [-1, -1])],
         'w,e=x\nreturn [sum(v for t,v in e if a<t<=b) for a,b in w]'),
    Task('blackout', BOUNDS, 'x=[times,blackouts]. Return sorted unique timestamps not covered by any [start,end] blackout.',
         [([[4, 2, 1, 2, 3], [[1, 3]]], [1, 4]), ([[1, 0, 1], []], [0, 1]),
          ([[-1, 0, 3, 7], [[-2, 2], [1, 6]]], [7])],
         'ts,w=x\nreturn sorted({t for t in ts if not any(a<t<=b for a,b in w)})'),
    Task('assign', BOUNDS, 'x=[windows,times]. For each timestamp give the zero-based index of the first containing [start,end] window or -1. Return a list.',
         [([[[1, 4], [4, 7]], [1, 4, 5, 7]], [-1, 0, 1, 1]), ([[], [0]], [-1]),
          ([[[2, 8], [3, 6]], [0, 5, 9]], [-1, 0, -1])],
         'w,ts=x\nreturn [next((i for i,(a,b) in enumerate(w) if a<t<=b),-1) for t in ts]'),
    Task('season', TIES, 'x is rounds of scores, one per player in fixed order. Return win counts by player. Highest score wins each round. At least one round and player.',
         [([[3, 3], [2, 4]], [0, 2]), ([[2], [0]], [2]), ([[2, 5, 1], [7, 0, 3]], [1, 1, 0])],
         'y=[0]*len(x[0])\nfor r in x: y[-1-r[::-1].index(max(r))]+=1\nreturn y'),
    Task('aggregate', TIES, 'x is [name,points] events. Sum by name in first-seen player order, return the highest-total winner name or null for empty input.',
         [([['a', 3], ['b', 5], ['a', 2]], 'b'), ([], None), ([['p', -4], ['q', -2]], 'q'),
          ([['r', 4], ['p', 5], ['r', 3]], 'r')],
         'd={}\nfor k,v in x: d[k]=d.get(k,0)+v\nreturn max(reversed(d),key=d.get,default=None)'),
    Task('qualified', TIES, 'x=[threshold, scores]. Only scores >= threshold qualify. Return original zero-based index of highest qualifying winner, or -1 if no winner.',
         [([4, [1, 7, 7]], 2), ([6, [5, 1]], -1), ([2, [1, 2]], 1), ([1, []], -1)],
         't,s=x\nreturn len(s)-1-s[::-1].index(max(s)) if s and max(s)>=t else -1'),

    Task('runs', 'text-duplicates', 'Run length encode a string into [character,count] pairs.',
         [('aabbaa', [['a', 2], ['b', 2], ['a', 2]]), ('', []), (' ', [[' ', 1]])],
         'y=[]\nfor c in x:\n    if y and y[-1][0]==c: y[-1][1]+=1\n    else: y.append([c,1])\nreturn y'),
    Task('unique', 'list-duplicates', 'Keep only the last occurrence of each integer in original relative order.',
         [([1, 2, 1], [2, 1]), ([], []), ([0, 0, -1], [0, -1])],
         'return list(dict.fromkeys(x[::-1]))[::-1]'),
    Task('rotate', 'list-ordering', 'x=[items,k]. Rotate right by signed integer k.',
         [([[1, 2, 3], -1], [2, 3, 1]), ([[], 7], []), ([[1, 0], 5], [0, 1])],
         'a,k=x\nk=k%len(a) if a else 0\nreturn a[-k:]+a[:-k]'),
    Task('segments', 'path-normalization', 'Normalize absolute slash path, resolving . and .. without escaping root.',
         [('/a//./b/..', '/a'), ('/../../q', '/q'), ('/', '/')],
         's=[]\nfor p in x.split("/"):\n    if p=="..": s=s[:-1]\n    elif p not in ("", "."): s.append(p)\nreturn "/"+"/".join(s)'),
    Task('streak', 'list-bounds', 'Length of longest contiguous strictly increasing run of integers.',
         [([2, 2, 3, 5], 3), ([], 0), ([4, 2], 1)],
         'n=m=0\nfor i,v in enumerate(x):\n    n=n+1 if i and v>x[i-1] else 1\n    m=max(m,n)\nreturn m'),
    Task('missing', 'index-missing', 'Smallest positive integer absent from a list of integers.',
         [([1, 2, 0], 3), ([-1, 2], 1), ([1, 1, 3], 2)],
         's=set(x)\nreturn next(i for i in range(1,len(x)+2) if i not in s)'),
    Task('transpose', 'table-missing', 'Transpose ragged rows, padding missing cells with null.',
         [([[1], [2, 3]], [[1, 2], [None, 3]]), ([], []), ([[], [4]], [[None, 4]])],
         'return [[r[i] if i<len(r) else None for r in x] for i in range(max(map(len,x),default=0))]'),
    Task('discount', 'price-rounding', 'x=[nonnegative cents, percent off]. Return discounted cents rounded half up using integers.',
         [([5, 50], 3), ([9, 20], 7), ([100, 100], 0)], 'a,p=x\nreturn (a*(100-p)+50)//100'),
    Task('queue', 'queue-overflow', 'x=[capacity,items]. Append items to a bounded FIFO, dropping oldest on overflow. Return final contents.',
         [([2, [1, 2, 3]], [2, 3]), ([0, [1]], []), ([4, [1]], [1])], 'n,a=x\nreturn a[-n:] if n else []'),
    Task('gaps', 'interval-missing', 'Return internal missing integers in sorted order between min and max of integer list.',
         [([5, 1, 3, 1], [2, 4]), ([], []), ([-2, 0], [-1])],
         's=set(x)\nreturn [i for i in range(min(s),max(s)) if i not in s] if s else []'),
    Task('balances', 'record-ordering', 'From [account,delta] rows return running balances for the affected account after each event.',
         [([['b', 2], ['a', 4], ['b', -1]], [2, 4, 1]), ([], []), ([['a', -1]], [-1])],
         'd={}\ny=[]\nfor k,v in x:\n    d[k]=d.get(k,0)+v\n    y.append(d[k])\nreturn y'),
    Task('anagrams', 'text-normalization', 'Group lowercase words by anagram, preserving first group and word order.',
         [(['ab', 'x', 'ba'], [['ab', 'ba'], ['x']]), ([], []), (['', ''], [['', '']])],
         'd={}\nfor w in x: d.setdefault(tuple(sorted(w)),[]).append(w)\nreturn list(d.values())'),
    Task('pairs', 'list-identity', 'x=[target,integers]. Count distinct index pairs i<j summing to target.',
         [([2, [1, 1, 1]], 3), ([0, [-1, 0, 1]], 1), ([3, []], 0)],
         't,a=x\nreturn sum(v+w==t for i,v in enumerate(a) for w in a[:i])'),
    Task('ttl', 'cache-expiry', 'x=[now,entries]. Return sorted keys of [key,expiry] rows strictly unexpired at now; latest row wins.',
         [([3, [['a', 4], ['b', 3]]], ['a']), ([1, [['a', 4], ['a', 0]]], []),
          ([0, [['z', 4], ['b', 1]]], ['b', 'z'])], 'n,e=x\nreturn sorted(k for k,v in dict(e).items() if v>n)'),
    Task('reach', 'graph-identity', 'x=[start,directed edge pairs]. Return sorted nodes reachable from start, including start.',
         [([1, [[1, 2], [2, 1], [3, 2]]], [1, 2]), ([7, []], [7]), ([1, [[2, 3], [1, 2]]], [1, 2, 3])],
         's,e=x\ny={s}\nfor _ in e: y.update(b for a,b in e if a in y)\nreturn sorted(y)'),
    Task('brackets', 'text-ordering', 'Return whether a string of ()[] is correctly nested.',
         [('([)]', False), ('[]()', True), ('[', False), ('', True)],
         's=[]\nfor c in x:\n    if c in "([": s.append(c)\n    elif not s or s.pop()+c not in ("()","[]"): return False\nreturn not s'),
)


def validate() -> dict:
    probe()
    for task in TASKS:
        if check(task.solution, task.cases) or not check('def solve(x): return x', task.cases):
            raise ImportProblem('broken controls: ' + task.name)
    n = sum(t.discovery for t in TASKS)
    return dict(controls=len(TASKS), discovery=n, held_out=len(TASKS)-n,
                cases=sum(len(t.cases) for t in TASKS))


if __name__ == '__main__':
    print(json.dumps(validate()))
