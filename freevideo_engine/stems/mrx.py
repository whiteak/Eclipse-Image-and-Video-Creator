"""MRX: the track splitter cleared for videos that are sold (fork addition, 9 Dec 2026 audit).

MRX (Petermann, Wichern, Wang, Le Roux, MERL, ICASSP 2022; code and weights MIT) splits a soundtrack into dialogue,
music and effects. Eclipse used Bandit for this, whose weights are CC BY-NC: fine for trying things, not for a sold
video. MRX is the default now; Bandit stays for anyone who sets FREEVIDEO_STEMS=bandit.

The file is audiojs/mrx's ONNX export (int8 weights, 31 MB, pinned here by size and sha256). It is the network between
the STFTs and the inverse STFTs, so those are done here in numpy exactly as its card describes: magnitudes at three
resolutions (Hann windows of 1024, 2048 and 8192, hop 256, scaled by 1/sqrt(n), centred with reflect padding, 44.1 kHz),
a real mask per source and resolution, and a source is the sum over resolutions of the inverse STFT of its mask times
that resolution's spectrogram. The sound is set to -27 LUFS for the network and the parts scaled back, as upstream does.
It runs on the processor, so it never competes with a render for the graphics card.
"""
import hashlib
import logging
import os
import time
import urllib.request
from pathlib import Path

import numpy as np

from .separate import MIX_NAME, SAMPLE_RATE, SeparationError, read_audio, write_mp4, write_wav

REPO, FILE = 'audiojs/mrx', 'mrx.int8.onnx'
URL = 'https://huggingface.co/%s/resolve/main/%s' % (REPO, FILE)
BYTES = 31287081
SHA256 = 'd876c92d224f5d8cd2207d528b23369da895a6de71fb24132416fcb16f9f8424'
WEIGHTS = 'stems/' + FILE
SIZES, HOP = (1024, 2048, 8192), 256
TARGET_LUFS = -27.
CHUNK_SECONDS, FADE_SECONDS = 20., 2.
# The network's sources in its order -> Eclipse's track names (the editor's order is dialogue, music, ambience).
SOURCES = ('music', 'dialogue', 'ambience')
TRACKS = ('dialogue', 'music', 'ambience')


def present(path):
    path = Path(path)
    return path.is_file() and path.stat().st_size == BYTES


