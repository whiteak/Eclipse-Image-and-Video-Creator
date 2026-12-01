import unittest

from freevideo_engine.agent.drama import cast_references


def card(identity):
    return {'id': identity, 'revision': 1, 'name': identity, 'description': 'A person.',
            'images': [{'label': 'face', 'media': {'file': identity + '_face.png'}},
                       {'label': 'front', 'media': {'file': identity + '_front.png'}}]}


PLAY = {'characters': {'scarlett': {'name': 'Scarlett', 'card': 'c1'}, 'james': {'name': 'James', 'card': 'c2'}}}
CARDS = {'c1': card('c1'), 'c2': card('c2')}


class FilmCastRecipeTest(unittest.TestCase):
    def test_one_person_names_their_card(self):
        refs = cast_references(PLAY, {'action': 'Scarlett walks in.'}, CARDS)['references']
        self.assertTrue(refs and all(r.get('cast') == {'id': 'c1'} for r in refs))

    def test_one_person_in_a_wide_film_goes_to_the_ensemble_model(self):
        from freevideo_engine.agent.productions import ensemble_shot
        resolved = cast_references(dict(PLAY, aspect='16:9'), {'action': 'Scarlett walks in.'}, CARDS)
        self.assertTrue(resolved['references'] and not any('cast' in r for r in resolved['references']))
        self.assertTrue(ensemble_shot(resolved, {'continues': False}, {}))
        tall = cast_references(dict(PLAY, aspect='9:16'), {'action': 'Scarlett walks in.'}, CARDS)
        self.assertFalse(ensemble_shot(tall, {'continues': False}, {}))

    def test_one_person_with_a_storyboard_frame_keeps_their_pictures(self):
        from freevideo_engine.agent.productions import ensemble_shot
        first = {'file': 'storyboard/frame.png'}
        resolved = cast_references(dict(PLAY, aspect='9:16'), {'action': 'Scarlett walks in.', 'first': first}, CARDS)
        refs = resolved['references']
        self.assertEqual(refs[0], first)                       # the frame is Picture 1, the card's pictures follow
        self.assertTrue(len(refs) > 1 and not any('cast' in r for r in refs))   # no LoRA tag: the Ensemble model takes none
        self.assertTrue(ensemble_shot(resolved, {'continues': False}, {}))

    def test_two_people_name_no_card(self):
        refs = cast_references(PLAY, {'action': 'Scarlett and James talk.'}, CARDS)['references']
        self.assertTrue(refs and not any('cast' in r for r in refs))


if __name__ == '__main__':
    unittest.main()
