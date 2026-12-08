"""Run real film jobs, take selection, assembly and branding without models."""
import asyncio
import json
from pathlib import Path
import tempfile
import unittest

import av
from PIL import Image

from freevideo_engine.agent import media
from freevideo_engine.agent.fake_port import FakePort
from freevideo_engine.agent.jobs import Jobs


class OfflineFilm(unittest.IsolatedAsyncioTestCase):
    def open_jobs(self, **options):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        port = FakePort(root=folder.name, **options)
        self.addCleanup(port.close)
        jobs = Jobs(port, port.output_root / 'jobs')
        self.addCleanup(jobs.close)
        return port, jobs

    async def until(self, jobs, read, done):
        async with asyncio.timeout(15):
            while True:
                await jobs.tick()
                value = read()
                if done(value):
                    return value
                await asyncio.sleep(.03)

    async def test_two_shots_reach_a_playable_film_with_its_end_card(self):
        port, jobs = self.open_jobs()
        card = port.input_path('eclipse-brands/offline/card.png', create=True)
        Image.new('RGB', (320, 180), (235, 25, 205)).save(card)
        card.with_name('brand.json').write_text(json.dumps(dict(
            card=card.name, saturation=1, grain=0, sharpen=0,
            outro=dict(after=1, fade=.5, hold=1))), encoding='utf-8')
        films = jobs.productions
        board = films.start(dict(director='builtin', takes_per_shot=1, screenplay=dict(
            title='Offline film', aspect='16:9', megapixels=.12, brand='offline',
            shots=[dict(id='arrival', seconds=2, action='Sunlight fills the room.'),
                   dict(id='departure', seconds=2, action='The door swings shut.')])))

        view = await self.until(jobs, lambda: films.get(board['id'], compact=False),
                                lambda film: film['outputs'] and not film['outputs'][-1]['finishing'])
        self.assertEqual(view['status'], 'finished')
        output = view['outputs'][-1]
        self.assertTrue(output['finished'], films.records[board['id']].get('branded'))
        joined = port.library_video(output['library_id'])
        takes = [jobs.get(next(take['task'] for take in shot['takes'] if take['take'] == shot['chosen']))
                 for shot in view['shots']]
        self.assertEqual(len(takes), 2)
        self.assertTrue(all(take['status'] == 'succeeded' for take in takes))
        durations = [media.inspect(port.library_video(take['result']['library_id']))['seconds'] for take in takes]
        joined_seconds = media.inspect(joined)['seconds']
        self.assertAlmostEqual(joined_seconds, sum(durations), delta=.35)
        self.assertAlmostEqual(joined_seconds, 4, delta=.75)
        film = Path(output['finished'])
        self.assertTrue(film.is_file())
        with av.open(str(film)) as movie:
            stream = movie.streams.video[0]
            self.assertEqual(stream.codec_context.name, 'h264')
            self.assertTrue(movie.streams.audio)
            self.assertAlmostEqual(float(stream.duration * stream.time_base), joined_seconds + 1.5, delta=.08)
            last = None
            for last in movie.decode(stream):
                pass
            self.assertIsNotNone(last)
            r, g, b = last.to_image().getpixel((10, 10))
            self.assertGreater(min(r, b), g + 100)  # The magenta end card really reached the encoded film.

    async def test_out_of_memory_reaches_the_film_board_and_reshoot_succeeds(self):
        port, jobs = self.open_jobs(fail={'arrival': 'out_of_memory'})
        films = jobs.productions
        identity = films.start(dict(screenplay=dict(title='Retry', aspect='16:9', megapixels=.12,
            shots=[dict(id='arrival', seconds=2, action='Sunlight fills the room.')])))['id']

        def read():
            return films.get(identity, compact=False)['shots'][0]['takes']

        takes = await self.until(jobs, read, lambda rows: rows[0]['state'] == 'failed')
        self.assertEqual(takes[0]['error']['code'], 'out_of_memory')
        self.assertTrue(takes[0]['error']['retryable'])
        films.reshoot(identity, 'arrival', by='user')
        takes = await self.until(jobs, read, lambda rows: rows[-1]['state'] == 'succeeded')
        self.assertEqual([take['state'] for take in takes], ['failed', 'succeeded'])
        self.assertTrue(port.library_video(jobs.get(takes[-1]['task'])['result']['library_id']).is_file())

    async def test_multi_part_job_uses_the_real_chain_then_joins_at_planned_length(self):
        port, jobs = self.open_jobs()
        job = jobs.submit(dict(prompt='Sunlight moves across the empty room.', seconds=30,
                               aspect='16:9', megapixels=.12))[0]
        row = await self.until(jobs, lambda: jobs.get(job['id']),
                               lambda item: item['status'] in ('failed', 'succeeded'))
        self.assertEqual(row['status'], 'succeeded', row.get('error'))
        self.assertGreater(len(row['result']['blocks']), 1)
        self.assertTrue(all(block['state'] == 'done' for block in row['result']['blocks']))
        self.assertEqual(media.inspect(port.library_video(row['result']['library_id']))['frames'], 720)

    async def test_direct_submit_records_finished_history_and_a_picture_is_available(self):
        port, jobs = self.open_jobs()
        graph = {'test': dict(class_type='FreeVideoGenerate',
                              inputs=dict(width=640, height=480, fps=24, frames=144))}
        prompt = await port.submit(graph, {'extra_pnginfo': {'freevideo_agent': {'label': 'test shot'}}})
        self.assertEqual(port.prompt_state(prompt), 'missing')  # Completed, not in the queue.
        history = port.history(prompt)
        self.assertEqual(history['status']['status_str'], 'success')
        summary = history['outputs']['test']['freevideo_summary'][0]
        info = media.inspect(jobs.saved_video(summary['video']))
        self.assertEqual((info['width'], info['height'], info['fps'], info['frames']), (640, 480, 24, 144))
        self.assertEqual(info['audio']['codec'], 'aac')
        picture = port.image_status(port.image_start('generate', dict(prompt='Test storyboard', width=320, height=180)))
        self.assertEqual(picture['phase'], 'complete')
        with Image.open(port.input_path(picture['file'])) as image:
            self.assertEqual(image.size, (320, 180))
