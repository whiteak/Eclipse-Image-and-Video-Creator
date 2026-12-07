"""Delivery extras: the ProRes master export and the .srt file saved from the export window."""
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from freevideo_engine import editor_export_options, subtitle_files

WEB = Path(__file__).resolve().parents[3] / 'web'


def project(subtitles=()):
    picture = dict(id='c1', start=0, frames=48, **{'in': 0}, length=48, source={'kind': 'import', 'id': 'grey'},
                   link=None, text='', extend=True, versions=[])
    tracks = [dict(id='v1', kind='video', clips=[picture]), dict(id='a1', kind='audio', clips=[])]
    if subtitles:
        tracks.append(dict(id='s1', kind='subtitle', clips=[dict(id=f's{n}', start=a, frames=b, text=t)
                                                             for n, (a, b, t) in enumerate(subtitles)]))
    return dict(version=1, id=None, revision=0, serial=9, fps=24, width=64, height=36, name='x', settings=None, tracks=tracks)


class Master(unittest.TestCase):
    def test_choices(self):
        master = editor_export_options.validate({'quality': 'master'}, 1344, 768, 48)
        self.assertTrue(master.master and master.outside)
        self.assertEqual((master.container, master.video_codec, master.pixel_format, master.audio_codec),
                         ('mov', 'prores_ks', 'yuv422p10le', 'pcm_s16le'))
        self.assertEqual(master.filename, 'video.mov')
        plain = editor_export_options.validate({'quality': 'high'}, 1344, 768, 48)
        self.assertFalse(plain.master or plain.outside)
        self.assertEqual((plain.video_codec, plain.container), ('libx264', 'mp4'))
        for wrong in ({'quality': 'master', 'fps': 30}, {'quality': 'master', 'audio': 'lossless'}):
            with self.assertRaises(ValueError):
                editor_export_options.validate(wrong, 1344, 768, 48)

    @unittest.skipUnless(shutil.which('ffmpeg'), 'ffmpeg makes the test clip')
    def test_render(self):
        from freevideo_engine import editor_export
        import av
        with tempfile.TemporaryDirectory() as folder:
            grey = Path(folder) / 'grey.mp4'
            subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'color=c=gray:s=64x36:r=24:d=2',
                            '-f', 'lavfi', '-i', 'sine=f=440:d=2', '-shortest', '-pix_fmt', 'yuv420p', str(grey)], check=True)
            target = Path(folder) / 'out.mov'
            editor_export.render(project(), lambda key: {'video': grey}, target, options={'quality': 'master'})
            with av.open(str(target)) as movie:
                stream = movie.streams.video[0]
                self.assertEqual((stream.codec_context.name, stream.codec_context.pix_fmt), ('prores', 'yuv422p10le'))
                self.assertEqual(sum(1 for _ in movie.decode(video=0)), 48)
            with av.open(str(target)) as movie:
                if movie.streams.audio:
                    self.assertEqual(movie.streams.audio[0].codec_context.name, 'pcm_s16le')


class Captions(unittest.TestCase):
    cues = ((0, 30, 'Hello there'), (40, 50, 'Two\r\n\r\nlines  '), (60, 12, '   '), (100, 37, 'Last one'))

    @unittest.skipUnless(shutil.which('node'), 'node is needed to read the page module')
    def test_page_matches_the_server(self):
        rec = project(self.cues)
        for span in (None, {'start': 20, 'frames': 100}):
            script = ("import {subtitleSRT} from './editor_text_model.js';"
                      f"console.log(JSON.stringify(subtitleSRT({json.dumps(rec)}, {json.dumps(span)})))")
            out = subprocess.run(['node', '--input-type=module'], input=script, cwd=WEB, capture_output=True, text=True, timeout=60)
            self.assertEqual(out.returncode, 0, out.stderr)
            page = json.loads(out.stdout)
            kwargs = {} if span is None else {'start': span['start'], 'frames': span['frames']}
            self.assertEqual(page, subtitle_files.subtitle_file(rec, 'srt', **kwargs)[1])
        whole = subtitle_files.subtitle_file(rec, 'srt')[1]
        self.assertIn('2\n00:00:01,667 --> 00:00:03,750\nTwo\nlines', whole)
        self.assertNotIn('\n4\n', whole)   # the blank cue is left out


if __name__ == '__main__':
    unittest.main()
