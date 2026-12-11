"""Does each character keep one voice (11 Dec 2026)? Film dialogue is the video model's own sound, made take by take, so
a character's voice can change from shot to shot. Each heard line of a named speaker (lips.line_times) is turned into a
speaker vector with the dubbing pack's voice model (voice.speakers.embedder, CPU) and compared with the card's voice clip,
and across a film with the character's first kept shot. Advice only, never a reason to reshoot: the mark is a first
guess that needs Jason's ears on real takes. Without the voice model nothing is checked and nothing is downloaded."""
import hashlib
from pathlib import Path

import numpy as np

VOICE_MATCH = .8     # = voice.speakers.SAME, measured on dubbing lines; still to be set from Jason's listening
RATE = 16000
_EMBED = {}


def embed_function():
    """The speaker-vector function, loaded once per process; None when the dubbing pack's model is not installed."""
    if 'f' not in _EMBED:
        from ..voice.speakers import embedder
        _EMBED['f'] = embedder()
    return _EMBED['f']


def _unit(vector):
    vector = np.asarray(vector, dtype=np.float64).flatten()
    return vector / (np.linalg.norm(vector) or 1.)


def line_voices(audio, spans, embed):
    """{name: [vector]} from the take's 16 kHz mono sound and [(name, start, end)] line spans (each cut to its own span,
    so the other speaker is not in it); lines shorter than voice.speakers.SHORTEST are left out."""
    from ..voice.speakers import SHORTEST
    found = {}
    for name, start, end in spans:
        if end - start < SHORTEST:
            continue
        piece = audio[int(start * RATE):int(end * RATE)]
        if piece.size >= SHORTEST * RATE:
            found.setdefault(name, []).append(_unit(embed(piece)))
    return found


def card_vector(clip, embed, cache):
    """The voice vector of a card's voice clip (a WAV in the input folder), worked out once and kept in `cache` by the
    clip's content, so every take using the card reads it back."""
    path = Path(clip)
    key = hashlib.sha256(path.read_bytes()).hexdigest()[:20]
    saved = Path(cache) / ('%s.npy' % key)
    try:
        return np.load(saved)
    except (OSError, ValueError):
        pass
    from ..subtitle_ears import decode_mono
    vector = _unit(embed(decode_mono(path)))
    saved.parent.mkdir(parents=True, exist_ok=True)
    np.save(saved, vector)
    return vector


def mean_vectors(voices):
    return {name: _unit(np.mean(vectors, axis=0)) for name, vectors in voices.items() if vectors}


def take_flags(voices, cards, first_starts=None):
    """Advice flags for speakers whose voice is far from their card's clip; `cards` {name: vector}."""
    means, flags = mean_vectors(voices), []
    likeness = {(a, b): float(means[a] @ cards[b]) for a in means for b in cards}
    for name, mean in means.items():
        if name not in cards:
            continue
        own = likeness[(name, name)]
        if own >= VOICE_MATCH:
            continue
        other = next((b for b in cards if b != name and b in means and likeness[(name, b)] > own
                      and likeness[(b, name)] > likeness.get((b, b), 1.)), None)
        text = ("%s's voice doesn't sound like %s's card voice clip (%.2f)." % (name, name, own) if other is None else
                "%s's and %s's voices may be swapped: each sounds more like the other's card voice clip." % (name, other))
        if other is not None and any(name in f['text'] and other in f['text'] for f in flags):
            continue
        flags.append(dict(check='voice', advice=True, t=round((first_starts or {}).get(name, 0.), 2), text=text))
    return flags


def film_lines(shots, cards):
    """Across a film: shots: [(label, {name: vector})] in film order; cards {name: vector}. A character with no card voice
    is compared with their first shot. Returns plain lines naming each shot that sounds different."""
    reference, lines = dict(cards), []
    first = {}
    for label, voices in shots:
        for name, vector in voices.items():
            vector = _unit(vector)
            if name not in reference:
                reference[name], first[name] = vector, label
                continue
            score = float(vector @ reference[name])
            if score < VOICE_MATCH:
                against = ("%s's card voice clip" % name) if name in cards else first[name]
                lines.append('%s: %s sounds different from %s (%.2f).' % (label, name, against, score))
    return lines
