"""Film-level continuity (plan step 1.3): several takes in film order, compared shot to shot.

- colour: skin saturation and brightness of each shot against the film's median. Saturation is measured on skin
  pixels (YCrCb skin range), not the whole frame, because noisy blacks skew a whole-frame measure;
- set and wardrobe (only when asked, it uses the graphics card): the picture reader compares the last frame of each
  shot with the first frame of the next one.
"""
import json
import time
from pathlib import Path

SAMPLES = 5            # frames per shot for the colour measure
SAT_LIMIT = .12        # skin saturation more than 12% away from the film median is flagged
LUMA_LIMIT = 18.       # 0-255 brightness further than this from the film median is flagged
MIN_SKIN = 400         # pixels of skin needed for a saturation reading


def skin_colour(frames):
    """(skin saturation 0-1 or None, mean brightness 0-255) over RGB uint8 frames."""
    import numpy as np
    sats, lumas = [], []
    for rgb in frames:
        rgb = rgb.astype(np.float32)
        r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
        y = .299 * r + .587 * g + .114 * b
        cr, cb = (r - y) * .713 + 128, (b - y) * .564 + 128
        skin = (cr > 133) & (cr < 173) & (cb > 77) & (cb < 127) & (y > 40)
        lumas.append(float(y.mean()))
        if skin.sum() >= MIN_SKIN:
            high, low = rgb.max(axis=-1), rgb.min(axis=-1)
            sats.append(float(((high - low) / np.maximum(high, 1))[skin].mean()))
    return (float(np.median(sats)) if sats else None), float(np.median(lumas))


def sample_frames(video, count, width=256):
    """SAMPLES frames spread over the take (skipping the pops), plus the first and last of them, as RGB arrays."""
    import av
    wanted = {round(3 + (count - 5) * i / (SAMPLES - 1)) for i in range(SAMPLES)}
    rows = []
    with av.open(str(video)) as container:
        for index, frame in enumerate(container.decode(video=0)):
            if index in wanted:
                height = max(2, round(frame.height * width / frame.width))
                rows.append((index, frame.reformat(width=width, height=height, format='rgb24').to_ndarray(), frame))
            if index >= max(wanted):
                break
    return rows


WARM_LIMIT = 12.       # cut to cut: 0-255 red-minus-blue difference flagged (first guess, 11 Dec 2026, like the two above)


def colour_flags(shots):
    """shots: [{name, sat, luma, scene?}] in film order; flags the ones off the median of their scene when the scene has
    three or more shots, else off the film's median (11 Dec 2026: a darker night scene was flagged as wrong against a lit
    day scene)."""
    import numpy as np
    flags = []

    def middles(group):
        sats = [s['sat'] for s in group if s['sat'] is not None]
        return (float(np.median(sats)) if sats else None), float(np.median([s['luma'] for s in group]))
    film = middles(shots)
    by_scene = {}
    for shot in shots:
        if shot.get('scene'):
            by_scene.setdefault(shot['scene'], []).append(shot)
    for number, shot in enumerate(shots, 1):
        group = by_scene.get(shot.get('scene')) or ()
        sat_mid, luma_mid = middles(group) if len(group) >= 3 else film
        if sat_mid and shot['sat'] is not None and abs(shot['sat'] / sat_mid - 1) > SAT_LIMIT:
            change = shot['sat'] / sat_mid - 1
            flags.append(dict(check='colour', shot=number, text='Shot %d: skin %d%% %s saturated than the rest of the film.'
                              % (number, round(abs(change) * 100), 'more' if change > 0 else 'less')))
        if abs(shot['luma'] - luma_mid) > LUMA_LIMIT:
            flags.append(dict(check='brightness', shot=number, text='Shot %d is %s than the rest of the film (%.0f vs %.0f).'
                              % (number, 'brighter' if shot['luma'] > luma_mid else 'darker', shot['luma'], luma_mid)))
    return flags


def cut_flags(shots):
    """Cut to cut, inside one scene only: the end of shot N against the start of shot N+1 (warmth, brightness, skin
    saturation). shots: [{scene, start: {warm, luma, sat}, end: {...}}] in film order. A jump between two neighbours
    that both sit near the film's median passed the median check (11 Dec 2026)."""
    flags = []
    for number in range(1, len(shots)):
        before, after = shots[number - 1], shots[number]
        if not before.get('scene') or before.get('scene') != after.get('scene'):
            continue
        a, b = before['end'], after['start']
        cut = 'Cut %d to %d: shot %d is noticeably ' % (number, number + 1, number + 1)
        if abs(b['warm'] - a['warm']) > WARM_LIMIT:
            flags.append(dict(check='cut_colour', shot=number + 1,
                              text=cut + '%s than the end of shot %d.' % ('warmer' if b['warm'] > a['warm'] else 'cooler', number)))
        if abs(b['luma'] - a['luma']) > LUMA_LIMIT:
            flags.append(dict(check='cut_brightness', shot=number + 1,
                              text=cut + '%s than the end of shot %d.' % ('brighter' if b['luma'] > a['luma'] else 'darker', number)))
        elif a.get('sat') and b.get('sat') and abs(b['sat'] / a['sat'] - 1) > SAT_LIMIT:
            flags.append(dict(check='cut_colour', shot=number + 1,
                              text=cut + 'more saturated in skin than the end of shot %d.' % number if b['sat'] > a['sat']
                              else cut + 'less saturated in skin than the end of shot %d.' % number))
    return flags


