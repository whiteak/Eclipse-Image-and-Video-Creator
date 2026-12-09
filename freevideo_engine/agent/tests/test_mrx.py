"""The commercial-safe track splitter: python -m unittest freevideo_engine.agent.tests.test_mrx"""
import hashlib
import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

from freevideo_engine.stems import mrx, service

RATE = mrx.SAMPLE_RATE


def shares(music, dialogue, ambience):
    """A stand-in network: every source gets a fixed share of the sound at every resolution."""
    def run(magnitudes):
        out = {}
        for n in mrx.SIZES:
            shape = magnitudes['mag_%d' % n].shape
            mask = np.empty((shape[0], 3, shape[1], shape[2]), np.float32)
            for index, share in enumerate((music, dialogue, ambience)):
                mask[:, index] = share / len(mrx.SIZES)
            out['mask_%d' % n] = mask
        return out
    return run


class Transform(unittest.TestCase):
    def test_the_inverse_gives_the_sound_back_at_every_resolution(self):
        signal = np.random.default_rng(1).standard_normal(RATE).astype(np.float32) * .1
        for n in mrx.SIZES:
            spectrum = mrx.stft(signal, n)
            self.assertEqual(spectrum.shape, (n // 2 + 1, 1 + len(signal) // mrx.HOP))
            self.assertLess(np.abs(mrx.istft(spectrum, n, len(signal)) - signal).max(), 1e-4)

    def test_a_pure_tone_has_the_magnitude_the_network_was_trained_on(self):
        n = 1024
        tone = np.sin(2 * np.pi * (RATE / n * 64) * np.arange(RATE) / RATE).astype(np.float32)
        magnitude = np.abs(mrx.stft(tone, n))[:, 40]
        self.assertEqual(int(magnitude.argmax()), 64)
        self.assertAlmostEqual(float(magnitude.max()), np.sqrt(n) / 4, delta=.05)    # Hann sum n/2, half per side, / sqrt(n)


class Split(unittest.TestCase):
    def test_parts_keep_the_length_and_add_up_to_the_sound_across_pieces(self):
        rng = np.random.default_rng(2)
        audio = (rng.standard_normal((2, RATE * 45)) * .05).astype(np.float32)     # three 20 s pieces, two cross-fades
        seen = []
        parts = mrx.split(shares(.5, .3, .2), audio, progress=seen.append)
        self.assertEqual(set(parts), {'dialogue', 'music', 'ambience'})
        self.assertEqual(seen[-1], 1.)
        total = sum(parts.values())
        self.assertEqual(total.shape, audio.shape)
        self.assertLess(np.abs(total - audio).max(), 2e-3)
        self.assertLess(np.abs(parts['music'] - .5 * audio).max(), 2e-3)
        self.assertLess(np.abs(parts['dialogue'] - .3 * audio).max(), 2e-3)

    def test_very_short_and_empty_sound(self):
        short = np.full((2, 500), .01, np.float32)
        self.assertEqual(mrx.split(shares(1, 0, 0), short)['music'].shape, (2, 500))
        self.assertEqual(mrx.split(shares(1, 0, 0), np.zeros((2, 0), np.float32))['music'].shape, (2, 0))

    def test_a_file_becomes_the_tracks_the_editor_expects(self):
        from freevideo_engine.stems.separate import write_wav
        with tempfile.TemporaryDirectory() as root:
            source = Path(root) / 'in.wav'
            write_wav(source, np.random.default_rng(3).standard_normal((2, RATE * 2)).astype(np.float32) * .05)
            paths, numbers = mrx.separate_file(source, Path(root) / 'out', None, run=shares(.4, .4, .2))
            self.assertEqual(sorted(paths), ['ambience', 'dialogue', 'music'])
            for name in ('dialogue.wav', 'dialogue.mp4', 'music.wav', 'music.mp4', 'ambience.wav', 'ambience.mp4', 'mix.wav'):
                self.assertTrue((Path(root) / 'out' / name).is_file(), name)
            self.assertAlmostEqual(numbers['seconds'], 2., delta=.01)


class Choice(unittest.TestCase):
    def test_mrx_is_the_default_and_bandit_only_when_asked_for(self):
        with tempfile.TemporaryDirectory() as root, mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop('FREEVIDEO_STEMS', None)
            self.assertEqual(service.model(), 'mrx')
            self.assertTrue(str(service.weights(root)).endswith('mrx.int8.onnx'))
            self.assertFalse(service.ready(root))
            os.environ['FREEVIDEO_STEMS'] = 'bandit'
            self.assertEqual(service.model(), 'bandit')
            self.assertTrue(str(service.weights(root)).endswith('bandit_plus_cocktail.pt'))

    def test_the_download_is_kept_only_when_it_is_the_published_file(self):
        body = b'model-bytes'
        with tempfile.TemporaryDirectory() as root:
            target = Path(root) / 'stems' / 'mrx.int8.onnx'
            opener = lambda request, timeout: io.BytesIO(body)
            with self.assertRaises(OSError):
                mrx.download(target, opener=opener)
            self.assertEqual(list(target.parent.iterdir()), [])
            with mock.patch.object(mrx, 'BYTES', len(body)), mock.patch.object(mrx, 'SHA256', hashlib.sha256(body).hexdigest()):
                mrx.download(target, opener=opener)
                self.assertTrue(mrx.present(target))


if __name__ == '__main__':
    unittest.main()
