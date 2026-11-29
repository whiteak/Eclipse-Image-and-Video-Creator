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

    def test_two_people_name_no_card(self):
        refs = cast_references(PLAY, {'action': 'Scarlett and James talk.'}, CARDS)['references']
        self.assertTrue(refs and not any('cast' in r for r in refs))


if __name__ == '__main__':
    unittest.main()