def edge(rgb):
    """{warm, luma, sat} of one RGB frame, for cut_flags."""
    sat, luma = skin_colour([rgb])
    import numpy as np
    pixels = rgb.astype(np.float32)
    return dict(warm=float((pixels[..., 0] - pixels[..., 2]).mean()), luma=luma, sat=sat)


def sides(track_by_name, seconds, at_end):
    """{name: mean x (0-1)} over the first or last two seconds of a shot, from the Report Card face tracks."""
    result = {}
    for name, track in track_by_name.items():
        near = [p for p in track if (p['t'] >= seconds - 2 if at_end else p['t'] <= 2)]
        if near:
            result[name] = sum(p['x'] for p in near) / len(near)
    return result


def line_flags(shot_sides):
    """Cuts that cross the 180-degree line (plan step 3.3): two characters seen on both sides of a cut swap left and
    right. shot_sides: [(start sides, end sides)] per shot in film order."""
    flags = []
    for number in range(1, len(shot_sides)):
        before, after = shot_sides[number - 1][1], shot_sides[number][0]
        both = sorted(set(before) & set(after))
        for i, a in enumerate(both):
            for b in both[i + 1:]:
                if (before[a] - before[b]) * (after[a] - after[b]) < 0 and abs(before[a] - before[b]) > .08 and abs(after[a] - after[b]) > .08:
                    flags.append(dict(check='crossed_line', shot=number + 1,
                                      text='Cut %d to %d crosses the line: %s and %s swap sides of the frame.' % (number, number + 1, a, b)))
    return flags


TURNED = .45     # a face turned at least this far (about three-quarters) looks one way across the screen


def eye_line_flags(shot_looks):
    """Eye-lines across a cut between singles (plan step 3.3): when one shot shows only A and the next only B, two
    people talking should look opposite ways across the screen; both looking the same way reads as both looking at
    someone else. shot_looks: [{name: mean turn}] per shot in film order (faces.turn)."""
    flags = []
    for number in range(1, len(shot_looks)):
        before, after = shot_looks[number - 1], shot_looks[number]
        if len(before) != 1 or len(after) != 1 or set(before) == set(after):
            continue
        (a, look_a), (b, look_b) = next(iter(before.items())), next(iter(after.items()))
        if abs(look_a) >= TURNED and abs(look_b) >= TURNED and look_a * look_b > 0:
            side = 'right' if look_a > 0 else 'left'
            flags.append(dict(check='eye_line', shot=number + 1,
                              text='Cut %d to %d: %s and %s both look screen %s, so they do not seem to look at each other. '
                                   'Turn one of them the other way.' % (number, number + 1, a, b, side)))
    return flags


def looks(output_root, input_root, identity):
    """{name: mean turn} of each cast character seen in a take (faces.turn), or {} when faces cannot be checked."""
    from . import Unavailable, assign, cast_cards, run_faces, take_folder
    folder = take_folder(output_root, identity)
    cards = cast_cards(output_root, input_root, folder)
    if not cards:
        return {}
    try:
        result = run_faces(folder / 'video.mp4', cards)
    except (Unavailable, OSError, ValueError):
        return {}
    names = [c['name'] for c in cards]
    seen = {}
    for sample in result['samples']:
        tracks, _ = assign([sample], names)
        for name, points in tracks.items():
            if points:
                face = next((f for f in sample['faces'] if f.get('name') == name and f.get('look') is not None
                             and abs((f['box'][0] + f['box'][2]) / 2 - points[0]['x']) < 1), None)
                if face:
                    seen.setdefault(name, []).append(face['look'])
    return {name: sum(v) / len(v) for name, v in seen.items() if len(v) >= 2}


