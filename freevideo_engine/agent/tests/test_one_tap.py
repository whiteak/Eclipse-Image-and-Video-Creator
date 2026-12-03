import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from freevideo_engine.agent import drama
from freevideo_engine.lora_studio import cast_loras
from freevideo_engine import report_card as rc


class FilmStill(unittest.TestCase):
    """A film shot is never started from the card's studio still (it morphed into the set over 1.2-1.7 s)."""

    def folders(self, root):
        Path(root, 'still.png').write_bytes(b'x')
        Path(root, 'lora-studio').mkdir()
        Path(root, 'lora-studio', 'links.json').write_text(json.dumps(
            {'c1': dict(first_frames={'close': 'still.png'}, size=[720, 1280])}), encoding='utf-8')
        return SimpleNamespace(get_input_directory=lambda: root)

    def test_a_film_prompt_keeps_its_size_but_starts_without_the_still(self):
        with tempfile.TemporaryDirectory() as root:
            folders = self.folders(root)
            media = dict(references=[dict(path='a.png', cast='c1')])
            _, made, w, h = cast_loras.recipe('integrated_multimodal_description: [Shot 1] Close-up. She talks.',
                                              media, 720, 1280, folders=folders)
            self.assertNotIn('first', made)
            self.assertEqual((w, h), (720, 1280))
            _, made, _, _ = cast_loras.recipe('Ann talks to the camera', media, 720, 1280, folders=folders)
            self.assertTrue(made['first'].endswith('still.png'))


class OpeningRestart(unittest.TestCase):
    def test_a_jump_in_the_first_two_seconds_fails_even_when_take_qa_missed_it(self):
        report = dict(faces=[], flags=[dict(check='cut', t=1.3, text='Hard cut at 1.3 s')])
        with mock.patch.object(rc, 'saved', return_value=report):
            problems, _ = rc.for_take('o', 'i', 'x', planned=[], seen=[])
            self.assertTrue(any('1.3 s' in p for p in problems))
        late = dict(faces=[], flags=[dict(check='cut', t=4.0, text='Hard cut at 4.0 s')])
        with mock.patch.object(rc, 'saved', return_value=late):
            problems, _ = rc.for_take('o', 'i', 'x', planned=[], seen=[])
            self.assertEqual(problems, [])


class Framing(unittest.TestCase):
    def play(self):
        return dict(characters=dict(j=dict(name='James')))

    def test_a_close_up_says_it_holds(self):
        text = drama.prompt(self.play(), dict(cast=['j'], framing='Close-up, head and shoulders',
                                              action='James sits on the sofa reading.'))
        self.assertIn('never pulls back to show the body, legs or feet', text)
        medium = drama.prompt(self.play(), dict(cast=['j'], framing='Medium shot', action='James reads.'))
        self.assertIn('stays waist-up', medium)
        wide = drama.prompt(self.play(), dict(cast=['j'], framing='Wide shot', action='James reads.'))
        self.assertNotIn('pulls back', wide)


if __name__ == '__main__':
    unittest.main()
