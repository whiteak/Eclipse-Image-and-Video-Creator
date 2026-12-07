"""Clearer voice and less background noise for one sound clip's media.

The whole file is cleaned once into a new sound file the timeline uses in place of the original, so the
page's preview and the export hear exactly the same thing. Plain numpy, no model and no graphics card:

* Less noise: a spectral gate. The noise floor of each frequency is the quiet tenth of the file; sound near
  that floor is turned down (at most 24 dB at full strength), smoothed over time and frequency so it does not
  "twinkle".
* Clearer voice: rumble below 80 Hz removed, a little less boom around 300 Hz, more presence around 3 kHz and
  a touch of air, then gentle levelling so quiet words come up. The words stay as loud as they were.

The result keeps the original's length to the sample, so the clip's range and every edit stay put.
"""
import hashlib
import os
from pathlib import Path

import numpy as np

FOLDER = 'FreeVideo/cleaned-voice'
SIZE, HOP = 2048, 512
STEP = .05
MOST_SECONDS = 60 * 60


def amounts(clarity, denoise):
    """Both strengths as multiples of 0.05 in 0..1; at least one above zero."""
    result = []
    for value in (clarity, denoise):
        if type(value) not in (int, float) or not 0 <= value <= 1:
            raise ValueError('Invalid voice clean-up')
        result.append(round(round(value / STEP) * STEP, 2))
    if not any(result):
        raise ValueError('Invalid voice clean-up')
    return tuple(result)


def _window():
    return (.5 - .5 * np.cos(2 * np.pi * np.arange(SIZE) / SIZE)).astype(np.float32)   # periodic Hann


def _frames(signal, first, count):
    """count analysis frames from frame `first` of a padded mono or [channels, samples] signal."""
    start = first * HOP
    part = signal[..., start:start + (count - 1) * HOP + SIZE]
    shape = part.shape[:-1] + (count, SIZE)
    strides = part.strides[:-1] + (part.strides[-1] * HOP, part.strides[-1])
    return np.lib.stride_tricks.as_strided(part, shape, strides, writeable=False)


def eq_curve(frequencies, clarity):
    """Gain (linear) per frequency for the clarity amount."""
    f = np.maximum(frequencies, 1.)
    db = np.zeros_like(f)
    db += np.where(f < 80, np.maximum(-36., 60 * np.log10(f / 80)), 0.)      # 18 dB per octave below 80 Hz
    db += -3. * np.exp(-.5 * (np.log2(f / 300) / .6) ** 2)
    db += 5. * np.exp(-.5 * (np.log2(f / 3000) / .7) ** 2)
    db += 2. / (1 + np.exp(-(f - 9000) / 1200))
    return 10 ** (clarity * db / 20)


