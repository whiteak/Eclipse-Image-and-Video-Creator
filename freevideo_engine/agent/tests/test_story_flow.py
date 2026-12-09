"""Real screens and story flow in films: python -m unittest freevideo_engine.agent.tests.test_story_flow"""
from copy import deepcopy
import unittest

from freevideo_engine.agent import drama, flow, production
from freevideo_engine.agent.productions import join_finish, laid_ids, overlays


def film(**extra):
    play = dict(title='Promo', aspect='9:16', quality='medium',
                characters=dict(ava=dict(name='Ava'), ben=dict(name='Ben')), shots=[
                    dict(id='hello', seconds=6, framing='close-up', action='Ava smiles at the camera.', sound='a quiet bar',
                         lines=[dict(who='ava', line='Find your night out in one tap.')]),
                    dict(id='app', screen='freevideo/screens/booking.mp4', seconds=3),
                    dict(id='reply', seconds=6, framing='close-up', action='Ben nods.', sound='a quiet bar',
                         lines=[dict(who='ben', line='See you there.')])])
    play.update(extra)
    return play


def plan(play):
    return production.plan(dict(screenplay=play, director='builtin'))


class Screens(unittest.TestCase):
    def test_a_screen_is_shown_over_the_shot_before_it_and_never_filmed(self):
        made = plan(film())
        play = made['request']['screenplay']
        self.assertEqual([s['id'] for s in play['shots']], ['hello', 'reply'])
        self.assertEqual(play['screens'], [dict(id='app', screen='freevideo/screens/booking.mp4', seconds=3, over='hello')])
        self.assertEqual([s['id'] for s in made['preview']['shots']], ['hello', 'reply'])
        self.assertEqual(made['preview']['screens'], [dict(id='app', over='hello', seconds=3)])
        again = plan(deepcopy(play))   # a saved film plans the same
        self.assertEqual(again['request']['screenplay']['screens'], play['screens'])

    def test_a_screen_opening_the_film_starts_with_the_first_shot(self):
        play = film()
        play['shots'].insert(0, play['shots'].pop(1))
        screens = plan(play)['request']['screenplay']['screens']
        self.assertEqual((screens[0]['over'], screens[0]['at']), ('hello', 0))

    def test_a_screen_can_name_its_shot_and_line(self):
        play = film()
        play['shots'][1].update(over='reply', line=1, at=.5, screen=dict(file='rec.mov', start=2, end=5))
        screen = plan(play)['request']['screenplay']['screens'][0]
        self.assertEqual((screen['over'], screen['line'], screen['at']), ('reply', 1, .5))

    def test_mistakes_are_told_in_the_screens_own_place(self):
        cases = [(dict(screen='notes.txt'), '/shots/1/screen'),
                 (dict(over='nowhere'), '/shots/1/over'),
                 (dict(over='reply', line=3), '/shots/1/line'),
                 (dict(lines=[dict(who='ava', line='Hi')]), '/shots/1/lines'),
                 (dict(screen=dict(file='a.mp4', start=4, end=2)), '/shots/1/screen/end')]
        for change, path in cases:
            play = film()
            play['shots'][1].update(change)
            with self.assertRaises(drama.Screenplay) as caught:
                drama.check(play)
            self.assertIn(path, [p['path'] for p in caught.exception.problems], change)
        play = film()
        play['shots'][0]['line'] = 1                     # line goes only with over or screen
        with self.assertRaises(drama.Screenplay):
            drama.check(play)

    def test_a_film_of_screens_only_is_refused(self):
        play = film()
        play['shots'] = [play['shots'][1]]
        with self.assertRaises(production.ProductionError):
            plan(play)


