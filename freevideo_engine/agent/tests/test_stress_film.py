"""Faults the stress film "The Late Table" found (2 Dec 2026): python -m unittest freevideo_engine.agent.tests.test_stress_film"""
import unittest

from freevideo_engine.agent import drama
from freevideo_engine.report_card import VOICE_SOUND, face_summary


class SceneMusic(unittest.TestCase):
    def test_a_piano_in_the_room_is_music_in_the_scene(self):
        shot = dict(id='piano', action='The empty restaurant.', sound='A slow, quiet piano tune played in the room.')
        self.assertTrue(drama.music_in_scene(shot))
        self.assertFalse(drama.no_music(shot))

    def test_a_shot_with_no_music_words_has_none(self):
        shot = dict(id='pour', action='Wine is poured into a glass.', sound='Rain on the windows.')
        self.assertFalse(drama.music_in_scene(shot))
        self.assertTrue(drama.no_music(shot))


class Laughter(unittest.TestCase):
    def test_laughs_and_sighs_are_not_words(self):
        for word in ('ha', 'hahaha', 'ha-ha', 'heh', 'hmm', 'mm', 'oh', 'ah'):
            self.assertTrue(VOICE_SOUND.fullmatch(word), word)

    def test_words_are_words(self):
        for word in ('yo', 'you', 'should', 'i', 'he', 'a', 'hello', 'hot'):
            self.assertFalse(VOICE_SOUND.fullmatch(word), word)


class Rounding(unittest.TestCase):
    def test_a_face_that_shows_as_the_bar_passes(self):
        card = dict(name='Scarlett', bar=.72)
        track = [dict(score=.716, size=200, t=i) for i in range(5)]
        self.assertTrue(face_summary(card, track)['passed'])
        self.assertFalse(face_summary(card, [dict(score=.714, size=200, t=i) for i in range(5)])['passed'])


if __name__ == '__main__':
    unittest.main()


class PictureWinsOverScriptLook(unittest.TestCase):
    def test_a_carded_person_in_the_first_picture_keeps_the_pictures_clothes(self):
        from freevideo_engine.agent import drama
        play = dict(characters=dict(james=dict(name='James', look='a man in a white shirt, open collar', card='c1'),
                                    waiter=dict(name='the waiter', look='an older man in a black waistcoat')),
                    shots=[])
        shot = dict(id='a', action='James and the waiter talk.', first=dict(file='freevideo/storyboard/a.png'))
        text = drama.prompt(play, shot)
        self.assertNotIn('white shirt', text)
        self.assertIn('black waistcoat', text)
        self.assertNotIn('white shirt', drama.prompt(play, dict(id='b', action='James and the waiter talk.')))
        play['characters']['james'].pop('card')
        self.assertIn('white shirt', drama.prompt(play, dict(id='b', action='James and the waiter talk.')))


class BigFeeling(unittest.TestCase):
    def test_a_laughing_shot_is_asked_to_play_it_small(self):
        from freevideo_engine.agent import drama
        play = dict(characters=dict(scarlett=dict(name='Scarlett')), shots=[])
        self.assertIn('played small', drama.prompt(play, dict(id='a', action='Scarlett laughs.')))
        self.assertIn('played small', drama.prompt(play, dict(id='c', action='Scarlett grins.')))
        self.assertNotIn('played small', drama.prompt(play, dict(id='b', action='Scarlett waits.')))


class TurnedAway(unittest.TestCase):
    card = dict(name='Scarlett', bar=.72)

    def test_a_face_turned_away_all_shot_is_still_judged(self):
        from freevideo_engine import report_card
        track = [dict(score=.51, look=.4), dict(score=.45, look=.5)] + [dict(score=.38, look=1.5)] * 9
        found = report_card.face_summary(self.card, track)
        self.assertIs(found['passed'], False)
        self.assertEqual(len(report_card.take_qa_part(dict(faces=[found]))[0]), 1)

    def test_only_seconds_facing_the_camera_are_judged(self):
        from freevideo_engine import report_card
        track = [dict(score=.8, look=.1)] * 4 + [dict(score=.4, look=1.4)] * 6
        found = report_card.face_summary(self.card, track)
        self.assertTrue(found['passed'])
        self.assertIn('left out', found['text'])
        wrong = report_card.face_summary(self.card, [dict(score=.3, look=.1)] * 4 + [dict(score=.4, look=1.4)] * 6)
        self.assertIs(wrong['passed'], False)


