import unittest

from freevideo_engine.agent.drama import cast

PLAY = {'characters': {'scarlett': {'name': 'Scarlett', 'card': 'c1'}, 'james': {'name': 'James', 'card': 'c2'},
                       'ava': {'name': 'Ava'}}}


class CastNamesTest(unittest.TestCase):
    def test_names_anywhere_in_the_shot(self):
        self.assertEqual(cast(PLAY, {'action': 'Scarlett walks in.'}), ['scarlett'])
        self.assertEqual(cast(PLAY, {'idea': 'James opens the door for @Scarlett'}), ['scarlett', 'james'])
        self.assertEqual(cast(PLAY, {'prompt': 'Close-up of James smiling.'}), ['james'])
        self.assertEqual(cast(PLAY, {'action': 'The door opens.', 'cuts': [{'at': 2, 'action': 'Ava waves.'}]}), ['ava'])

    def test_speakers_first_and_no_false_matches(self):
        shot = {'action': 'Scarlett listens.', 'cuts': [{'at': 1, 'lines': [{'who': 'james', 'text': 'Hi'}]}]}
        self.assertEqual(cast(PLAY, shot), ['james', 'scarlett'])
        self.assertEqual(cast(PLAY, {'action': 'Jameson the butler waits.'}), [])


if __name__ == '__main__':
    unittest.main()


class AloneInFrame(unittest.TestCase):
    def test_cast_is_alone_unless_the_script_brings_people(self):
        from freevideo_engine.agent.drama import prompt
        play = {'characters': {'james': {'name': 'James'}, 'ava': {'name': 'Ava'}}}
        alone = prompt(play, {'id': 'a', 'seconds': 5, 'action': 'James stands by the bar and smiles.'})
        self.assertIn('James is the only person in the frame', alone)
        pair = prompt(play, {'id': 'b', 'seconds': 5, 'action': 'James and Ava stand at the railing.'})
        self.assertIn('James and Ava are the only people in the frame', pair)
        busy = prompt(play, {'id': 'c', 'seconds': 5, 'action': 'James walks through a crowd of guests.'})
        self.assertNotIn('only person', busy)