def _level(audio, rate, clarity):
    """Gentle levelling: the loudest words are turned down (1.5:1 at full strength, 10 ms windows)."""
    if clarity <= 0:
        return audio
    window = max(1, int(rate * .01))
    mono = audio.mean(axis=0)
    count = -(-mono.size // window)
    padded = np.zeros(count * window, np.float32)
    padded[:mono.size] = mono
    power = (padded.reshape(count, window) ** 2).mean(axis=1)
    loud = 10 * np.log10(power + 1e-12)
    heard = loud[loud > -60]
    if heard.size < 4:
        return audio
    threshold = np.percentile(heard, 70)               # only the loudest words are evened out
    ratio = 1 + .5 * clarity
    over = np.maximum(loud - threshold, 0)
    reduce = over - over / ratio                       # dB taken off
    # Fast to turn down (about 10 ms), slow to let go (about 150 ms).
    smooth, value = np.empty_like(reduce), 0.
    for index, wanted in enumerate(reduce):
        value = wanted if wanted > value else value + (wanted - value) * .065
        smooth[index] = value
    gain = 10 ** (-smooth / 20)
    centres = (np.arange(count) + .5) * window
    per_sample = np.interp(np.arange(mono.size), centres, gain).astype(np.float32)
    return audio * per_sample


def _loudness(audio, rate):
    """RMS of the louder half of 50 ms windows: the words, not the pauses."""
    window = max(1, int(rate * .05))
    mono = audio.mean(axis=0)
    count = mono.size // window
    if count < 2:
        return float(np.sqrt(np.mean(mono ** 2) + 1e-12))
    power = (mono[:count * window].reshape(count, window) ** 2).mean(axis=1)
    return float(np.sqrt(np.mean(power[power >= np.median(power)]) + 1e-12))


def clean_audio(audio, rate, clarity, denoise):
    """float32 [channels, samples] in, the same shape out."""
    audio = np.asarray(audio, np.float32)
    channels, length = audio.shape
    if length == 0:
        return audio.copy()
    pad = SIZE
    padded = np.pad(audio, ((0, 0), (pad, pad + SIZE)))
    total = (padded.shape[1] - SIZE) // HOP + 1
    window = _window()
    bins = SIZE // 2 + 1
    frequencies = np.fft.rfftfreq(SIZE, 1 / rate)
    eq = eq_curve(frequencies, clarity).astype(np.float32)
    block = 1024
    noise = None
    if denoise > 0:
        mono = padded.mean(axis=0)
        samples = []
        for first in range(0, total, block):
            count = min(block, total - first)
            magnitude = np.abs(np.fft.rfft(_frames(mono, first, count) * window, axis=-1))
            samples.append(magnitude[::2].astype(np.float32))
        magnitudes = np.concatenate(samples)
        heard = magnitudes[magnitudes.sum(axis=1) > 0]
        if heard.shape[0] >= 8:
            # The quietest fifth of the file is taken as the noise: its average level per frequency.
            energy = (heard ** 2).sum(axis=1)
            quiet = heard[energy <= np.percentile(energy, 20)]
            noise = quiet.mean(axis=0).astype(np.float32)
    floor = 10 ** (-24 * denoise / 20)
    over = 1 + denoise
    out = np.zeros_like(padded)
    weight = np.zeros(padded.shape[1], np.float32)
    held = np.ones(bins, np.float32)
    for first in range(0, total, block):
        count = min(block, total - first)
        spectra = np.fft.rfft(_frames(padded, first, count) * window, axis=-1)   # [channels, count, bins]
        gain = np.broadcast_to(eq, (count, bins)).copy()
        if noise is not None:
            magnitude = np.abs(spectra).mean(axis=0)
            ratio = (noise * over) / np.maximum(magnitude, 1e-9)
            mask = np.sqrt(np.clip(1 - ratio ** 2, 0, 1))
            # Smoothed across neighbouring frequencies, then quick to open and slower to close over time.
            mask = np.apply_along_axis(lambda row: np.convolve(row, np.ones(5) / 5, mode='same'), 1, mask)
            for index in range(count):
                row = mask[index]
                held = np.where(row > held, row, held + (row - held) * .35)
                mask[index] = held
            gain *= np.maximum(mask, floor)
        pieces = np.fft.irfft(spectra * gain, n=SIZE, axis=-1).astype(np.float32)
        for index in range(count):
            start = (first + index) * HOP
            out[:, start:start + SIZE] += pieces[:, index] * window
            weight[start:start + SIZE] += window ** 2
    out = out[:, pad:pad + length] / np.maximum(weight[pad:pad + length], 1e-6)
    out = _level(out, rate, clarity)
    if clarity > 0:
        out *= _loudness(audio, rate) / max(_loudness(out, rate), 1e-9)   # the words stay as loud as they were
    peak = float(np.max(np.abs(out))) if out.size else 0.
    if peak > .98:
        out *= .98 / peak
    return out.astype(np.float32)


def clean_file(source, target, clarity, denoise):
    from .stems.separate import SAMPLE_RATE, read_audio, write_mp4
    audio, seconds = read_audio(source)
    if seconds > MOST_SECONDS:
        raise ValueError('Sound is too long to clean')
    Path(target).parent.mkdir(parents=True, exist_ok=True)
    write_mp4(target, clean_audio(audio, SAMPLE_RATE, clarity, denoise))


def clean(root, key, clarity, denoise, resolve=None):
    """Clean the sound of source `key` once -> 'generated:<path>' of the cleaned file (made again only when the
    original file changed)."""
    from . import editor_export
    clarity, denoise = amounts(clarity, denoise)
    if not isinstance(key, str) or ':' not in key or key.split(':', 1)[0] not in ('work', 'generated', 'import'):
        raise ValueError('Invalid source')
    found = (resolve or editor_export.resolve_source)(key)
    source = found.get('audio') if isinstance(found, dict) else None
    if source is None:
        raise ValueError('This part has no sound')
    stat = os.stat(source)
    name = hashlib.sha256(f'{key}|{stat.st_size}|{stat.st_mtime_ns}|{clarity}|{denoise}'.encode()).hexdigest()[:16]
    relative = f'{FOLDER}/{name}.mp4'
    target = Path(root) / relative
    if not target.is_file():
        clean_file(source, target, clarity, denoise)
    return 'generated:' + relative
