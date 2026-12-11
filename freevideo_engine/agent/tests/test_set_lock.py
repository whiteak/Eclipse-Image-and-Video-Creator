"""Set lock (spec 2, 11 Dec 2026): shots of one scene share one storyboard set, even after a cut."""
import unittest

from freevideo_engine import storyboard
from freevideo_engine.agent import drama


def shot(i, **more):
    return dict(id='s%d' % i, seconds=6, action='Ada waits.', **more)


class SetPlan(unittest.TestCase):
    def test_scene_shares_first(self):
        play = dict(shots=[shot(0, scene='kitchen'), shot(1, scene='kitchen'), shot(2, scene='Kitchen'), shot(3, scene='kitchen')])
        plan = storyboard.set_plan(play)['plan']
        self.assertEqual({p['key'] for p in plan}, {'scene:kitchen'})
        self.assertEqual([p['first'] for p in plan], [0, 0, 0, 0])

    def test_set_words_without_scene(self):
        play = dict(shots=[shot(i) for i in range(4)])
        sets = ['A small kitchen, morning light.', 'a small  kitchen, morning light', 'A rooftop at night.', '']
        plan = storyboard.set_plan(play, sets)['plan']
        self.assertEqual(plan[0]['key'], plan[1]['key'])
        self.assertEqual(plan[1]['first'], 0)
        self.assertNotEqual(plan[2]['key'], plan[0]['key'])
        self.assertEqual(plan[2]['first'], 2)
        self.assertEqual(plan[3], dict(key=None, first=None))

    def test_scene_wins_over_words(self):
        play = dict(shots=[shot(0, scene='bar'), shot(1, scene='bar')])
        plan = storyboard.set_plan(play, ['a dim bar', 'a dim bar, other words'])['plan']
        self.assertEqual(plan[1]['first'], 0)


class Check(unittest.TestCase):
    def test_scene_without_blocking(self):
        play = dict(aspect='9:16', characters={}, shots=[shot(0, scene='rooftop bar'), shot(1, scene='kitchen')])
        drama.check(play)

    def test_bad_scene(self):
        for bad in (3, '', 'x' * 80):
            with self.assertRaises(drama.Screenplay):
                drama.check(dict(aspect='9:16', characters={}, shots=[shot(0, scene=bad)]))

    def test_old_script_with_blocking(self):
        drama.check(dict(aspect='9:16', characters={}, blocking={'kitchen': 'Ada left.'}, shots=[shot(0, scene='kitchen')]))


if __name__ == '__main__':
    unittest.main()