class LoudLaughsMadeSmall(unittest.TestCase):
    def test_the_action_words_themselves_are_made_small(self):
        from freevideo_engine.agent import drama
        play = dict(characters=dict(scarlett=dict(name='Scarlett'), james=dict(name='James')), shots=[])
        text = drama.prompt(play, dict(id='a', action='Scarlett laughs out loud, her head tipping back for a moment, and James laughs with her.'))
        self.assertIn('Scarlett smiles with lips together and eyes open', text)
        self.assertNotIn('laughs', text)
        self.assertIn('eyes stay open', text)
        self.assertNotIn('out loud', text)
        self.assertNotIn('head tipping back', text)
        self.assertEqual(drama.small('Scarlett sits back in her chair.'), 'Scarlett sits back in her chair.')


class LaughWarning(unittest.TestCase):
    def test_a_laugh_with_two_cast_members_is_warned_about_at_check(self):
        from freevideo_engine.agent import film_warnings
        play = dict(characters=dict(scarlett=dict(name='Scarlett', card='c1'), james=dict(name='James', card='c2')),
                    shots=[dict(id='laugh', action='Scarlett laughs and James laughs with her.'),
                           dict(id='talk', action='Scarlett and James sit at the table.'),
                           dict(id='solo', action='Scarlett laughs.')])
        cards = dict(c1=dict(images=[dict(label='face')], voice=None), c2=dict(images=[dict(label='face')], voice=None))
        found = [w for w in film_warnings.warnings(play, cards) if 'big expression' in w]
        self.assertEqual(len(found), 1)
        self.assertIn('(laugh)', found[0])


class OffCamera(unittest.TestCase):
    def test_someone_who_only_spoke_off_camera_is_not_in_the_shot(self):
        from freevideo_engine.agent.drama import _in_picture
        self.assertFalse(_in_picture('Scarlett laughs at something James said, off camera.', 'James'))
        self.assertTrue(_in_picture('Scarlett laughs at something James said, off camera.', 'Scarlett'))
        self.assertTrue(_in_picture('James looks off camera.', 'James'))


class OwnCastList(unittest.TestCase):
    def test_a_shots_own_cast_is_its_whole_cast(self):
        from freevideo_engine.agent import drama
        play = dict(characters=dict(scarlett=dict(name='Scarlett'), james=dict(name='James')))
        shot = dict(id='a', cast=['scarlett'], action='Scarlett smiles at James across the table.')
        self.assertEqual(drama.cast(play, shot), ['scarlett'])
        self.assertEqual(drama.cast(play, dict(id='b', action='Scarlett smiles at James across the table.')), ['scarlett', 'james'])
        spoken = dict(id='c', cast=['scarlett'], action='Scarlett listens.', lines=[dict(who='james', line='Hello.')])
        self.assertEqual(drama.cast(play, spoken), ['james', 'scarlett'])


class ReshootNoteNeverSpoken(unittest.TestCase):
    def test_a_check_note_becomes_directions_only(self):
        from freevideo_engine.agent import production
        play = dict(characters=dict(scarlett=dict(name='Scarlett')), shots=[])
        shot = dict(id='a', action='Scarlett sits.', lines=[dict(who='scarlett', line='Then you can buy me dinner.')])
        note = ("Problems last time: Scarlett's face 0.59, under 0.72; Scarlett's face 0.62, under 0.72; "
                'Line not heard clearly: "Then you can buy me dinner."; slight blur')
        text = production.corrected_prompt(play, shot, note)
        for word in ('Problems', 'last time', 'Correction', 'did not look', 'not heard', 'blur', '0.59'):
            self.assertNotIn(word, text)
        self.assertEqual(text.count("Scarlett's face matches the reference exactly."), 1)
        self.assertIn('Each scripted line is said once', text)
        self.assertEqual(text.count('Then you can buy me dinner'), 1)

    def test_a_note_with_nothing_to_ask_for_changes_nothing(self):
        from freevideo_engine.agent import production
        play = dict(characters=dict(scarlett=dict(name='Scarlett')), shots=[])
        shot = dict(id='a', action='Scarlett sits.')
        self.assertEqual(production.corrected_prompt(play, shot, 'Problems last time: slight blur'), production.corrected_prompt(play, shot))

    def test_the_users_own_note_is_kept_without_a_label(self):
        from freevideo_engine.agent import production
        play = dict(characters=dict(scarlett=dict(name='Scarlett')), shots=[])
        text = production.corrected_prompt(play, dict(id='a', action='Scarlett sits.'), 'She looks at the window')
        self.assertIn('She looks at the window.', text)
        self.assertNotIn('Correction', text)


