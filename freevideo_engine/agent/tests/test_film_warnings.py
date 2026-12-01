import unittest

from freevideo_engine.agent.film_warnings import warnings


def card(voice=False, face=True):
    rows = [{'label': 'face' if face else 'sheet', 'media': {'file': 'x.png'}}]
    return {'id': 'c', 'revision': 1, 'name': 'x', 'images': rows, **({'voice': {'clip': {'file': 'v.wav'}}} if voice else {})}


def play(shots, **characters):
    return {'characters': characters, 'shots': shots}


AVA, BEN = {'name': 'Ava', 'card': 'c1'}, {'name': 'Ben', 'card': 'c2'}
LINE = lambda who: [{'who': who, 'line': 'Hello there.'}]


class FilmWarnings(unittest.TestCase):
    def test_a_clean_film_has_none(self):
        film = play([{'id': 'a', 'action': 'Ava walks in.', 'lines': LINE('ava')}, {'id': 'b', 'action': 'Ava smiles.', 'lines': LINE('ava')}], ava=AVA)
        self.assertEqual(warnings(film, {'c1': card(voice=True)}), [])

    def test_voice_without_a_clip_in_two_shots(self):
        film = play([{'id': 'a', 'action': 'Ava walks in.', 'lines': LINE('ava')}, {'id': 'b', 'action': 'Ava smiles.', 'lines': LINE('ava')}], ava=AVA)
        found = warnings(film, {'c1': card()})
        self.assertEqual(len(found), 1)
        self.assertIn('Ava speaks in more than one shot with no voice clip', found[0])
        one = play([{'id': 'a', 'action': 'Ava walks in.', 'lines': LINE('ava')}], ava=AVA)
        self.assertEqual(warnings(one, {'c1': card()}), [])    # one shot: nothing to keep the same

    def test_no_face_picture_two_people_and_missing_checks(self):
        film = play([{'id': 'door', 'action': 'Ava and Ben stand at the door.'}, {'id': 'solo', 'action': 'Ben nods.', 'lines': LINE('ben')}], ava=AVA, ben=BEN)
        found = warnings(film, {'c1': card(face=False), 'c2': card(voice=True)}, faces=False, speech=False)
        text = ' | '.join(found)
        self.assertIn('The cast card of Ava has no face or front picture', text)
        self.assertIn('One shot puts two or more cast members in one frame (door)', text)
        self.assertIn('The face check is not working', text)
        self.assertIn('The speech check is not working', text)


if __name__ == '__main__':
    unittest.main()
