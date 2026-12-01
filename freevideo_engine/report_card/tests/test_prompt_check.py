import unittest

from freevideo_engine.prompt_check import check


def kinds(text):
    return [f['kind'] for f in check(text)]


class PromptCheckTest(unittest.TestCase):
    def test_finds_each_kind(self):
        found = kinds('Static camera, close-up. She walks across the room with no watch, pours champagne and says '
                      '"Welcome to 7 Sins Entertainment." Wide shot of the hall.')
        for kind in ('negative', 'digits', 'physics', 'framing'):
            self.assertIn(kind, found)

    def test_quiet_on_a_clean_prompt(self):
        self.assertEqual(kinds('Medium shot. She stands by the window at night and smiles. The camera pushes in slowly. '
                               'No zoom, no orbit. She is not rushed. She says "No, never again."'), [])


if __name__ == '__main__':
    unittest.main()


class UnscriptedSpeech(unittest.TestCase):
    def test_talking_in_a_quiet_shot_is_a_problem(self):
        from freevideo_engine.report_card import take_qa_part
        problems, _ = take_qa_part({'flags': [dict(check='speech', t=0, text='Someone talks in a shot with no lines: "ling round".')]})
        self.assertTrue(problems and problems[0].startswith('Someone talks'))


class FilmLines(unittest.TestCase):
    def test_dialogue_tags_are_read_as_lines(self):
        import tempfile
        from pathlib import Path
        from freevideo_engine.report_card.speech import spoken_lines
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / 'prompt.txt').write_text('She says clearly: <d>[English] Welcome to Seven Sins.</d> No subtitles.\n\n'
                                                     'overall_soundscape: Soft music', encoding='utf-8')
            self.assertEqual(spoken_lines(Path(folder)), ['Welcome to Seven Sins.'])