class Laid(unittest.TestCase):
    def finished(self, play):
        state = production.new('d1', dict(screenplay=play, director='builtin'), now='2026-12-04T00:00:00Z')
        kids = lambda: {t['job']: dict(status='succeeded', id='j%012x' % i, result={})
                        for i, t in enumerate(t for shot in state['shots'] for t in shot['takes'])}
        for step in range(6):
            production.advance(state, kids(), now='2026-12-04T00:00:0%dZ' % step)
            for shot in state['shots']:
                if shot['takes'] and not shot.get('chosen'):
                    production.choose(state, shot['id'], shot['takes'][0]['take'], by='agent', now='2026-12-04T00:00:0%dZ' % step)
        production.finish(state, by='agent', now='2026-12-04T00:01:00Z')
        return state

    def test_a_cutaway_and_a_screen_are_laid_over_their_hosts_not_joined_as_clips(self):
        play = film()
        play['shots'].append(dict(id='glance', seconds=3, takes=1, over='hello', line=1, at=.8, show=1.8,
                                  framing='close-up', action='Ben listens and nods.'))
        state = self.finished(play)
        self.assertEqual(laid_ids(state), {'glance'})
        join = state['joins'][-1]
        refs = join['takes']
        self.assertEqual(len(refs), 3)                    # the cutaway is filmed like any shot
        rows = overlays(state, refs, ['hello', 'reply'])
        self.assertEqual(rows[0], dict(clip=0, until=0, id='app', kind='screen',
                                       source=dict(file='freevideo/screens/booking.mp4'), seconds=3))
        self.assertEqual(rows[1], dict(clip=0, until=0, id='glance', kind='shot', source=dict(job_ref=refs[2]),
                                       seconds=1.8, line=1, lines=1, at=.8))
        # Transitions are counted between the clips that are joined: two clips, one join.
        self.assertEqual(join_finish(state, dict(join, transition='flash')), dict(transitions=['flash']))

    def test_a_screens_phone_style_comes_from_the_screen_or_the_film(self):
        play = film(phone='studio')
        play['shots'].append(dict(id='app2', screen='freevideo/screens/rates.png', phone='hero', tap=[.5, .8]))
        state = self.finished(play)
        rows = overlays(state, state['joins'][-1]['takes'], ['hello', 'reply'])
        self.assertEqual([(r['id'], r['phone']) for r in rows], [('app', 'studio'), ('app2', 'hero')])
        self.assertEqual((rows[1]['tap'], 'tap' in rows[0]), ([.5, .8], False))
        rows = overlays(self.finished(film()), self.finished(film())['joins'][-1]['takes'], ['hello', 'reply'])
        self.assertNotIn('phone', rows[0])   # left out: the join's own default (a phone over the shot)

    def test_a_phone_style_must_be_known_and_only_on_a_screen(self):
        play = film()
        play['shots'][1]['tap'] = [2, .5]
        with self.assertRaises(drama.Screenplay) as caught:
            drama.check(play)
        self.assertIn('/shots/1/tap', [p['path'] for p in caught.exception.problems])
        for play, path in ((film(phone='tilted'), '/phone'), (film(), '/shots/1/phone'), (film(), '/shots/0/phone')):
            if path == '/shots/1/phone':
                play['shots'][1]['phone'] = 'fancy'
            if path == '/shots/0/phone':
                play['shots'][0]['phone'] = 'scene'
            with self.assertRaises(drama.Screenplay) as caught:
                drama.check(play)
            self.assertIn(path, [p['path'] for p in caught.exception.problems])

    def test_a_shot_cannot_continue_a_laid_shot(self):
        play = film()
        play['shots'][2]['continue'] = True
        with self.assertRaises(drama.Screenplay):
            drama.check(play)


