"""The saved film report says what each shot's kept take scored and what was not checked."""
import unittest

from freevideo_engine.agent import film_report


def shot(identity, problems=(), notes=(), takes=2, **qa):
    rows = [dict(take=n + 1, state='succeeded', qa=dict(problems=[], notes=[])) for n in range(takes)]
    rows[-1]['qa'] = dict(problems=list(problems), notes=list(notes), **qa)
    return dict(id=identity, chosen=takes, takes=rows)


class Report(unittest.TestCase):
    def test_faces_problems_and_missing_checks_are_read_from_the_kept_take(self):
        found = film_report.rows([
            shot('s1', notes=["Ann's face 0.81", "Bo's face 0.80, but 0.50 at its worst second"]),
            shot('s2', problems=["Ann's face 0.55, under 0.72", 'line not heard: hello'], heard='hallo'),
            shot('s3', notes=['Speech not checked: no checker', 'Made-up talking was taken out of this shot\'s sound']),
        ])
        self.assertEqual(found[0]['faces'], [('Ann', .81, 'pass', None), ('Bo', .8, 'dip', .5)])
        self.assertEqual(found[1]['faces'], [('Ann', .55, 'fail', None)])
        self.assertEqual(found[1]['problems'], ['line not heard: hello'])
        self.assertEqual(found[2]['missed'], ['speech'])
        self.assertEqual(len(found[2]['notes']), 1)
        self.assertEqual((found[0]['takes'], found[0]['kept']), (2, 2))

    def test_the_verdict_names_weak_shots_then_missing_checks(self):
        self.assertEqual(film_report.verdict(film_report.rows([shot('s1', notes=["Ann's face 0.81"])]))[0], 'clean')
        self.assertEqual(film_report.verdict(film_report.rows([shot('s1', problems=['x']), shot('s2')])),
                         ('look', 'Worth another look: s1.'))
        self.assertEqual(film_report.verdict(film_report.rows([shot('s1', notes=['Faces not checked: none'])]))[0], 'unchecked')

    def test_the_page_escapes_what_it_shows(self):
        page = film_report.page('<Film>', [shot('s<1>', problems=['a <b> c'])])
        self.assertIn('&lt;Film&gt;', page)
        self.assertIn('a &lt;b&gt; c', page)
        self.assertNotIn('<b>', page)

    def test_a_shot_without_a_checked_take_says_so(self):
        page = film_report.page('F', [dict(id='s1', chosen=1, takes=[dict(take=1, state='succeeded', qa=None)])])
        self.assertIn('This take was not checked', page)


if __name__ == '__main__':
    unittest.main()
