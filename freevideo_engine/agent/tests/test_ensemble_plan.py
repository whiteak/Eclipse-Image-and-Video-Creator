"""Ensemble shot picture plan (spec 1, 11 Dec 2026): every person keeps a face picture, pictures are labelled for what
they show, written traits and the Films retention wording."""
import json
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from freevideo_engine import ensemble
from freevideo_engine.agent import drama


def card(key, name, description=None, face=True, second=True, outfit=None):
    images = []
    if face:
        images.append(dict(media=dict(file='%s/face.png' % key), label='face'))
    if second:
        images.append(dict(media=dict(file=second if isinstance(second, str) else '%s/other.png' % key), label='other'))
    images.append(dict(media=dict(file='%s/front.png' % key), label='front'))
    return dict(id=key, name=name, kind='character', description=description, images=images)


def links_for(cards):
    return {c['id']: dict(first_frames=dict(waist='%s/waist.png' % c['id'])) for c in cards}


NAMES = ['Ada', 'Ben', 'Cy', 'Dee', 'Eve']


class PicturePlan(unittest.TestCase):
    def test_two_to_four_people_all_have_faces(self):
        for count in (2, 3, 4):
            cards = [card(n.lower(), n) for n in NAMES[:count]]
            pictures, head = ensemble.plan(cards, links_for(cards), 'open.png')
            self.assertLessEqual(len(pictures), ensemble.MAX_REFERENCES)
            self.assertEqual(pictures[0], 'open.png')
            for number, c in enumerate(cards, 1):
                line = re.search(r'<Subject %d> is %s: face <Picture (\d+)>' % (number, c['name']), head)
                self.assertIsNotNone(line, (count, head))
                self.assertEqual(pictures[int(line.group(1)) - 1], '%s/face.png' % c['id'])
        # With four, some outfits drop out but nobody crashes or loses their face.
        self.assertIn('ada/face.png', pictures)
        self.assertIn('dee/face.png', pictures)

    def test_three_people_keep_outfits_before_extras(self):
        cards = [card(n.lower(), n, second=False) for n in NAMES[:3]]
        pictures, head = ensemble.plan(cards, links_for(cards), 'open.png')
        self.assertEqual(head.count('outfit exactly as in'), 3)

    def test_five_people_refused(self):
        cards = [card(n.lower(), n) for n in NAMES]
        with tempfile.TemporaryDirectory() as folder:
            store = Path(folder) / 'FreeVideo' / '.agent' / 'jobs' / 'cast'
            store.mkdir(parents=True)
            for c in cards:
                (store / (c['id'] + '.json')).write_text(json.dumps(dict(card=c)))
            with self.assertRaisesRegex(ValueError, r'^An Ensemble shot holds up to four people; three is the most reliable\.$'):
                ensemble.prepare(folder, folder, [c['id'] for c in cards], 'open.png', 'text')

    def test_second_same_as_face_is_not_a_second_face(self):
        ada = card('ada', 'Ada', second='ada/face.png')
        ben = card('ben', 'Ben')
        _, head = ensemble.plan([ada, ben], links_for([ada, ben]), 'open.png')
        line = head.split('<Subject 2>')[0]
        self.assertNotIn(' and <Picture', line)
        self.assertRegex(line, r'face <Picture 2>, outfit exactly as in <Picture \d+>')

    def test_outfit_same_as_face_not_neutral_copied(self):
        ada = card('ada', 'Ada', face=False, second=False)   # front only: face and outfit are the same file
        ben = card('ben', 'Ben', face=False, second=False)
        pictures, head = ensemble.plan([ada, ben], {}, 'open.png')
        self.assertIn('<Subject 1> is Ada: face <Picture 2>, outfit exactly as in <Picture 2>.', head)
        self.assertEqual(ensemble.picture_plan([ada, ben], {}, 'open.png')[2], set())
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            store = root / 'FreeVideo' / '.agent' / 'jobs' / 'cast'
            store.mkdir(parents=True)
            from PIL import Image
            for c in (ada, ben):
                (store / (c['id'] + '.json')).write_text(json.dumps(dict(card=c)))
                (root / c['id']).mkdir()
                Image.new('RGB', (4, 4)).save(root / c['id'] / 'front.png')
            Image.new('RGB', (4, 4)).save(root / 'open.png')
            with mock.patch('freevideo_engine.lora_studio.cast_loras.read_links', return_value={}):
                pictures, _, _ = ensemble.prepare(folder, folder, ['ada', 'ben'], 'open.png', 'They talk.')
        self.assertTrue(pictures[0].startswith('freevideo/ensemble/neutral-'))
        self.assertEqual(pictures[1:], ['ada/front.png', 'ben/front.png'])

    def test_traits(self):
        long = 'Tall woman with long red hair, green eyes and freckles, ' + 'wearing a black leather dress, ' * 10
        ada = card('ada', 'Ada', description=long)
        ben = card('ben', 'Ben')
        _, head = ensemble.plan([ada, ben], {}, 'open.png')
        words = re.search(r'<Subject 1> is Ada \(([^)]*)\)', head).group(1)
        self.assertTrue(words.startswith('Tall woman with long red hair'))
        self.assertLessEqual(len(words), ensemble.TRAITS)
        self.assertFalse(words.endswith(','))
        self.assertIn('<Subject 2> is Ben: face', head)

    def test_screen_side(self):
        ada, ben = card('ada', 'Ada'), card('ben', 'Ben')
        _, head = ensemble.plan([ada, ben], {}, 'open.png', text='Ada stands on the left. Ben waits by the door.')
        first, second = head.split('<Subject 2>')
        self.assertIn('on the left of the frame', first)
        self.assertNotIn('of the frame', second)


class Sections(unittest.TestCase):
    def test_plain_text_gets_four_sections(self):
        ada, ben = card('ada', 'Ada'), card('ben', 'Ben')
        out = ensemble.sections([ada, ben], 'Ada hands Ben a glass. Ben smiles <d>[English] Thanks.</d>')
        self.assertTrue(out.startswith('summary: <Subject 1> hands <Subject 2> a glass.'))
        self.assertIn('retention_analysis:\n%s\n%s\n' % (drama.kept_line(1), drama.kept_line(2)), out)
        self.assertIn('detailed_description:\n<Subject 1> hands <Subject 2> a glass.', out)

    def test_own_layout_kept(self):
        text = 'summary: my own\n\ndetailed_description: Ada waves.'
        self.assertEqual(ensemble.sections([card('ada', 'Ada'), card('ben', 'Ben')], text), text)

    def test_wording_matches_films(self):
        films = drama.ref2va('integrated_multimodal_description: [Shot 1] Ada waves.\n\noverall_soundscape: quiet',
                             dict(references=[1], subjects=[dict(name='Ada', pictures=(1, 1))]))
        self.assertIn(drama.kept_line(1), films)

    def test_voices(self):
        ada = dict(card('ada', 'Ada'), voice=dict(clip=dict(file='ada/v.wav')))
        out = ensemble.sections([ada, card('ben', 'Ben')], 'Ada talks.', voices=True)
        self.assertIn(drama.voice_line(1, 1), out)


if __name__ == '__main__':
    unittest.main()
