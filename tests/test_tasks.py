import unittest

from loop.tasks import TASKS, validate


class Tasks(unittest.TestCase):
    def test_distinct_hidden_tasks_and_executable_controls(self):
        self.assertGreaterEqual(len(TASKS), 30)
        for attr in ('name', 'brief', 'solution'):
            self.assertEqual(len({getattr(t, attr) for t in TASKS}), len(TASKS))
        self.assertEqual(sum(t.discovery for t in TASKS), 8)
        for task in TASKS:
            self.assertGreaterEqual(len(task.cases), 3)
            self.assertNotIn(task.solution, task.prompt(''))
            self.assertEqual(task.prompt('tip'), task.prompt('') + '\ntip')
        self.assertEqual(validate()['controls'], len(TASKS))

    def test_feedback_needs_specific_failed_check_and_passing_control(self):
        task = TASKS[0]
        self.assertFalse(task.feedback([]))
        self.assertFalse(task.feedback([0, 1, 2]))
        self.assertEqual(task.feedback([1])[0]['edge'], 'left-endpoint')
        self.assertEqual(task.feedback([2])[0]['effect'], 'include')
        self.assertFalse(next(t for t in TASKS if not t.discovery).feedback([1]))
