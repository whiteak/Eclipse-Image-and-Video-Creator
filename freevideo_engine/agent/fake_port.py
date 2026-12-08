"""CPU-only media fixtures behind the agent's ComfyUI port."""
import asyncio
from datetime import date
from fractions import Fraction
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from . import media, schema, spec as specs
from .comfy import ComfyPort
from .. import chain_plan, chain_store
from ..chain_runner import ChainRunner
from ..geometry import geometry


def _size(width, height):
    # A fixed cap per requested canvas, independent of the shot or its duration.
    scale = min(1, 854 / max(width, height), (854 * 480 / (width * height)) ** .5)
    return tuple(max(2, int(side * scale) // 2 * 2) for side in (width, height))


def _colour(label):
    return tuple(48 + value % 144 for value in sha256(label.encode()).digest()[:3])


def _write_take(path, shot, width, height, fps, frames):
    import av
    import numpy as np
    from PIL import Image, ImageDraw, ImageFont

    rate = 48000
    with av.open(str(path), mode='w') as writer:
        video = writer.add_stream('libx264', rate=fps)
        video.width, video.height, video.pix_fmt = width, height, 'yuv420p'
        video.codec_context.thread_count = 2
        video.options = {'preset': 'ultrafast', 'tune': 'zerolatency'}
        audio = writer.add_stream('aac', rate=rate, layout='stereo')
        base = av.VideoFrame.from_image(Image.new('RGB', (width, height), _colour(shot))).reformat(
            format='yuv420p')
        # Only the text patch changes. Reuse the colour planes instead of converting an RGB image every frame.
        y, u, v = base.planes
        luma = np.frombuffer(bytearray(y), dtype=np.uint8).reshape(height, y.line_size)
        chroma = bytes(u), bytes(v)
        patch_width, patch_height = min(420, width), min(27, height)
        font = ImageFont.load_default()
        silence = np.zeros((2, 1024), dtype=np.float32)
        cursor = 0
        for index in range(frames):
            patch = Image.new('L', (patch_width, patch_height), int(luma[-1, 0]))
            ImageDraw.Draw(patch).text((8, 8), f'Test take: {shot} · {index + 1}', font=font,
                                       fill=235, stroke_width=1, stroke_fill=16)
            luma[:patch_height, :patch_width] = patch
            frame = av.VideoFrame(width, height, 'yuv420p')
            for plane, pixels in zip(frame.planes, (luma, *chroma)):
                plane.update(pixels)
            for packet in video.encode(frame):
                writer.mux(packet)
            target = round((index + 1) * rate / fps)
            while cursor < target:
                size = min(1024, round(frames * rate / fps) - cursor)
                sample = av.AudioFrame.from_ndarray(np.ascontiguousarray(silence[:, :size]), format='fltp',
                                                   layout='stereo')
                sample.sample_rate, sample.pts, sample.time_base = rate, cursor, Fraction(1, rate)
                for packet in audio.encode(sample):
                    writer.mux(packet)
                cursor += size
        for stream in (video, audio):
            for packet in stream.encode():
                writer.mux(packet)


def _json(path, value):
    path.write_text(json.dumps(value), encoding='utf-8')


class _ChainHost:
    """Use the real chain planner and runner, with no ComfyUI submissions."""
    fake = True

    def __init__(self, port):
        self.port = port

    @staticmethod
    def inputs(block):
        return {key: block[key] for key in ('frames', 'seed', 'text')}

    def submit(self, prompt_id, graph, extra):
        self.port._render(prompt_id, graph, extra)

    def status(self, prompt_id):
        history = self.port.history(prompt_id)
        if history is None:
            return dict(state='missing')
        if history['status']['status_str'] == 'success':
            output = next(iter(history['outputs'].values()))['freevideo_summary'][0]['video']
            return dict(state='success', output=output)
        return dict(state='error', error=history['status']['messages'][0][1]['exception_message'])

    def cancel(self, prompt_id, node):
        return self.port.cancel(prompt_id, node)

    def work_exists(self, relative):
        return self.port.output_path(relative).is_file()

    def join(self, record, cancelled):
        blocks = chain_store.leading_blocks(record)
        plan = record.get('plan')
        remaining = plan['frames'] if plan and len(blocks) == len(record['blocks']) else None
        clips = []
        for block in blocks:
            path = self.port.output_path(block['output'])
            # Continued parts spend their opening frames on the preceding take.
            start = chain_plan.OVERLAP if block['after'] else 0
            frames = block['inputs']['frames'] - start
            if remaining is not None:
                frames = min(remaining, frames)
                remaining -= frames
            if frames > 0:
                clips.append(dict(path=path, start=Fraction(start, media.FPS),
                                  end=Fraction(start + frames, media.FPS)))
        relative, path = self.port._destination()
        made = self.port.assemble(clips, path, cancelled=cancelled)
        self.port._save_report(path, {key: made[key] for key in ('width', 'height', 'seconds', 'frames')} | {'fps': media.FPS},
                               record['snapshot']['extra_data'])
        return relative


class FakePort(ComfyPort):
    """Replace model calls, keeping real paths, library validation and media tools.

    With a server, use ComfyUI's input/output directories so the normal file views work.
    Standalone tests may supply a root or let this port own a temporary directory.
    """
    def __init__(self, server=None, *, root=None, fail=None):
        self._temporary = None
        if root is None and server is not None:
            super().__init__(server)
            self._input, self._output = super().input_root, super().output_root
        else:
            if root is None:
                self._temporary = TemporaryDirectory(prefix='eclipse-test-takes-')
                root = self._temporary.name
            root = Path(root).resolve()
            self._input, self._output = root / 'input', root / 'output'
        # Do not hand any model requests or GPU scheduling to the running server.
        self.server = None
        self._input.mkdir(parents=True, exist_ok=True)
        self._output.mkdir(parents=True, exist_ok=True)
        self._history, self._runs, self._images = {}, {}, {}
        self._fail = dict(fail or {})
        self._runner = ChainRunner(self.output_root / 'FreeVideo' / '.agent' / 'test-take-chains',
                                   _ChainHost(self), poll=.05)
        if server is not None and getattr(server, 'app', None) is not None:
            async def cleanup(_app):
                await asyncio.to_thread(self.close)
            server.app.on_cleanup.append(cleanup)

    def close(self):
        self._runner.close()
        if self._temporary is not None:
            self._temporary.cleanup()

    @property
    def input_root(self):
        return self._input

    @property
    def output_root(self):
        return self._output

    def check(self, spec):
        if spec.get('loras'):
            raise specs.SpecError([schema.diagnostic('/loras', 'no LoRAs in test-take mode', spec['loras'])])
        return super().check(spec)

    def chain_runner(self):
        return self._runner

    def snapshot(self):
        return [], []

    def history(self, prompt_id):
        return self._history.get(prompt_id)

    def progress(self, node, prompt_id=None):
        return None

    def run_output(self, node):
        return self._runs.get(node)

    def cancel(self, prompt_id, node):
        return False  # A published fixture has already finished.

    async def submit(self, graph, extra):
        prompt_id = str(uuid4())
        await asyncio.to_thread(self._render, prompt_id, graph, extra)
        return prompt_id

    def _destination(self):
        relative = f'FreeVideo/{date.today().isoformat()}/{uuid4().hex}/video.mp4'
        return relative, self.output_path(relative, create=True)

    @staticmethod
    def _save_report(path, shape, extra):
        _json(path.with_suffix('.request.json'), dict(success=True, geometry=shape, test_take=True))
        _json(path.with_name('workflow.json'), extra.get('extra_pnginfo') or {})

    def _render(self, prompt_id, graph, extra):
        node, request = next((node, row['inputs']) for node, row in graph.items()
                             if row['class_type'] == 'FreeVideoGenerate')
        label = (extra.get('extra_pnginfo', {}).get('freevideo_agent') or {}).get('label') or node
        # Productions already identifies the shot in the agent label: "Title · shot".
        shot = label.rsplit(' · ', 1)[-1]
        relative, path = self._destination()
        self._runs[node] = path
        failure = self._fail.pop(shot, None)
        if failure is not None:
            message = 'Test take ran out of memory' if failure == 'out_of_memory' else 'Test take failed'
            if failure == 'out_of_memory':
                _json(path.with_suffix('.engine.json'), dict(failure=dict(kind='gpu_oom')))
            self._history[prompt_id] = dict(outputs={}, status=dict(status_str='error', completed=False,
                messages=[['execution_error', dict(node_id=node, exception_message=message)]]))
            return
        width, height = _size(request['width'], request['height'])
        fps = request.get('fps', media.FPS)
        frames = request.get('frames')
        if frames is None:
            frames = geometry(seconds=request['seconds'])['frames']
        shape = dict(width=width, height=height, fps=fps, frames=frames, seconds=frames / fps)
        _write_take(path, shot, width, height, fps, frames)
        self._save_report(path, shape, extra)
        self._history[prompt_id] = dict(status=dict(status_str='success', completed=True, messages=[]),
            outputs={node: {'freevideo_summary': [self.output_summary(relative)]}})

    def _image(self):
        return None

    def image_ready(self):
        return True

    def image_start(self, action, value):
        from PIL import Image
        key = uuid4().hex
        relative = f'FreeVideo/test-pictures/{key}.png'
        Image.new('RGB', _size(value.get('width', 768), value.get('height', 480)),
                  _colour(value.get('prompt') or value.get('scene') or action)).save(
                      self.input_path(relative, create=True))
        self._images[key] = dict(phase='complete', file=relative, seed=value.get('seed'))
        return key

    def image_status(self, key):
        try:
            return self._images[key]
        except KeyError:
            raise ValueError('Unknown test picture') from None

    def image_cancel(self, key):
        pass  # A published fixture has already finished.

    def voice_window(self, path, seconds):
        return None

    def face_pass(self, identity):
        return None
