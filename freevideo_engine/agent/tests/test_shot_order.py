"""Moving shots in Change the film: python -m unittest freevideo_engine.agent.tests.test_shot_order"""
import json
from pathlib import Path
import re
import shutil
import subprocess
import unittest

from freevideo_engine.agent import production
from freevideo_engine.agent.productions import join_finish, overlays


def film():
    return dict(title='Promo', aspect='9:16', quality='medium',
                characters=dict(ava=dict(name='Ava'), ben=dict(name='Ben')), shots=[
                    dict(id='hello', seconds=6, framing='close-up', action='Ava smiles.', sound='a quiet bar',
                         lines=[dict(who='ava', line='Find your night out in one tap.')]),
                    dict(id='app', screen='freevideo/screens/booking.mp4', seconds=3),
                    dict(id='walk', seconds=4, framing='wide', action='Ava walks to the door.'),
                    dict(id='door', seconds=4, framing='wide', action='She opens the door.', **{'continue': True}),
                    dict(id='reply', seconds=6, framing='close-up', action='Ben nods.', sound='a quiet bar',
                         lines=[dict(who='ben', line='See you there.')]),
                    dict(id='glance', seconds=3, over='reply', show=1.5, framing='close-up', action='Ava grins.')])


def finished():
    state = production.new('d1', dict(screenplay=film(), director='builtin'), now='2026-12-07T00:00:00Z')
    kids = lambda: {t['job']: dict(status='succeeded', id='j%012x' % i, result={})
                    for i, t in enumerate(t for shot in state['shots'] for t in shot['takes'])}
    for step in range(8):
        production.advance(state, kids(), now='2026-12-07T00:00:0%dZ' % step)
        for shot in state['shots']:
            if shot['takes'] and not shot.get('chosen'):
                production.choose(state, shot['id'], shot['takes'][0]['take'], by='agent', now='2026-12-07T00:00:0%dZ' % step)
    production.finish(state, by='user', now='2026-12-07T00:01:00Z')
    return state


def chosen(state, identity):
    shot = next(s for s in state['shots'] if s['id'] == identity)
    return production._chosen(shot)['job']


class ShotOrder(unittest.TestCase):
    def test_moved_shots_join_again_in_the_new_order_without_filming(self):
        state = finished()
        takes_before = sum(len(s['takes']) for s in state['shots'])
        order = ['reply', 'walk', 'door', 'hello', 'glance']
        production.finish(state, by='user', order=order, now='2026-12-07T00:02:00Z')
        join = state['joins'][-1]
        self.assertEqual(len(state['joins']), 2)                         # a new cut; the first stays
        self.assertEqual(join['takes'], [chosen(state, i) for i in order])
        self.assertEqual(join['order'], order)
        self.assertEqual(sum(len(s['takes']) for s in state['shots']), takes_before)   # nothing filmed again
        self.assertEqual(production.view(state)['order'], order)
        # The cutaway still lies over its own host, now the first clip.
        rows = overlays(state, join['takes'], ['reply', 'walk', 'door', 'hello'])
        laid = {row['id']: row for row in rows}
        self.assertEqual((laid['glance']['clip'], laid['glance']['source']), (0, dict(job_ref=chosen(state, 'glance'))))
        self.assertEqual(laid['app']['clip'], 3)                          # the screen follows "hello"
        # Styled moves land where the story cuts: "door" still carries on from "walk".
        self.assertEqual(join_finish(state, dict(join, transition='flash')), dict(transitions=['flash', 'cut', 'flash']))

    def test_the_order_is_kept_for_the_next_join_and_can_go_back(self):
        state = finished()
        order = ['walk', 'door', 'hello', 'reply', 'glance']
        production.finish(state, by='user', order=order, now='2026-12-07T00:02:00Z')
        production.finish(state, by='user', transition='crossfade', now='2026-12-07T00:03:00Z')
        self.assertEqual(state['joins'][-1]['order'], order)              # later joins (after a reshoot) keep it
        written = [s['id'] for s in state['shots']]
        production.finish(state, by='user', order=written, now='2026-12-07T00:04:00Z')
        self.assertNotIn('order', state['joins'][-1])
        self.assertIsNone(state['order'])

    def test_the_same_order_twice_is_one_join(self):
        state = finished()
        order = ['walk', 'door', 'hello', 'reply', 'glance']
        production.finish(state, by='user', order=order, now='2026-12-07T00:02:00Z')
        production.finish(state, by='user', order=order, now='2026-12-07T00:03:00Z')
        self.assertEqual(len(state['joins']), 2)

    def test_a_shot_that_carries_on_must_follow_its_shot(self):
        state = finished()
        for order in (['door', 'walk', 'hello', 'reply', 'glance'],       # the carried-on shot moved before its own
                      ['walk', 'hello', 'door', 'reply', 'glance'],       # split from it
                      ['walk', 'door', 'hello', 'reply'],                 # a shot left out
                      ['walk', 'door', 'hello', 'reply', 'reply'],        # a shot twice
                      ['walk', 'door', 'hello', 'reply', 'nowhere']):
            with self.assertRaises(production.ProductionError, msg=order):
                production.finish(state, by='user', order=order, now='2026-12-07T00:02:00Z')
        self.assertEqual(len(state['joins']), 1)
        # A cutaway can sit anywhere in the list: it is never a clip of its own.
        production.finish(state, by='user', order=['glance', 'reply', 'walk', 'door', 'hello'], now='2026-12-07T00:02:00Z')
        self.assertEqual(len(state['joins']), 2)


WEB = Path(__file__).resolve().parents[3] / 'web'


@unittest.skipUnless(shutil.which('node'), 'needs node')
class PageBlocks(unittest.TestCase):
    """The page's blocks of shots that move together (web/film_paste.js shotBlocks), run in node on a real view."""
    def blocks(self, view):
        source = (WEB / 'film_paste.js').read_text(encoding='utf-8')
        body = re.search(r'export function shotBlocks\(view\) \{.*?\n\}\n', source, re.S).group()
        script = body.replace('export ', '') + 'console.log(JSON.stringify(shotBlocks(%s).map(b => b.map(s => s.id))));' % json.dumps(view)
        out = subprocess.run(['node', '--input-type=module'], input=script, capture_output=True, text=True, timeout=60)
        self.assertEqual(out.returncode, 0, out.stderr)
        return json.loads(out.stdout)

    def test_carried_on_shots_and_cutaways_move_with_their_shot(self):
        state = finished()
        view = production.view(state)
        self.assertEqual(self.blocks(view), [['hello'], ['walk', 'door'], ['reply', 'glance']])
        production.finish(state, by='user', order=['reply', 'glance', 'walk', 'door', 'hello'], now='2026-12-07T00:02:00Z')
        self.assertEqual(self.blocks(production.view(state)), [['reply', 'glance'], ['walk', 'door'], ['hello']])


if __name__ == '__main__':
    unittest.main()