class Listeners(unittest.TestCase):
    """Cast who only listen while someone else speaks are asked for small reactions, not stillness."""

    def play(self):
        return dict(characters=dict(s=dict(name='Scarlett'), j=dict(name='James'), w=dict(name='the waiter')))

    def test_silent_cast_beside_a_speaker_react(self):
        from freevideo_engine.agent import drama
        text = drama.prompt(self.play(), dict(cast=['s', 'j', 'w'], action='The waiter arrives at the table.',
                                              lines=[dict(who='w', line='Good evening.')]))
        self.assertIn('Scarlett and James listen with the lips closed: halfway through, they exchange a quick glance', text)
        self.assertNotIn('the waiter listens', text.lower())

    def test_a_shot_with_no_lines_or_with_everyone_speaking_adds_nothing(self):
        from freevideo_engine.agent import drama
        quiet = drama.prompt(self.play(), dict(cast=['s', 'j'], action='They sit at the table.'))
        both = drama.prompt(self.play(), dict(cast=['s', 'j'], action='They talk.',
                                              lines=[dict(who='s', line='Hi.'), dict(who='j', line='Hello.')]))
        self.assertNotIn('listen', quiet)
        self.assertNotIn('listen', both)


class EyeLine(unittest.TestCase):
    """People talking to each other look at each other, not into the lens (Jason, 3 Dec 2026)."""

    def play(self):
        return dict(characters=dict(s=dict(name='Scarlett'), j=dict(name='James'), w=dict(name='the waiter')))

    def test_two_people_talking_look_at_each_other(self):
        from freevideo_engine.agent import drama
        text = drama.prompt(self.play(), dict(cast=['s', 'j'], action='They talk across the table, laughing.',
                                              lines=[dict(who='s', line='Hi.')]))
        self.assertIn('Scarlett and James talk to each other, not to the camera', text)
        self.assertNotIn('face stays toward the camera', text)

    def test_three_people_look_at_the_speaker(self):
        from freevideo_engine.agent import drama
        text = drama.prompt(self.play(), dict(cast=['s', 'j', 'w'], action='The waiter arrives at the table.',
                                              lines=[dict(who='w', line='Good evening.')]))
        self.assertIn('everyone looks at whoever is speaking', text)

    def test_one_person_quiet_shots_or_own_eye_words_are_left_alone(self):
        from freevideo_engine.agent import drama
        alone = drama.prompt(self.play(), dict(cast=['s'], action='She laughs.', lines=[dict(who='s', line='Hi.')]))
        quiet = drama.prompt(self.play(), dict(cast=['s', 'j'], action='They sit at the table.'))
        own = drama.prompt(self.play(), dict(cast=['s', 'j'], action='She looks out of the window.',
                                             lines=[dict(who='s', line='Hi.')]))
        for text in (alone, quiet, own):
            self.assertNotIn('not to the camera', text)


class FacesToCamera(unittest.TestCase):
    """Old scripts ask two people to face the camera; in a conversation that is what the eye line replaces."""

    def play(self):
        return dict(characters=dict(s=dict(name='Scarlett'), j=dict(name='James')))

    def test_faces_to_the_camera_is_turned_and_the_eye_line_still_given(self):
        from freevideo_engine.agent import drama
        text = drama.prompt(self.play(), dict(cast=['s', 'j'], framing='Medium two-shot, both facing the camera at a slight angle.',
                                              action='They sit across the table, faces to the camera, and talk.',
                                              lines=[dict(who='s', line='Hi.')]))
        self.assertNotIn('camera at a slight angle', text)
        self.assertNotIn('faces to the camera', text)
        self.assertIn('faces turned partly toward each other', text)
        self.assertIn('Scarlett and James talk to each other, not to the camera', text)

    def test_words(self):
        from freevideo_engine.agent import drama
        self.assertEqual(drama.off_camera('He looks into the camera and smiles.'), 'He looks toward the other person and smiles.')
        self.assertEqual(drama.off_camera('She faces the camera.', many=True), 'She faces the others.')
        self.assertEqual(drama.off_camera('The camera pushes in slowly.'), 'The camera pushes in slowly.')

    def test_a_lone_speaker_keeps_the_camera(self):
        from freevideo_engine.agent import drama
        text = drama.prompt(self.play(), dict(cast=['s'], action='She looks into the camera.', lines=[dict(who='s', line='Hi.')]))
        self.assertIn('looks into the camera', text)
