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


if __name__ == '__main__':
    unittest.main()
