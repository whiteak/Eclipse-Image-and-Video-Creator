"""The standard test film's comparison: python -m unittest freevideo_engine.agent.tests.test_pc_compare"""
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
spec = importlib.util.spec_from_file_location('pc_compare', ROOT / 'scripts' / 'pc_compare.py')
pc_compare = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pc_compare)

CAST = {'one-talking': ('Scarlett',), 'two-talking': ('Scarlett', 'James'), 'action': ('James',)}
SCRIPT = {'characters': {'scarlett': {'name': 'Scarlett'}, 'james': {'name': 'James'}},
          'shots': [{'id': 'one-talking', 'cast': ['scarlett']}, {'id': 'two-talking', 'cast': ['scarlett', 'james']},
                    {'id': 'action', 'cast': ['james']}]}


def view(*, scarlett=.74, takes=1, problems=(), seconds=600, status='finished'):
    rows = [dict(take=n + 1, state='succeeded', qa=dict(ok=not problems, problems=list(problems),
                                                         notes=["Scarlett's face %.2f" % scarlett, "James's face 0.80"]))
            for n in range(takes)]
    return dict(status=status, progress=dict(elapsed_seconds=seconds),
                shots=[dict(id='two-talking', chosen=takes, takes=rows), dict(id='empty', chosen=None, takes=[])])


def film(score=.90, seconds=600):
    """The standard film's three shots, every cast face at one score."""
    return {'status': 'finished', 'progress': {'elapsed_seconds': seconds}, 'shots': [
        {'id': shot, 'chosen': 1, 'takes': [{'take': 1, 'state': 'succeeded', 'qa': {'ok': True, 'problems': [], 'notes': [
            "%s's face %.2f" % (person, score) for person in people]}}]} for shot, people in CAST.items()]}


class Compare(unittest.TestCase):
    def test_the_numbers_of_a_run(self):
        made = pc_compare.measure(view(problems=["Scarlett's face 0.55, under 0.65", 'Line not heard']))
        shot = made['shots']['two-talking']
        self.assertEqual(shot['faces'], {'Scarlett': 0.55, 'James': 0.80})      # the problem's score is the one that counts
        self.assertEqual((shot['takes'], shot['kept'], made['seconds'], made['status']), (1, True, 600, 'finished'))
        self.assertFalse(made['shots']['empty']['kept'])

    def test_what_counts_as_worse(self):
        base = pc_compare.measure(view())
        same = pc_compare.compare(base, pc_compare.measure(view(scarlett=.72, seconds=660)))
        self.assertEqual(same, ([], []))                                           # inside the margins: nothing to say
        worse, _ = pc_compare.compare(base, pc_compare.measure(view(scarlett=.66, takes=3, problems=['Line not heard'], seconds=900)))
        text = ' '.join(worse)
        for words in ("Scarlett's face 0.66, approved run 0.74", 'needed 3 takes, approved run 1', 'new problems: Line not heard',
                      'took 15 min, approved run 10 min'):
            self.assertIn(words, text)
        worse, other = pc_compare.compare(base, pc_compare.measure(view(scarlett=.80, seconds=400)))
        self.assertEqual(worse, [])
        self.assertEqual(len(other), 2)

    def test_a_missing_shot_or_face_is_worse(self):
        base = pc_compare.measure(film())
        less = film()
        del less['shots'][1]
        self.assertIn('Shot two-talking is missing', ' '.join(pc_compare.compare(base, pc_compare.measure(less))[0]))
        less = film()
        less['shots'][1]['takes'][0]['qa']['notes'].pop()
        self.assertIn('no face score for James now', ' '.join(pc_compare.compare(base, pc_compare.measure(less))[0]))

    def test_the_minimum_every_run_must_meet(self):
        wanted = pc_compare.expected(SCRIPT)
        self.assertEqual(wanted['two-talking'], ['Scarlett', 'James'])
        self.assertEqual(pc_compare.minimum(pc_compare.measure(film()), wanted), [])
        bad = film(seconds=0)
        bad['status'] = 'failed'
        bad['shots'][0]['chosen'] = None
        bad['shots'][2]['takes'][0]['qa']['notes'] = []
        bad['shots'].append(dict(bad['shots'][1]))
        del bad['shots'][1]
        bad['shots'].append(dict(bad['shots'][-1]))
        text = ' '.join(pc_compare.minimum(pc_compare.measure(bad), wanted))
        for words in ('did not finish', 'time was not recorded', 'one-talking has no kept take', 'action: no face score for James',
                      'two-talking is in the film more than once'):
            self.assertIn(words, text)
        gone = film()
        del gone['shots'][0]
        self.assertIn('one-talking is missing', ' '.join(pc_compare.minimum(pc_compare.measure(gone), wanted)))