class Flow(unittest.TestCase):
    def test_shots_fit_their_words(self):
        play = film()
        play['shots'][0]['seconds'] = 14
        play['shots'][2]['lines'][0]['line'] = ' '.join(['word'] * 20)
        changes = flow.pace(play)
        self.assertEqual([(i, old) for i, old, _, _ in changes], [(0, 14), (2, 6)])
        self.assertLess(changes[0][2], 14)
        self.assertGreater(changes[1][2], 6)
        play['shots'][0]['action'] = 'Ava walks in and smiles.'   # time for the walk is kept
        self.assertEqual([i for i, *_ in flow.pace(play)], [2])

    def test_a_conversation_gets_the_listeners_glance_and_a_film_with_screens_no_made_up_phone(self):
        made = plan(film())
        smoother = made['preview']['flow']
        kinds = [row['kind'] for row in smoother['added']]
        self.assertIn('glance', kinds)
        self.assertNotIn('phone', kinds)
        glance = next(s for s in smoother['screenplay']['shots'] if s['id'] == smoother['added'][0]['id'])
        self.assertEqual((glance['over'], glance['line'], glance['takes']), ('hello', 1, 1))
        self.assertIn('Ben', glance['action'])
        self.assertEqual(smoother['added'][0]['place'], 'reply')     # drawn in Ben's own place
        # The smoother film plans, and is not smoothed twice.
        again = plan(smoother['screenplay'])
        self.assertNotIn('flow', again['preview'])

    def test_no_glance_between_people_in_different_places(self):
        play = film()
        play['shots'][2]['sound'] = 'traffic on a wet street'
        added = plan(play)['preview'].get('flow', {}).get('added', [])
        self.assertNotIn('glance', [row['kind'] for row in added])

    def test_a_phone_glow_without_a_drawn_screen_when_there_are_no_recordings(self):
        play = film()
        del play['shots'][1]
        play['shots'][1]['sound'] = 'street'
        play['shots'][0]['seconds'] = play['shots'][1]['seconds'] = 12
        added = plan(play)['preview']['flow']['added']
        phone = [row for row in added if row['kind'] == 'phone']
        self.assertEqual(len(phone), 1)

    def test_long_films_get_no_cutaways(self):
        play = film()
        for shot in play['shots']:
            if 'screen' not in shot:
                shot['seconds'] = 15
        play['shots'] += [dict(id='more%d' % i, seconds=15, action='The city at night.') for i in range(8)]
        smoother = plan(play)['preview'].get('flow')
        self.assertFalse([row for row in (smoother or {}).get('added', [])])


class PlaceDetail(unittest.TestCase):
    def test_never_the_first_picture_and_only_for_a_described_place(self):
        play = {'title': 'T', 'characters': {'a': {'name': 'Ava'}, 'b': {'name': 'Ben'}},
                'scenes': {'bar': 'a dim cocktail bar with brass lamps', 'home': ''},
                'shots': [{'id': 'one', 'seconds': 6, 'scene': 'bar', 'action': 'Ava waits.'},
                          {'id': 'two', 'seconds': 6, 'scene': 'home', 'action': 'Ben reads.'},
                          {'id': 'three', 'seconds': 6, 'scene': 'bar', 'action': 'Ava smiles.'}]}
        places = [(kind, i) for kind, i, _, _ in flow.cutaways(play) if kind == 'place']
        self.assertEqual(places, [('place', 2)])   # not shot one, not the undescribed home
        shot = flow._cutaway(play, 'place', play['shots'][2])
        self.assertIn('brass lamps', shot['action'])


class Lengths(unittest.TestCase):
    def test_a_short_line_in_a_long_shot_is_fitted_when_planned(self):
        play = film()
        del play['shots'][1]
        play['shots'][0].update(seconds=8, action='Ava sits at a dressing table, turned slightly toward the camera, and smiles.',
                                lines=[dict(who='ava', line='Welcome to Seven Sins Entertainment.')])
        made = plan(play)
        shot = made['request']['screenplay']['shots'][0]
        self.assertLess(shot['seconds'], 6)
        self.assertEqual(made['preview']['paced'][0]['was'], 8)
        play['keep_lengths'] = True
        self.assertEqual(plan(play)['request']['screenplay']['shots'][0]['seconds'], 8)

    def test_a_shot_with_a_motion_keeps_its_length_and_is_warned_about(self):
        from freevideo_engine.agent import film_warnings
        play = film()
        del play['shots'][1]
        play['shots'][0].update(seconds=12, action='Ava walks to the window and smiles.')
        self.assertEqual(plan(play)['request']['screenplay']['shots'][0]['seconds'], 12)
        found = film_warnings.warnings(play, {}, faces=True, speech=True)
        self.assertTrue(any('mouthing' in text for text in found))


if __name__ == '__main__':
    unittest.main()


class WrittenLines(unittest.TestCase):
    def test_a_takes_lines_come_from_the_script_not_the_productions_shot(self):
        from freevideo_engine.agent import productions
        state = dict(shots=[dict(id='party', takes=[])],
                     screenplay=dict(shots=[dict(id='party', lines=[dict(who='s', line='Your night, handled.')]),
                                            dict(id='walk', action='walks')]))
        self.assertEqual(productions.written_lines(state, 'party'), ['Your night, handled.'])
        self.assertEqual(productions.written_lines(state, 'walk'), [])
        self.assertEqual(productions.written_lines(state, 'gone'), [])