def download(path, *, progress=lambda fraction: None, cancelled=lambda: False, opener=urllib.request.urlopen):
    """Fetches the model file; kept only when its size and sha256 are the pinned ones."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_name(path.name + '.partial')
    digest, done = hashlib.sha256(), 0
    try:
        with opener(urllib.request.Request(URL, headers={'User-Agent': 'eclipse'}), timeout=60) as response, open(partial, 'wb') as out:
            while block := response.read(1 << 20):
                if cancelled():
                    raise InterruptedError('cancelled')
                out.write(block)
                digest.update(block)
                done += len(block)
                progress(min(1., done / BYTES))
        if done != BYTES or digest.hexdigest() != SHA256:
            raise OSError('the downloaded file is not the published one')
        os.replace(partial, path)
    finally:
        partial.unlink(missing_ok=True)
    return path


def _window(n):
    return (.5 - .5 * np.cos(2 * np.pi * np.arange(n) / n)).astype(np.float32)   # periodic Hann, as torch.hann_window


def stft(signal, n):
    """[samples] -> complex [n/2 + 1, frames]: centred with reflect padding, hop 256, scaled by 1/sqrt(n)."""
    padded = np.pad(signal.astype(np.float32), n // 2, mode='reflect')
    frames = 1 + (len(padded) - n) // HOP
    index = np.arange(n)[None, :] + HOP * np.arange(frames)[:, None]
    return (np.fft.rfft(padded[index] * _window(n), axis=1) / np.sqrt(n)).T.astype(np.complex64)


def istft(spectrum, n, length):
    """The inverse of stft(): overlap-add with the window, divided by the summed squared window."""
    frames = spectrum.shape[1]
    window = _window(n)
    pieces = np.fft.irfft(spectrum.T * np.sqrt(n), n=n, axis=1).astype(np.float32) * window
    total = n + HOP * (frames - 1)
    out, weight = np.zeros(total, np.float32), np.zeros(total, np.float32)
    square = window * window
    for frame in range(frames):
        start = frame * HOP
        out[start:start + n] += pieces[frame]
        weight[start:start + n] += square
    out, weight = out[n // 2:], weight[n // 2:]
    out = out[:length] / np.maximum(weight[:length], 1e-8)
    return np.pad(out, (0, max(0, length - len(out))))


def _minimum(length):
    """The shortest piece the largest window can be reflect-padded around."""
    return max(length, max(SIZES) // 2 + 1)


def split_piece(run, piece):
    """One piece [channels, samples] -> {track: [channels, samples]}; `run` is the network on three magnitudes."""
    length = piece.shape[1]
    padded = np.pad(piece, ((0, 0), (0, _minimum(length) - length)))
    spectra = {n: np.stack([stft(channel, n) for channel in padded]) for n in SIZES}
    masks = run({'mag_%d' % n: np.abs(spectra[n]).astype(np.float32) for n in SIZES})
    out = {track: np.zeros_like(padded, dtype=np.float32) for track in TRACKS}
    for n in SIZES:
        mask = masks['mask_%d' % n]
        for source, track in enumerate(SOURCES):
            for channel in range(padded.shape[0]):
                out[track][channel] += istft(mask[channel, source] * spectra[n][channel], n, padded.shape[1])
    return {track: value[:, :length] for track, value in out.items()}


def split(run, audio, *, progress=lambda fraction: None, cancelled=lambda: False):
    """Stereo 44.1 kHz [2, samples] -> {dialogue, music, ambience}, each the input's exact length. Long sound goes
    through in 20 s pieces that overlap by 2 s and are cross-faded, so memory does not grow with the length."""
    from ..audio_loudness import integrated
    audio = np.asarray(audio, np.float32)
    length = audio.shape[1]
    out = {track: np.zeros_like(audio) for track in TRACKS}
    if not length:
        return out
    loud = integrated(audio, SAMPLE_RATE)
    gain = float(np.clip(10 ** ((TARGET_LUFS - loud) / 20), .05, 20.)) if np.isfinite(loud) else 1.
    size, fade = round(CHUNK_SECONDS * SAMPLE_RATE), round(FADE_SECONDS * SAMPLE_RATE)
    step = size - fade
    starts = list(range(0, max(1, length - fade), step))
    for number, start in enumerate(starts):
        if cancelled():
            raise InterruptedError('cancelled')
        piece = audio[:, start:start + size] * gain
        made = split_piece(run, piece)
        ramp = np.ones(piece.shape[1], np.float32)
        if start:
            ramp[:fade] = np.linspace(0, 1, fade, dtype=np.float32)[:len(ramp[:fade])]
        if start + size < length:
            ramp[-fade:] = np.linspace(1, 0, fade, dtype=np.float32)
        for track in TRACKS:
            out[track][:, start:start + piece.shape[1]] += made[track] * ramp / gain
        progress((number + 1) / len(starts))
    return out


def session(model):
    """The network as `run(magnitudes) -> masks`, on the processor."""
    import onnxruntime
    options = onnxruntime.SessionOptions()
    options.log_severity_level = 3
    network = onnxruntime.InferenceSession(str(model), options, providers=['CPUExecutionProvider'])
    names = [value.name for value in network.get_outputs()]
    return lambda magnitudes: dict(zip(names, network.run(names, magnitudes)))


def separate_file(source, out_dir, model, *, progress=lambda fraction: None, run=None):
    """The same files Bandit's separate_file writes: <out_dir>/dialogue, music and ambience as .wav and .mp4, plus the
    original mix as mix.wav; returns ({track: wav path}, the log numbers)."""
    began = time.monotonic()
    if run is None:
        if not present(model):
            raise FileNotFoundError(str(model))
        run = session(model)
    audio, seconds = read_audio(source)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    stems = split(run, audio, progress=progress)
    write_wav(out_dir / MIX_NAME, audio)
    paths = {}
    for track in TRACKS:
        paths[track] = out_dir / (track + '.wav')
        write_wav(paths[track], stems[track])
        write_mp4(paths[track].with_suffix('.mp4'), stems[track])
    numbers = {'seconds': round(seconds, 3), 'elapsed': round(time.monotonic() - began, 2), 'peak_gib': None}
    logging.info('[Eclipse] Separated %.1f s of sound with MRX in %.1f s', seconds, numbers['elapsed'])
    return paths, numbers


__all__ = ['SeparationError', 'separate_file', 'split', 'present', 'download', 'WEIGHTS']
