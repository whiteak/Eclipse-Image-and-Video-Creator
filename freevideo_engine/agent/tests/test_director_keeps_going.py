import unittest

from freevideo_engine.agent.builtin_director import film_summary, judge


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


class FilmSummary(unittest.TestCase):
    def test_names_weak_shots_and_checks_that_did_not_run(self):
        clean = dict(id='walk', chosen=1, takes=[dict(take=1, qa=dict(ok=True, problems=[], notes=["Ada's face 0.80"]))])
        self.assertEqual(film_summary([clean]), '')
        weak = dict(id='rail', chosen=2, takes=[dict(take=1, qa=dict(problems=['x'])),
                                                dict(take=2, qa=dict(problems=["Ada's face 0.61, under 0.72"], notes=['Speech not checked: no checker']))])
        text = film_summary([clean, weak])
        self.assertIn("rail (Ada's face 0.61, under 0.72)", text)
        self.assertIn('speech', text)
        self.assertNotIn('walk', text)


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


class TruestFace(unittest.TestCase):
    @staticmethod
    def shot(state, scores):
        face = lambda n, f: dict(take=n, state='succeeded', stale=False, generation=0,
                                 qa=dict(ok=True, problems=[], notes=["Scarlett's face %.2f" % f]))
        return dict(id='rail', state=state, takes=[face(n, f) for n, f in scores], decisions=[])

    def answer(self, *scores):
        return dict(ratings=[dict(take=n, score=s, reason='fine', note='-', captions=False) for n, s in scores])

    def test_waits_for_every_take_while_shooting(self):
        shot = self.shot('shooting', [(1, .60), (2, .70)])
        sheets = dict(takes=[dict(take=n, image=b'') for n in (1, 2)])
        self.assertEqual(judge(shot, sheets, ask=lambda *a, **k: self.answer((1, 9), (2, 8))).action, 'wait')

    def test_keeps_the_truest_face_among_close_ratings(self):
        shot = self.shot('done', [(1, .60), (2, .70), (3, .75)])
        sheets = dict(takes=[dict(take=n, image=b'') for n in (1, 2, 3)])
        # Take 3 has the best face but the reader rates it 2 points under the best: not kept.
        decision = judge(shot, sheets, ask=lambda *a, **k: self.answer((1, 9), (2, 8.5), (3, 7)))
        self.assertEqual((decision.action, decision.take), ('choose', 2))

if __name__ == '__main__':
    unittest.main()


class FaceDip(unittest.TestCase):
    def test_a_passing_face_that_slips_for_a_second_is_named_not_failed(self):
        from freevideo_engine import report_card
        from freevideo_engine.agent import builtin_director
        report = dict(faces=[dict(name='Ann', median=.8, worst=.5, bar=.72, passed=True),
                             dict(name='Bo', median=.8, worst=.7, bar=.72, passed=True)])
        problems, notes = report_card.take_qa_part(report)
        self.assertEqual(problems, [])
        self.assertEqual(notes, ["Ann's face 0.80, but 0.50 at its worst second", "Bo's face 0.80"])
        shots = [dict(id='s1', chosen=1, takes=[dict(take=1, qa=dict(problems=[], notes=notes))]),
                 dict(id='s2', chosen=1, takes=[dict(take=1, qa=dict(problems=[], notes=["Bo's face 0.80"]))])]
        self.assertEqual(builtin_director.film_summary(shots), 'A face slips for a moment in: s1.')


class FaultInTheReason(unittest.TestCase):
    def shot(self):
        ok = lambda n: dict(take=n, state='succeeded', stale=False, generation=0, qa=dict(ok=True, problems=[], notes=[]))
        return dict(id='cam', state='done', takes=[ok(1), ok(2)], decisions=[])

    def judged(self, ratings):
        sheets = dict(takes=[dict(take=1, image='a.jpg'), dict(take=2, image='b.jpg')])
        return judge(self.shot(), sheets, ask=lambda prompt, images, *, schema, max_tokens: dict(ratings=ratings))

    def test_a_take_whose_reason_names_no_fault_is_kept_over_a_near_equal_one_that_does(self):
        decision = self.judged([dict(take=1, score=8, reason='Face slightly blurred, minor motion blur', note='x', captions=False),
                                dict(take=2, score=7.5, reason='Natural expression, clear lighting', note='x', captions=False)])
        self.assertEqual((decision.action, decision.take), ('choose', 2))

    def test_a_clearly_better_take_still_wins(self):
        decision = self.judged([dict(take=1, score=9, reason='Slightly blurred at the end', note='x', captions=False),
                                dict(take=2, score=7, reason='Fine', note='x', captions=False)])
        self.assertEqual(decision.take, 1)
