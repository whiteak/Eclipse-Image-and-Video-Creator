"""Look presets are options, never defaults (Jason, 7 Dec 2026): words in every shot, a light grade and a music idea,
only when a film picks one, and left out when the script's style already says how the picture looks."""
from pathlib import Path
import unittest

from freevideo_engine import film_look
from freevideo_engine.agent import drama, film_warnings, production


def play(**extra):
    return dict({'title': 'T', 'style': 'Live-action, a modern city at night',
                 'characters': {'a': {'name': 'Ava', 'look': 'x'}},
                 'shots': [{'id': 's', 'seconds': 6, 'framing': 'close-up', 'camera': 'Still camera', 'action': 'Ava waits.'}]}, **extra)


class LookPresets(unittest.TestCase):
    def test_no_look_unless_picked(self):
        film = play()
        text = drama.prompt(film, film['shots'][0])
        for preset in drama.LOOK_PRESETS.values():
            self.assertNotIn(preset['words'], text)
        self.assertEqual(drama.preset_grade(film), 'none')
        self.assertIsNone(drama.preset_of(film))

    def test_a_picked_preset_is_said_and_graded(self):
        for key, preset in drama.LOOK_PRESETS.items():
            film = play(camera_look=key)
            drama.check(film)
            self.assertIn(preset['words'], drama.prompt(film, film['shots'][0]), key)
            self.assertEqual(drama.preset_grade(film), preset['grade'], key)
            self.assertIn(preset['grade'], film_look.LOOKS, key)
            self.assertNotIn('Cinestill', preset['words'])

    def test_premium_night_says_its_own_night(self):
        film = play(camera_look='night')
        self.assertNotIn('It is night', drama.camera_look(film, film['shots'][0]))
        self.assertIn('It is night', drama.camera_look(play(camera_look='commercial'), {'set': 'a bar at night'}))

    def test_a_style_with_its_own_look_leaves_the_preset_out_and_says_so(self):
        film = play(camera_look='luxury', style='Live-action, warm amber lounge light')
        self.assertNotIn(drama.LOOK_PRESETS['luxury']['words'], drama.prompt(film, film['shots'][0]))
        self.assertEqual(drama.preset_grade(film), 'none')
        said = ' '.join(film_warnings.warnings(film, {}))
        self.assertIn('Luxury look is left out', said)
        self.assertIn('"warm"', said)
        cartoon = play(camera_look='classic', style='2D cartoon, bright')
        self.assertEqual(drama.camera_look(cartoon), '')
        self.assertIn('animated or drawn', ' '.join(film_warnings.warnings(cartoon, {})))

    def test_the_join_takes_the_preset_grade_unless_a_look_is_picked(self):
        def joined(**extra):
            state = dict(screenplay=play(**extra))
            look = extra.get('look', drama.preset_grade(state['screenplay']))
            return look
        self.assertEqual(joined(camera_look='mono'), 'mono')
        self.assertEqual(joined(camera_look='mono', look='none'), 'none')
        self.assertIn("drama.preset_grade(state['screenplay'])", Path(production.__file__).read_text(encoding='utf-8'))

    def test_the_page_has_the_same_words(self):
        page = (Path(__file__).resolve().parents[3] / 'web' / 'look_presets.js').read_text(encoding='utf-8')
        for key, preset in drama.LOOK_PRESETS.items():
            self.assertIn('%s: {name: "%s"' % (key, preset['name']), page)
            self.assertIn(preset['words'].replace("'", "'"), page)
            self.assertIn(preset['music'], page)


if __name__ == '__main__':
    unittest.main()
