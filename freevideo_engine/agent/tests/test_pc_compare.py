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


def view(*, scarlett=.74, takes=1, problems=(), seconds=600, status='finished'):
    rows = [dict(take=n + 1, state='succeeded', qa=dict(ok=not problems, problems=list(problems),
                                                         notes=["Scarlett's face %.2f" % scarlett, "James's face 0.80"]))
            for n in range(takes)]
    return dict(status=status, progress=dict(elapsed_seconds=seconds),
                shots=[dict(id='two-talking', chosen=takes, takes=rows), dict(id='empty', chosen=None, takes=[])])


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
        for words in ("Scarlett's face 0.66, was 0.74", 'needed 3 takes, was 1', 'new problems: Line not heard', 'took 15 min, was 10 min'):
            self.assertIn(words, text)
        worse, other = pc_compare.compare(base, pc_compare.measure(view(scarlett=.80, seconds=400)))
        self.assertEqual(worse, [])
        self.assertEqual(len(other), 2)
        self.assertIn('did not finish', pc_compare.compare(base, pc_compare.measure(view(status='failed')))[0][0])

    def test_runs_are_kept_and_set_against_the_last_finished_one(self):
        with tempfile.TemporaryDirectory() as root:
            file, history = Path(root) / 'standard.json', Path(root) / 'history'
            file.write_text(json.dumps(view()))
            worse, words = pc_compare.run(file, history, 'abc123')
            self.assertEqual(worse, [])
            self.assertIn('First run', words)
            file.write_text(json.dumps(view(status='failed')))
            self.assertTrue(pc_compare.run(file, history, 'bad')[0])
            self.assertEqual(len(list(history.glob('*.json'))), 1)                 # the failed run is not kept to compare with
            file.write_text(json.dumps(view(scarlett=.60)))
            self.assertEqual(pc_compare.main([str(file), '--history', str(history), '--label', 'def456']), 1)
            self.assertIn("was 0.74", (history / 'latest.md').read_text())


if __name__ == '__main__':
    unittest.main()
