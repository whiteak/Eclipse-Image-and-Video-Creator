import re
import tempfile
import unittest
from pathlib import Path

from freevideo_engine.agent import drama
from freevideo_engine.report_card import speech

LINE = ("Hi, it's really good to see you. I've been looking forward to this all week, so let's make tonight one to "
        "remember.")
TEXT = ('integrated_multimodal_description: [Shot 1] A close-up of James in a warm lounge, looking at the camera as he '
        'says warmly and clearly <d>[English] %s</d> and smiles.\n\noverall_soundscape: soft room tone.' % LINE)
RESOLVED = dict(references=['card.png'], subjects=[dict(name='James', pictures=['card.png'], audio=1)])


class Summary(unittest.TestCase):
    def test_the_summary_leaves_the_spoken_line_out(self):
        prompt = drama.ref2va(TEXT, RESOLVED)
        summary = prompt.split('\n\n', 1)[0]
        self.assertNotIn('<d>', summary)
        self.assertNotIn('good to see you', summary)
        self.assertEqual(prompt.count('<d>'), prompt.count('</d>'))
        self.assertEqual(prompt.count('good to see you'), 1)

    def test_the_line_check_reads_exactly_the_line(self):
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, 'prompt.txt').write_text(drama.ref2va(TEXT, RESOLVED), encoding='utf-8')
            self.assertEqual(speech.spoken_lines(Path(folder)), [LINE])


class NewVoice(unittest.TestCase):
    def test_card_voice_false_keeps_the_pictures_but_not_the_old_voice(self):
        card = {'id': 'c0123456789ab', 'revision': 1, 'name': 'James', 'description': 'A man.',
                'images': [{'label': 'face', 'media': {'file': 'face.png'}}],
                'voice': {'clip': {'file': 'old.wav'}, 'start': 0, 'end': 8}}
        shot = {'action': 'James speaks.', 'lines': [{'who': 'james', 'line': 'Hi.'}]}
        play = {'characters': {'james': {'name': 'James', 'card': 'c0123456789ab'}}}
        self.assertTrue(drama.cast_references(play, shot, {'c0123456789ab': card})['people'][0]['voice'])
        play['characters']['james']['card_voice'] = False
        drama.check(dict(play, title='Voice', shots=[dict(shot, id='voice', seconds=8)]))
        found = drama.cast_references(play, shot, {'c0123456789ab': card})
        self.assertFalse(found['people'][0]['voice'])
        self.assertTrue(found['references'])
        self.assertNotIn({'file': 'old.wav'}, found['references'])

    def test_someone_with_no_line_in_the_shot_carries_no_voice_clip(self):
        card = {'id': 'c0123456789ab', 'revision': 1, 'name': 'James', 'description': 'A man.',
                'images': [{'label': 'face', 'media': {'file': 'face.png'}}],
                'voice': {'clip': {'file': 'old.wav'}, 'start': 0, 'end': 8}}
        play = {'characters': {'james': {'name': 'James', 'card': 'c0123456789ab'}}}
        found = drama.cast_references(play, {'action': 'James checks his phone.'}, {'c0123456789ab': card})
        self.assertFalse(found['people'][0]['voice'])
        self.assertEqual((found['voice_omitted'], found['cast_reference']), ([], 'cards'))   # not a voice that did not fit
        self.assertTrue(found['references'])


class CardStill(unittest.TestCase):
    def test_a_carded_film_shot_reads_as_a_film_shot_so_no_card_still_opens_it(self):
        from freevideo_engine.lora_studio.cast_loras import film
        prompt = 'subject_definitions: <Subject 1> is James.\n\n' + drama.ref2va(TEXT, RESOLVED)
        self.assertTrue(film(prompt))
        self.assertTrue(film(TEXT))
        self.assertTrue(film('jmsclnt man, ' + prompt))   # trigger words go in front before the recipe runs
        self.assertFalse(film('subject_definitions: <Subject 1> is James.\n\nHe talks to the camera.'))


