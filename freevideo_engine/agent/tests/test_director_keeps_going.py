import unittest

from freevideo_engine.agent.builtin_director import judge


def take(n, problems, generation):
    return dict(take=n, state='succeeded', stale=False, generation=generation, qa=dict(ok=False, problems=problems))


class DirectorKeepsGoing(unittest.TestCase):
    def test_first_failure_reshoots(self):
        shot = dict(id='door', state='done', takes=[take(1, ['a'], 0), take(2, ['a', 'b'], 0)], decisions=[])
        self.assertEqual(judge(shot, {}, ask=None).action, 'reshoot')

    def test_after_the_reshoot_it_keeps_the_least_bad_take(self):
        shot = dict(id='door', state='done', takes=[take(1, ['a', 'b'], 0), take(2, ['a', 'b'], 0),
                                                     take(3, ['a'], 1), take(4, ['a', 'b', 'c'], 1)],
                    decisions=[dict(action='reshoot', shot='door')])
        decision = judge(shot, {}, ask=None)
        self.assertEqual((decision.action, decision.take), ('choose', 3))


if __name__ == '__main__':
    unittest.main()
