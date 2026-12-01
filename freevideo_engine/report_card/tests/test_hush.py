"""Made-up talking is taken out of a film shot that has no lines."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

from freevideo_engine.agent import media
from freevideo_engine import report_card

RATE = 48000


def room(seconds, seed=0):
    return (np.random.default_rng(seed).standard_normal((2, round(seconds * RATE))) * .003).astype(np.float32)


class Spans(unittest.TestCase):
    def test_words_are_widened_merged_and_kept_inside_the_take(self):
        spans = media.hush_spans([(1.0, 1.2), (1.3, 1.6), (3.9, 4.2)], 4.0, pad=.1)
        self.assertEqual([(round(a, 3), round(b, 3)) for a, b in spans], [(.9, 1.7), (3.8, 4.0)])

    def test_an_empty_word_is_left_out(self):
        self.assertEqual(media.hush_spans([(1.0, 1.0)], 4.0), [])


class Hush(unittest.TestCase):
    def test_a_voice_gives_way_to_the_takes_own_background(self):
        sound = room(4)
        t = np.arange(RATE) / RATE
        sound[:, RATE:2 * RATE] += (.3 * np.sin(2 * np.pi * 220 * t)).astype(np.float32)
        out, fill = media.hush(sound, RATE, [(.9, 2.1)])
        self.assertEqual(fill, 'tone')
        self.assertEqual(out.shape, sound.shape)
        inside = np.sqrt(np.mean(out[:, round(1.1 * RATE):round(1.9 * RATE)] ** 2))
        outside = np.sqrt(np.mean(out[:, 3 * RATE:] ** 2))
        self.assertLess(inside, .01)                       # the voice is gone
        self.assertGreater(inside, outside * .5)           # and the room is still there, not a hole
        np.testing.assert_array_equal(out[:, 3 * RATE:], sound[:, 3 * RATE:])

    def test_talking_from_start_to_finish_goes_silent(self):
        sound = room(1) + .2
        out, fill = media.hush(sound, RATE, [(0., 1.)])
        self.assertEqual(fill, 'silence')
        self.assertEqual(float(np.abs(out).max()), 0.)

    def test_nothing_heard_changes_nothing(self):
        sound = room(1)
        out, _ = media.hush(sound, RATE, [])
        np.testing.assert_array_equal(out, sound)


class FilmTake(unittest.TestCase):
    def run_take(self, flags, after=()):
        with tempfile.TemporaryDirectory() as root:
            folder = Path(root) / 'take'
            folder.mkdir()
            (folder / 'video.mp4').write_bytes(b'voiced')
            first = dict(flags=flags, notes=[], trimmed_frames=2)

            def hushed(video, out, spans):
                Path(out).write_bytes(b'quiet')
                return 'tone'
            with mock.patch.object(report_card, 'take_folder', return_value=folder), \
                    mock.patch.object(report_card, 'saved', return_value=first), \
                    mock.patch.object(report_card, 'build', return_value=dict(flags=list(after), notes=[])) as build, \
                    mock.patch.object(media, 'hush_voice', side_effect=hushed) as hush:
                changed = report_card.hush_film_take(root, root, 'take-%s' % id(flags))
                again = report_card.hush_film_take(root, root, 'take-%s' % id(flags))
            files = {p.name: p.read_bytes() for p in folder.iterdir()}
            report = json.loads(files[report_card.FILE]) if report_card.FILE in files else None
            return changed, again, files, report, hush, build

    def test_talking_in_a_quiet_shot_is_removed_once_and_the_original_kept(self):
        flag = dict(check='speech', t=0, text='Someone talks in a shot with no lines: "hello there you".', spans=[[1., 1.4]])
        changed, again, files, report, hush, build = self.run_take([flag])
        self.assertTrue(changed)
        self.assertFalse(again)
        self.assertEqual(files['video.mp4'], b'quiet')
        self.assertEqual(files['video.voiced.mp4'], b'voiced')
        self.assertEqual(hush.call_count, 1)
        self.assertEqual(report['voice_removed'], 'tone')
        self.assertEqual(report['trimmed_frames'], 2)
        problems, notes = report_card.take_qa_part(report)
        self.assertEqual(problems, [])
        self.assertTrue(any(note.startswith('Made-up talking') for note in notes))

    def test_a_take_without_talking_is_left_alone(self):
        changed, _, files, _, hush, _ = self.run_take([dict(check='pop', frame=0, text='x')])
        self.assertFalse(changed)
        self.assertEqual(files['video.mp4'], b'voiced')
        hush.assert_not_called()

    def test_talking_still_heard_afterwards_still_counts(self):
        flag = dict(check='speech', t=0, text='Someone talks in a shot with no lines: "a b c".', spans=[[1., 1.4]])
        _, _, _, report, _, _ = self.run_take([flag], after=[dict(flag)])
        self.assertTrue(report_card.take_qa_part(report)[0])


if __name__ == '__main__':
    unittest.main()