class CameraBrief(unittest.TestCase):
    def test_framing_and_camera_words_become_a_crew_brief(self):
        self.assertIn('85mm', drama.camera_brief('medium close-up, chest up', ''))
        self.assertIn('mid-chest', drama.camera_brief('medium close-up, chest up', ''))
        self.assertIn('just below the shoulders', drama.camera_brief('close-up, head and shoulders', ''))
        self.assertIn('50mm', drama.camera_brief('medium shot, waist up', ''))
        self.assertIn('knees', drama.camera_brief('medium full shot, knees up', ''))
        self.assertIn('locked off', drama.camera_brief('', 'Still camera'))
        self.assertIn('never pulls back', drama.camera_brief('', 'Slow push in'))
        self.assertIn('backward', drama.camera_brief('', 'Slow track backwards in front of her'))
        self.assertEqual(drama.camera_brief('', ''), '')
        play = {'title': 'T', 'characters': {'a': {'name': 'Ava', 'look': 'x'}},
                'shots': [{'id': 's', 'seconds': 6, 'framing': 'close-up', 'camera': 'Still camera', 'action': 'Ava waits.'}]}
        prompt = drama.prompt(play, play['shots'][0])
        self.assertLess(prompt.index('85mm'), prompt.index('Ava waits'))   # said up front, before the action


class CameraLook(unittest.TestCase):
    def play(self, **extra):
        return dict({'title': 'T', 'characters': {'a': {'name': 'Ava', 'look': 'x'}},
                     'shots': [{'id': 's', 'seconds': 6, 'framing': 'close-up', 'camera': 'Still camera', 'action': 'Ava waits.'}]}, **extra)

    def test_live_action_gets_the_digital_cinema_look_when_asked(self):
        play = self.play(style='Live-action commercial', camera_look='digital')
        prompt = drama.prompt(play, play['shots'][0])
        self.assertIn('large-sensor digital cinema camera', prompt)
        self.assertIn('no film grain', prompt)
        self.assertLess(prompt.index('digital cinema'), prompt.index('Ava waits'))
        self.assertIn('85mm', prompt)
        self.assertNotIn('depth of field', prompt)   # no look of its own in the lens brief

    def test_off_custom_animated_and_accent(self):
        self.assertEqual(drama.camera_look({'camera_look': 'off'}), '')
        self.assertEqual(drama.camera_look({'camera_look': 'Shot on 16mm film.'}), 'Shot on 16mm film.')
        self.assertEqual(drama.camera_look({'style': '2D cartoon, bright'}), '')
        self.assertEqual(drama.camera_look({'style': 'Live-action'}), '')   # off unless the script asks
        text = drama.camera_look({'camera_look': 'digital', 'accent': 'a slim strip of soft pink LED light'})
        self.assertIn('digital cinema', text)
        self.assertIn('Colour accent: a slim strip of soft pink LED light', text)
        drama.check(self.play(camera_look='digital', accent='a slim strip of soft pink LED light'))

    def test_night_keeps_its_dark(self):
        self.assertIn('It is night', drama.camera_look({'camera_look': 'digital'}, {'continuity': {'set': 'A dark office at night'}}))
        self.assertNotIn('It is night', drama.camera_look({}, {'set': 'A sunny kitchen'}))
        self.assertNotIn('It is night', drama.camera_look({'camera_look': 'off'}, {'set': 'night'}))
        self.assertIn('no wider', drama.camera_brief('medium close-up, chest up', ''))

    def test_medium_close_up_holds_chest_up_not_waist_up(self):
        play = self.play()
        play['shots'][0]['framing'] = 'medium close-up, chest up'
        prompt = drama.prompt(play, play['shots'][0])
        self.assertIn('stays chest-up', prompt)
        self.assertNotIn('stays waist-up', prompt)

    def test_cuts_say_the_look_once(self):
        play = self.play(camera_look='digital')
        play['shots'][0]['cuts'] = [{'at': 0, 'framing': 'close-up', 'action': 'Ava waits.'},
                                    {'at': 3, 'framing': 'wide shot', 'action': 'Ava leaves.'}]
        self.assertEqual(drama.prompt(play, play['shots'][0]).count('digital cinema camera'), 1)


if __name__ == '__main__':
    unittest.main()