def screen_sides(output_root, input_root, identity):
    """(start sides, end sides) of one take's cast characters, or None when faces cannot be checked."""
    from . import Unavailable, assign, cast_cards, run_faces, take_folder
    folder = take_folder(output_root, identity)
    cards = cast_cards(output_root, input_root, folder)
    if len(cards) < 2:
        return None
    try:
        result = run_faces(folder / 'video.mp4', cards)
    except (Unavailable, OSError, ValueError):
        return None
    width = result.get('width') or 1
    tracks, _ = assign(result['samples'], [c['name'] for c in cards])
    tracks = {name: [dict(p, x=p['x'] / width) for p in track] for name, track in tracks.items()}
    seconds = result['samples'][-1]['t'] if result['samples'] else 0
    return sides(tracks, seconds, False), sides(tracks, seconds, True)


def order(output_root, identities):
    """Film order: the order the takes were made in."""
    from . import take_folder
    return sorted(identities, key=lambda i: (take_folder(output_root, i) / 'video.mp4').stat().st_mtime)


def check(output_root, input_root, identities, service=None, *, ordered=True, scenes=None):
    """Continuity across the takes in the order given (a film's shot order); with `service` (the picture reader) also set
    and wardrobe at each cut. ordered=False (takes picked by hand in the library): the order they were made in.
    It used to always reorder by file time, so a shot reshot after shot 5 was checked as the last shot (11 Dec 2026).
    scenes: each take's scene name (or None), for the scene medians and the cut-to-cut check."""
    import av
    from . import take_folder
    if not ordered:
        identities = order(output_root, identities)
    scenes = list(scenes) if scenes else [None] * len(identities)
    shots, ends = [], []
    for identity in identities:
        video = take_folder(output_root, identity) / 'video.mp4'
        with av.open(str(video)) as container:
            count = container.streams.video[0].frames or 0
        if count < 8:
            raise ValueError('A take is too short or its frame count is unknown.')
        rows = sample_frames(video, count)
        sat, luma = skin_colour([rgb for _, rgb, _ in rows])
        shots.append(dict(id=identity, sat=None if sat is None else round(sat, 3), luma=round(luma, 1),
                          scene=scenes[len(shots)] if len(shots) < len(scenes) else None,
                          start=edge(rows[0][1]), end=edge(rows[-1][1])))
        ends.append((rows[0][2], rows[-1][2]))
    flags = colour_flags(shots) + cut_flags(shots)
    for shot in shots:
        shot.pop('start'), shot.pop('end')
        if shot['scene'] is None:
            shot.pop('scene')
    notes = []
    # Screen direction: only takes with two or more cast characters can cross the line.
    directions = [screen_sides(output_root, input_root, identity) for identity in identities]
    flags += line_flags([d or ({}, {}) for d in directions])
    flags += eye_line_flags([looks(output_root, input_root, identity) for identity in identities])
    if service is not None and len(identities) > 1:
        folder = Path(input_root).resolve() / 'freevideo' / 'report-card' / ('film-%d' % int(time.time()))
        folder.mkdir(parents=True, exist_ok=True)
        questions = []
        for number in range(1, len(identities)):
            names = []
            for side, frame in (('end', ends[number - 1][1]), ('start', ends[number][0])):
                path = folder / ('shot%02d-%s.jpg' % (number + (side == 'start'), side))
                frame.to_image().save(path, quality=90)
                names.append(path.relative_to(Path(input_root).resolve()).as_posix())
            questions.append(dict(images=[dict(file=names[0], label='end of shot %d' % number),
                                          dict(file=names[1], label='start of shot %d' % (number + 1))],
                                  text='These are two shots of one film, cut together. Ignore camera angle and framing. '
                                       'Do the set (floor, walls, light) and each person\'s clothes, hair and accessories '
                                       'match across the cut? Return JSON: {"differences": [short text]}, an empty list '
                                       'when they match.'))
        from .look import ask, SYSTEM
        from ..prompt_vlm.rules import parse_json
        for start in range(0, len(questions), 8):   # the reader takes eight questions per job
            batch = questions[start:start + 8]
            answers = ask(service, dict(mode='ask', format='json', max_tokens=300, system=SYSTEM, questions=batch))
            for offset, answer in enumerate(answers):
                number = start + offset + 1
                try:
                    found = parse_json(answer.get('text', ''))[1].get('differences') or []
                except (ValueError, AttributeError):
                    notes.append('No usable answer for the cut after shot %d.' % number)
                    continue
                for what in [w for w in found if isinstance(w, str) and w.strip()][:3]:
                    flags.append(dict(check='cut_match', shot=number + 1,
                                      text='Cut %d to %d: %s' % (number, number + 1, what.strip()[:160])))
    elif len(identities) > 1:
        notes.append('Set and wardrobe across the cuts not checked: use "Ask the picture reader" for that.')
    if not any(s['sat'] is not None for s in shots):
        notes.append('No skin big enough in any shot, so saturation was not compared.')
    return dict(shots=shots, flags=flags, notes=notes, passed=not flags)
