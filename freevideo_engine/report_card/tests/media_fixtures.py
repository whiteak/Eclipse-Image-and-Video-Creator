"""Small test inputs made with PyAV, without an external FFmpeg executable."""
import av
import numpy as np


RATE = 48000


def sine(seconds, amplitude=.125):
    return (amplitude * np.sin(2 * np.pi * 440 * np.arange(round(seconds * RATE)) / RATE)).astype(np.float32)


def _audio(writer, samples, codec):
    stream = writer.add_stream(codec, rate=RATE, layout='stereo')
    for offset in range(0, len(samples), 1024):
        chunk = samples[offset:offset + 1024]
        if codec == 'pcm_s16le':
            values = np.repeat(np.rint(chunk * 32767).astype(np.int16), 2)[None, :]
            fmt = 's16'
        else:
            values = np.stack((chunk, chunk))
            fmt = 'fltp'
        frame = av.AudioFrame.from_ndarray(values, format=fmt, layout='stereo')
        frame.sample_rate, frame.pts = RATE, offset
        for packet in stream.encode(frame):
            writer.mux(packet)
    for packet in stream.encode():
        writer.mux(packet)


def sound(path, samples):
    with av.open(str(path), mode='w') as writer:
        _audio(writer, samples, 'pcm_s16le' if path.suffix == '.wav' else 'aac')


def clip(path, colour=(128, 128, 128), seconds=2, *, tone=False):
    pixels = np.empty((36, 64, 3), np.uint8)
    pixels[:] = colour
    with av.open(str(path), mode='w') as writer:
        video = writer.add_stream('libx264', rate=24)
        video.width, video.height, video.pix_fmt = 64, 36, 'yuv420p'
        # Register both streams before the first packet writes the container header.
        if tone:
            _audio(writer, sine(seconds), 'aac')
        for index in range(round(seconds * 24)):
            frame = av.VideoFrame.from_ndarray(pixels, format='rgb24')
            frame.pts = index
            for packet in video.encode(frame):
                writer.mux(packet)
        for packet in video.encode():
            writer.mux(packet)
