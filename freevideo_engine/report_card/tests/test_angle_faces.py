"""Turned faces scored against the card's own turned pictures (FREEVIDEO_ANGLE_FACES)."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from freevideo_engine import report_card as rc

_PIN = mock.patch.dict(os.environ, {'FREEVIDEO_FACE_MODEL': 'buffalo_l'})


def setUpModule():
    _PIN.start()


def tearDownModule():
    _PIN.stop()


def track(score, look, n=20, angled=False):
    return [dict(t=i / 4, score=score, look=look, **({'angled': True} if angled else {})) for i in range(n)]


class AngleFaces(unittest.TestCase):
    card = dict(name='Ann', bar=.72)

    def test_off_unless_asked(self):
        with mock.patch.dict(os.environ, {'FREEVIDEO_ANGLE_FACES': ''}):
            self.assertFalse(rc.angle_faces())
        with mock.patch.dict(os.environ, {'FREEVIDEO_ANGLE_FACES': 'on'}):
            self.assertTrue(rc.angle_faces())

    def test_a_turned_face_keeps_its_better_angled_score(self):
        samples = [dict(t=0, faces=[dict(name='Ann', score=.55, angle=.74, look=.5),
                                    dict(name='Bob', score=.70, angle=.60, look=.5),
                                    dict(name='Cat', score=.70, look=0)])]
        faces = rc.use_angles(samples)[0]['faces']
        self.assertEqual((faces[0]['score'], faces[0]['front_score'], faces[0]['angled']), (.74, .55, True))
        self.assertEqual(faces[1]['score'], .70)
        self.assertNotIn('angled', faces[1])
        self.assertNotIn('angled', faces[2])

    def test_angled_conversation_face_is_judged_at_the_full_bar(self):
        low = rc.face_summary(self.card, track(.65, .45, angled=True), talking=True)
        self.assertFalse(low['passed'])
        self.assertEqual(low['bar'], .72)
        self.assertTrue(low['angled'])
        self.assertTrue(rc.face_summary(self.card, track(.74, .45, angled=True), talking=True)['passed'])

    def test_without_turned_pictures_the_lowered_bar_stays(self):
        face = rc.face_summary(self.card, track(.60, .45), talking=True)
        self.assertEqual(face['bar'], .59)
        self.assertNotIn('angled', face)

    def test_cards_split_front_and_turned_pictures(self):
        with tempfile.TemporaryDirectory() as out, tempfile.TemporaryDirectory() as inp:
            store = Path(out) / 'FreeVideo' / '.agent' / 'jobs' / 'cast'
            store.mkdir(parents=True)
            for name in ('face.png', 'tq.png', 'side.png', 'back.png'):
                (Path(inp) / name).write_bytes(b'x')
            images = [dict(label=label, media=dict(file=name)) for label, name in
                      (('face', 'face.png'), ('three_quarter', 'tq.png'), ('side', 'side.png'), ('back', 'back.png'))]
            (store / 'c1.json').write_text(json.dumps(dict(card=dict(id='c1', kind='character', name='Ann', images=images))))
            take = Path(out) / 'take'
            take.mkdir()
            (take / 'prompt.txt').write_text('@Ann walks.', encoding='utf-8')
            with mock.patch('freevideo_engine.lora_studio.cast_loras.read_links', return_value={}):
                card, = rc.cast_cards(out, inp, take)
            self.assertEqual([Path(p).name for p in card['pictures']], ['face.png'])
            self.assertEqual([Path(p).name for p in card['angled']], ['tq.png', 'side.png'])


if __name__ == '__main__':
    unittest.main()


class JudgeBothWays(unittest.TestCase):
    def test_saved_take_judged_now_and_angled(self):
        from freevideo_engine.report_card import angle_check as angle_faces
        cards = [dict(name='Ann', bar=.72, pictures=['f'], angled=['t']), dict(name='Bob', bar=.72, pictures=['g'], angled=[])]
        samples = [dict(t=i, faces=[dict(name='Ann', score=.60, angle=.76, look=.5, box=[0, 0, 200, 200]),
                                    dict(name='Bob', score=.61, look=.5, box=[300, 0, 500, 200])]) for i in range(8)]
        with tempfile.TemporaryDirectory() as root:
            folder = Path(root)
            (folder / 'prompt.txt').write_text('Ann and Bob talk to each other, not to the camera.', encoding='utf-8')
            with mock.patch.object(rc, 'cast_cards', return_value=cards):
                rows = angle_faces.judge(root, root, folder, run=lambda video, cards: dict(samples=samples, refs={'Ann': 1, 'Bob': 1}, height=1472))
        ann, bob = sorted(rows, key=lambda row: row['name'])
        self.assertEqual((ann['now']['bar'], ann['now']['passed']), (.59, True))
        self.assertEqual((ann['angled']['bar'], ann['angled']['median'], ann['angled']['passed']), (.72, .76, True))
        self.assertEqual(bob['now']['bar'], bob['angled']['bar'])   # no turned pictures: judged as before
