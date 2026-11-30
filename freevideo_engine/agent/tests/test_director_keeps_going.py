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

    def test_a_tie_goes_to_the_truer_face(self):
        face = lambda n, score, generation: take(n, ["Scarlett's face %.2f, under 0.72" % score], generation)
        shot = dict(id='rail', state='done', takes=[face(1, .39, 0), face(2, .42, 0), face(3, .61, 1), face(4, .57, 1)],
                    decisions=[dict(action='reshoot', shot='rail')])
        self.assertEqual(judge(shot, {}, ask=None).take, 3)


class ReaderUnavailable(unittest.TestCase):
    def test_no_reader_answer_keeps_the_take_with_fewest_problems(self):
        good = lambda n, problems: dict(take=n, state='succeeded', stale=False, generation=0, qa=dict(ok=True, problems=problems))
        shot = dict(id='welcome', state='done', takes=[good(1, ['x']), good(2, []), good(3, ['x', 'y'])], decisions=[])
        sheets = dict(takes=[dict(take=n, image=b'') for n in (1, 2, 3)])
        decision = judge(shot, sheets, ask=lambda *a, **k: None)
        self.assertEqual((decision.action, decision.take), ('choose', 2))

    def test_english_reasons_and_a_0_to_1_scale_are_read(self):
        good = lambda n: dict(take=n, state='succeeded', stale=False, generation=0, qa=dict(ok=True, problems=[], notes=[]))
        shot = dict(id='rail', state='done', takes=[good(1), good(2)], decisions=[])
        sheets = dict(takes=[dict(take=n, image=b'') for n in (1, 2)])
        answer = dict(ratings=[dict(take=1, score=.8, reason='Natural pose, good lighting, slight smile', note='-', captions=False),
                               dict(take=2, score=.9, reason='Better lighting balance, sharper focus on her', note='-', captions=False)])
        decision = judge(shot, sheets, ask=lambda *a, **k: answer)
        self.assertEqual((decision.action, decision.take, decision.reason), ('choose', 2, answer['ratings'][1]['reason']))


if __name__ == '__main__':
    unittest.main()