class History(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.root = Path(self.folder.name)
        self.history, self.file, self.script = self.root / 'history', self.root / 'standard.json', self.root / 'script.json'
        self.script.write_text(json.dumps(SCRIPT))

    def tearDown(self):
        self.folder.cleanup()

    def go(self, value, label='run'):
        self.file.write_text(json.dumps(value))
        return pc_compare.main([str(self.file), '--history', str(self.history), '--label', label, '--script', str(self.script)])

    def approve(self, *more):
        return pc_compare.main(['--history', str(self.history), '--script', str(self.script), '--approve', *more])

    def test_a_first_run_is_not_approved_by_itself(self):
        self.assertEqual(self.go(film()), 1)
        words = (self.history / 'latest.md').read_text()
        self.assertIn('No approved run', words)
        self.assertIn('--approve', words)
        self.assertFalse((self.history / 'approved.json').exists())
        self.assertEqual(self.approve(), 0)
        self.assertEqual(self.go(film(.89)), 0)

    def test_runs_are_set_against_the_approved_run_so_drops_cannot_add_up(self):
        self.go(film(.90))
        self.approve()
        for score in (.89, .88, .87):
            self.assertEqual(self.go(film(score)), 0)                             # each within .03 of the approved .90
        self.assertEqual(self.go(film(.86)), 1)                                   # one step more is .04 under it
        self.assertEqual(self.go(film(.85)), 1)                                   # a worse run never became the reference
        self.assertIn('approved run 0.90', (self.history / 'latest.md').read_text())

    def test_a_run_below_the_minimum_cannot_be_approved_and_the_old_approval_is_kept(self):
        self.go(film(.90), 'good')
        self.approve()
        bad = film()
        bad['shots'][2]['takes'][0]['qa']['notes'] = []
        self.assertEqual(self.go(bad, 'bad'), 1)
        self.assertEqual(self.approve(), 1)                                       # the newest run fails the minimum
        self.go(film(.95), 'better')
        self.assertEqual(self.approve(), 0)
        self.assertEqual(len(list(self.history.glob('approved-until-*.json.old'))), 1)
        self.assertEqual(json.loads((self.history / 'approved.json').read_text())['shots']['action']['faces']['James'], .95)

    def test_an_unfinished_run_is_not_kept_and_same_second_runs_do_not_overwrite(self):
        failed = film()
        failed['status'] = 'failed'
        self.assertEqual(self.go(failed), 1)
        self.assertEqual(list(self.history.glob('*.json')), [])
        pc_compare.time.strftime, real = (lambda *a: '20261209-010000'), pc_compare.time.strftime
        try:
            self.go(film(.90), 'same')
            self.go(film(.91), 'same')
        finally:
            pc_compare.time.strftime = real
        self.assertEqual(len(list(self.history.glob('20261209-010000-same*.json'))), 2)

    def test_a_record_saved_before_approval_existed_can_be_approved(self):
        self.history.mkdir()
        old = {'status': 'finished', 'seconds': 1252.0, 'shots': {
            'one-talking': {'takes': 1, 'kept': True, 'problems': [], 'faces': {'Scarlett': 0.79}},
            'two-talking': {'takes': 2, 'kept': True, 'problems': [], 'faces': {'Scarlett': 0.62, 'James': 0.45}},
            'action': {'takes': 1, 'kept': True, 'problems': [], 'faces': {'James': 0.89}}}}
        (self.history / '20261209-224714-a2421427.json').write_text(json.dumps(old))   # last night's PC run
        self.assertEqual(self.approve('20261209-224714-a2421427.json'), 0)
        self.assertEqual(json.loads((self.history / 'approved.json').read_text()), old)


if __name__ == '__main__':
    unittest.main()
