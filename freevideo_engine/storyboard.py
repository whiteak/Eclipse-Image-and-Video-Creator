"""Storyboard for pasted films (fork addition): the page draws a start picture for each shot (and an end picture where
something changes) with the picture model, the user approves or redoes them, and each shot then starts from its
picture (drama shot "first" and "last"). Tests on 29 Nov 2026: with a start picture the action is staged right every
time (a door opens, nobody grabs the wrong handle); with an end picture the shot ends on it.

These routes only move files: the picture model reads references from input/freevideo-image/, and a film reads its
frames from the input folder.
"""
import json
import re
import shutil
from pathlib import Path

# Face photos only: a full photo brings its own background and clothes into the picture (the door shot was drawn in
# the photo's hallway), so the set comes from the script and the clothes from the character's "look" text.
PHOTO_LABELS = ('face', 'other')
FOLDER = 'freevideo-image'                    # where the picture model may read references from
KEPT = 'freevideo/storyboard'                 # approved pictures, read by the film


def card_photos(output_root, input_root, card_ids):
    """{card id: {"name", "photos": [input names the picture model can read]}} for character cards."""
    store = Path(output_root) / 'FreeVideo' / '.agent' / 'jobs' / 'cast'
    root = Path(input_root).resolve()
    (root / FOLDER).mkdir(parents=True, exist_ok=True)
    result = {}
    for identity in card_ids:
        if not isinstance(identity, str) or not identity.isalnum():
            raise ValueError('Unknown card: %s' % identity)
        card = json.loads((store / (identity + '.json')).read_text(encoding='utf-8'))['card']
        by_label = {}
        for image in card.get('images') or ():
            name = ((image or {}).get('media') or {}).get('file')
            if isinstance(name, str):
                by_label.setdefault(image.get('label'), name)
        photos = []
        for label in PHOTO_LABELS:
            name = by_label.get(label)
            source = (root / name).resolve() if name else None
            if source is None or not source.is_relative_to(root) or not source.is_file():
                continue
            target = root / FOLDER / ('cast-%s-%s%s' % (identity, label, source.suffix.lower()))
            shutil.copyfile(source, target)   # small files, and the card or its outfit picture may have changed
            photos.append('%s/%s' % (FOLDER, target.name))
        # The front view, for drawing the person in the shot's pose on a studio backdrop (never for a scene picture).
        front = None
        name = by_label.get('front')
        source = (root / name).resolve() if name else None
        if source is not None and source.is_relative_to(root) and source.is_file():
            target = root / FOLDER / ('cast-%s-front%s' % (identity, source.suffix.lower()))
            shutil.copyfile(source, target)
            front = '%s/%s' % (FOLDER, target.name)
        # A card with a LoRA Studio recipe starts its own shots from its approved still (see lora_studio.cast_loras).
        from .lora_studio.cast_loras import read_links
        link = read_links(root).get(identity)
        link = link if isinstance(link, dict) else {}
        frames = link.get('first_frames') or {}
        still = frames.get('waist') or frames.get('default') if isinstance(frames, dict) else None
        # What the card says they wear (the LoRA recipe's wardrobe words, else the card's description): one wardrobe for
        # every shot, whatever a script's own "look" says.
        wear = ' '.join(str(link.get('prompt_suffix') or card.get('description') or '').split())[:700]
        # A chest-up picture is told only what a chest-up frame shows: with the whole wardrobe ("very short", "boots
        # just above the knee", "flat stomach") the picture model drew her full length twice (7 Dec 2026).
        from .agent.drama import above_chest
        close_wear = above_chest(wear) or ''
        result[identity] = dict(name=card.get('name') or identity, photos=photos, front=front, wear=wear, close_wear=close_wear,
                                still=still if isinstance(still, str) and (root / still).is_file() else None)
    return result


# A chest-up crop around the one face: from this many face heights above the face's top to this many below its chin.
# The picture model drew "chest-up" as hips- or thigh-up in all four tries (7 Dec 2026, faces 0.81-0.84), so the
# chest-up start picture is cut from what it draws.
CHEST_ABOVE, CHEST_BELOW = .45, 1.75
CHEST_ENOUGH = .85   # a crop at least this share of the picture's height: it is chest-up already, left as drawn


def chest_box(size, face):
    """The (left, top, right, bottom) chest-up crop of a picture of `size` with the face box `face`, in the picture's
    own shape; None when the picture is already that close."""
    width, height = size
    left, top, right, bottom = face
    tall = max(1., bottom - top)
    crop_h = (CHEST_ABOVE + 1 + CHEST_BELOW) * tall
    if crop_h >= CHEST_ENOUGH * height:
        return None
    crop_w = crop_h * width / height
    y = min(max(0., top - CHEST_ABOVE * tall), height - crop_h)
    x = min(max(0., (left + right) / 2 - crop_w / 2), width - crop_w)
    return tuple(int(round(v)) for v in (x, y, x + crop_w, y + crop_h))


def chest_crop(path):
    """Crops a picture in place to chest-up around its one face; True when it was cropped."""
    from PIL import Image
    face = one_face(path)
    if face is None:
        return False
    with Image.open(path) as image:
        box = chest_box(image.size, face)
        if box is None:
            return False
        cut = image.convert('RGB').crop(box).resize(image.size, Image.LANCZOS)
    cut.save(path)
    return True


def keep(output_root, input_root, file, crop=None):
    """Copies a picture the picture model made (output/freevideo-image/...) into the input folder for the film, and
    into freevideo-image/ so an end picture can use it as a reference; returns both input names. crop 'chest' cuts
    the kept picture to chest-up around its one face."""
    root = Path(output_root).resolve()
    source = (root / str(file)).resolve()
    if not source.is_relative_to(root / FOLDER) or not source.is_file():
        raise ValueError('Unknown picture: %s' % file)
    inputs = Path(input_root).resolve()
    kept = inputs / KEPT / source.name
    kept.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, kept)
    cropped = crop == 'chest' and chest_crop(kept)
    reference = inputs / FOLDER / ('storyboard-' + source.name)
    reference.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(kept if cropped else source, reference)
    result = dict(frame='%s/%s' % (KEPT, source.name), reference='%s/%s' % (FOLDER, reference.name))
    if crop == 'chest':
        result['cropped'] = bool(cropped)
    return result


# Composite storyboard pictures (29 Nov 2026): a set drawn by the picture model with each cast member cut from their
# own photo and placed in it held both faces at 0.72+ every second of a waist-up two-person shot (Scarlett 0.745,
# James 0.743), where people drawn by the picture model reached 0.42-0.57 in the picture and about 0.6 on video.
# (word in the framing, share of the person kept from the top, height in the frame): the first word found wins, so
# "medium-wide" is wide.
FRAMING = (('wide', 1., .66), ('full', 1., .7), ('close', .38, .78), ('waist', .52, .64), ('medium', .55, .64))


SEATED = re.compile(r'\b(sit|sits|sitting|seated|sat)\b', re.I)
SEATED_CROPPED, SEATED_WHOLE = .86, .76    # a seated person's height in the frame beside the same person standing
POSE_WIDEST_SEATED = 1.05                  # a seated figure is wider than a standing one


def sentences_of(action, name):
    """The sentences of the shot's words that name this person."""
    return ' '.join(part for part in re.split(r'(?<=[.!?;])\s+', action or '')
                    if re.search(r'\b%s\b' % re.escape(name), part, re.I))


def seated(action, name):
    """Whether the shot's words have this person sitting: the composite stood everyone, even at a table (2 Dec 2026)."""
    return bool(SEATED.search(sentences_of(action, name)))


def side_of(action, name):
    """'left' or 'right' when the words soon after the name place that person on a side of the picture, else None."""
    low = (action or '').lower()
    at = low.find(name.lower())
    near = low[at:at + 80] if at >= 0 else ''
    sides = [(near.find(word), word) for word in ('left', 'right') if word in near]
    return min(sides)[1] if sides else None


def _place_key(text):
    return re.sub(r'\s+', ' ', str(text or '')).strip().lower().rstrip('.').strip() or None


def set_plan(play, sets=None):
    """Which storyboard set each shot stands in: [{key, first}] per shot. `key` is the shot's scene, else its set words
    normalised (`sets[i]`, the page's "set" words, which it takes off the shots before the check), else None (no lock);
    `first` is the first shot with that key. Shots of one scene share the set drawn for the first of them, even after a
    cut: a new empty set was drawn for every shot that did not continue the one before, so a wide shot and the wide shot
    after its close-ups stood in two different rooms (11 Dec 2026)."""
    plan, firsts = [], {}
    for i, shot in enumerate(play.get('shots') or []):
        shot = shot if isinstance(shot, dict) else {}
        words = (sets[i] if sets and i < len(sets) else None) or shot.get('set')
        key = ('scene:' + _place_key(shot['scene'])) if _place_key(shot.get('scene')) else (
            ('set:' + _place_key(words)) if _place_key(words) else None)
        if key is not None:
            firsts.setdefault(key, i)
        plan.append(dict(key=key, first=firsts.get(key) if key else None))
    return dict(plan=plan)


def placements(framing, action, names, others=(), given=None):
    """[(x centre, feet y, height, crop top share)] for each name, from the shot's framing and words. Waist-up and close
    shots crop the person and stand them on the bottom edge; wide shots show them whole. "left" or "right" soon after a
    name places that person; otherwise the first named stands left and the second right. A person the words seat is
    drawn lower. `others`: people already drawn into the set (they have no card); the side the words give them is kept
    clear, so the placed cast shares the rest of the picture. `given` {name: x}: where each stood in the picture before
    this one (the shot it continues, or this shot's start picture); kept unless the words give that person a side, so
    two people do not swap sides between pictures of one scene."""
    low = '%s %s' % ((framing or '').lower(), (action or '').lower())
    crop, height = .52, .64
    for word, c, h in FRAMING:
        if word in (framing or '').lower():
            crop, height = c, h
            break
    feet = 1.0 if crop < 1 else .95
    spots, said = [], set()
    for index, name in enumerate(names):
        at = low.find(name.lower())
        near = low[at:at + 80] if at >= 0 else ''
        sides = [(near.find(word), x) for word, x in (('left', .32), ('right', .68)) if word in near]
        if sides:
            x = min(sides)[1]          # the side word that comes first after the name is theirs
            said.add(name)
        elif len(names) == 1:
            x = .5
        else:
            x = (.34, .66, .5)[min(index, 2)]
        spots.append((x, feet, height, crop))
    if len(spots) == 2 and abs(spots[0][0] - spots[1][0]) < .2:   # both said to be on one side: spread them
        spots = [(.34,) + spots[0][1:], (.66,) + spots[1][1:]]
    kept = {side_of(action, other) for other in others} - {None}
    if others and len(kept) != 1:
        kept = {'right'}            # no side given for the drawn person: the cast takes the left
    if others:                      # the cast shares the part of the picture the drawn person does not stand in
        share, start = .6, (.4 if kept == {'left'} else 0.)
        # Two people use the width of their part (not its middle third, where one stood half behind the other and
        # both were shrunk to fit, smaller than the waiter behind them, 2 Dec 2026).
        wider = {.34: .25, .66: .8, .32: .25, .68: .8} if len(spots) == 2 else {}
        spots = [(start + wider.get(spot[0], spot[0]) * share,) + spot[1:] for spot in spots]
    before = {name: x for name, x in (given or {}).items() if isinstance(x, (int, float)) and 0 < x < 1}
    if not said and all(name in before for name in names):
        spots = [(float(before[name]),) + spot[1:] for name, spot in zip(names, spots)]
    return [(x, feet, h * ((SEATED_CROPPED if c < 1 else SEATED_WHOLE) if seated(action, name) else 1.), c)
            for name, (x, feet, h, c) in zip(names, spots)]


def person_photo(output_root, input_root, identity, crop):
    """(photo path, crop) a cast member is cut from: their saved waist-up outfit frame for cropped shots (LoRA Studio),
    a saved full-length frame, else the card's front photo."""
    from .lora_studio.cast_loras import read_links
    root = Path(input_root).resolve()
    frames = (read_links(root).get(identity) or {}).get('first_frames') or {}
    choices = []
    if crop < 1 and frames.get('waist'):
        choices.append((frames['waist'], 1.0))      # already a waist-up picture
    if frames.get('full'):
        choices.append((frames['full'], crop))
    store = Path(output_root) / 'FreeVideo' / '.agent' / 'jobs' / 'cast'
    try:
        card = json.loads((store / (identity + '.json')).read_text(encoding='utf-8'))['card']
        front = next((i['media']['file'] for i in card.get('images') or () if i.get('label') == 'front'), None)
        if front:
            choices.append((front, crop))
    except (OSError, ValueError, KeyError):
        pass
    for name, use in choices:
        path = (root / name).resolve()
        if path.is_relative_to(root) and path.is_file():
            return path, use
    raise ValueError('No photo of cast member %s to place' % identity)


GLASS_SMALLEST, GLASS_LARGEST, GLASS_ALPHA = .0002, .02, .25   # largest too: share of the figure a see-through patch must cover, and how solid it stays


def cut_person(photo, tolerance=30, smallest=.003):
    """The person cut from their studio photo. The colour cut (cut_out) keeps hair and drops the floor but eats clothes
    near the backdrop colour (a cream blazer on light grey, 29 Nov 2026) and keeps backdrop seen through closed gaps
    (between the legs); the depth model's silhouette keeps the clothes and drops the gaps but loses hair and keeps the
    floor. The person is the colour cut without its gaps, plus the depth silhouette above the shins."""
    import numpy as np
    from PIL import Image
    from scipy import ndimage
    from .image_gen.compose import cut_out
    rgb = np.asarray(photo.convert('RGB'), np.int16)
    border = np.concatenate([rgb[:8].reshape(-1, 3), rgb[-8:].reshape(-1, 3), rgb[:, :8].reshape(-1, 3), rgb[:, -8:].reshape(-1, 3)])
    backdrop = np.median(border, 0)
    colour = np.asarray(cut_out(photo, crop=False))[..., 3] > 0
    # Gaps: patches of backdrop colour covering at least `smallest` of the person.
    labels, count = ndimage.label(colour & (np.abs(rgb - backdrop).sum(-1) < tolerance))
    if count:
        sizes = ndimage.sum(np.ones_like(labels), labels, range(1, count + 1))
        gaps = np.isin(labels, 1 + np.flatnonzero(sizes >= smallest * colour.sum()))
        colour &= ~ndimage.binary_dilation(gaps, iterations=2)
    # The studio floor shadow round the shoes: grey patches reaching the figure's lowest rows (it showed as a white
    # blob between Marcus's shoes once light-matched).
    rows = np.flatnonzero(colour.any(1))
    if rows.size:
        grey = colour & (np.ptp(rgb, -1) < 18) & (rgb.mean(-1) > 100)
        grey[:rows[0] + int(.8 * (rows[-1] - rows[0]))] = False
        labels, count = ndimage.label(grey)
        floor = set(np.unique(labels[max(rows[-1] - (rows[-1] - rows[0]) // 30, 0):rows[-1] + 1])) - {0}
        colour &= ~np.isin(labels, list(floor))
    body = depth_silhouette(photo)
    if body is not None:
        rows = np.flatnonzero(body.any(1))                # the floor: the depth model joins it to the feet, so the
        if rows.size:                                     # lowest fifth of the figure keeps the colour cut only
            body[rows[0] + int(.8 * (rows[-1] - rows[0])):] = False
        colour |= ndimage.binary_erosion(body, iterations=4)   # eroded: the depth edge is soft and carries backdrop
    # The colour cut's mask is found on a small copy, so its edge carries a few pixels of backdrop: backdrop-coloured
    # pixels near the edge go (they showed as a pale dotted outline once the person was darkened to the scene).
    rim = colour & ~ndimage.binary_erosion(colour, iterations=12)
    colour &= ~(rim & (np.abs(rgb - backdrop).sum(-1) < 3 * tolerance))
    # One person: pieces beside the largest one go (a drawn pose can bring a second figure or a prop standing apart);
    # pieces above or below it (a head cut off by a pale collar) stay.
    labels, count = ndimage.label(colour)
    if count > 1:
        boxes = ndimage.find_objects(labels)
        main = boxes[int(np.argmax(ndimage.sum(np.ones_like(labels), labels, range(1, count + 1))))][1]
        centres = [(box[1].start + box[1].stop) / 2 for box in boxes]
        colour = np.isin(labels, [i + 1 for i, c in enumerate(centres) if main.start <= c < main.stop])
    alpha = colour * 255.
    # Glass: backdrop seen through something held (a wine glass) is inside the figure, so it stayed as a pale patch that
    # turned into a white halo once the person was darkened to the scene (2 Dec 2026). Backdrop-coloured patches left
    # inside the figure are made mostly see-through, so the scene shows through the glass instead.
    labels, count = ndimage.label(colour & (np.abs(rgb - backdrop).sum(-1) < 1.2 * tolerance))
    if count:
        sizes = ndimage.sum(np.ones_like(labels), labels, range(1, count + 1))
        # Small patches only: clothes near the backdrop colour (a cream blazer) are large, and stay solid.
        glass = np.isin(labels, 1 + np.flatnonzero((sizes >= max(40, GLASS_SMALLEST * colour.sum()))
                                                   & (sizes <= GLASS_LARGEST * colour.sum())))
        alpha[glass] = 255 * GLASS_ALPHA
    person = photo.convert('RGBA')
    person.putalpha(Image.fromarray(alpha.astype(np.uint8)))
    box = Image.fromarray((colour * 255).astype(np.uint8)).getbbox()
    cut = person.crop(box) if box else person
    cut.info['origin'] = (box[0], box[1]) if box else (0, 0)    # where the cut sits in the photo
    return cut


def depth_silhouette(photo):
    """[h, w] bool: what the small depth model sees standing in front of the backdrop (Otsu split, largest part), on
    the CPU; None when its weights are not installed."""
    import numpy as np
    import torch
    from scipy import ndimage
    from .depth_reference import _load_model
    weights = Path(__file__).resolve().parents[1] / 'models' / 'depth-anything-v2-small' / 'depth_anything_v2_vits.pth'
    if not weights.is_file():
        return None
    with torch.no_grad():
        depth = _load_model(weights, 'cpu').infer_image(np.asarray(photo.convert('RGB'))[..., ::-1].copy(), 518)
    depth = (depth - depth.min()) / (depth.max() - depth.min() + 1e-6)
    counts, edges = np.histogram(depth, 256)
    centres, below = (edges[:-1] + edges[1:]) / 2, np.cumsum(counts)
    weighted = np.cumsum(counts * centres)
    split = centres[np.argmax((weighted[-1] * below - weighted * below[-1]) ** 2 / (below * (below[-1] - below) + 1e-9))]
    labels, count = ndimage.label(depth > split)
    if not count:
        return None
    return labels == 1 + np.argmax(ndimage.sum(np.ones_like(labels), labels, range(1, count + 1)))


def match_light(rgb, alpha, around):
    """The person's pixels lit like the scene around them (29 Nov 2026: studio-lit people on a dusk rooftop looked
    pasted in, "like a cutout"). `around` is the scene behind and beside them. The edge band takes its colour from just inside the person (the backdrop's pale fringe goes), the
    brightness comes down (or up) to the scene's, the colour takes the scene's tint, and the side facing the brighter
    half of the scene is lit warmer and brighter, the other side falls off."""
    import numpy as np
    from scipy import ndimage
    inner = ndimage.binary_erosion(alpha > .5, iterations=4)
    if not inner.any() or not around.size:
        return rgb
    # Everything outside the solid inside takes its nearest inside colour: the soft edge blur later reaches pixels that
    # still held the photo's backdrop.
    _, (iy, ix) = ndimage.distance_transform_edt(~inner, return_indices=True)
    rgb = np.where(inner[..., None], rgb, rgb[iy, ix])
    weights = np.array([.299, .587, .114], np.float32)
    scene = around.reshape(-1, 3)
    scene_lum = float((scene @ weights).mean())
    # Brightness: the head (top third of the person) as bright as the scene's brighter quarter, a lit subject in it;
    # never under 0.6 of the photo (a face in shadow loses its likeness) nor brighter than the photo.
    rows = np.flatnonzero(inner.any(1))
    head = inner.copy()
    head[rows[0] + max(1, (rows[-1] - rows[0]) // 3):] = False
    head_lum = float(np.median(rgb[head] @ weights))
    rgb = rgb * float(np.clip(np.percentile(scene @ weights, 75) / max(head_lum, 1), .6, 1.0))
    tint = scene.mean(0) / max(scene_lum, 1)
    rgb = rgb * (1 + .2 * (tint - 1))
    # Key light from the brighter side: the brightest tenth of the scene's half on that side gives its colour.
    half = around.shape[1] // 2
    left_lum, right_lum = (around[:, :half] @ weights).mean(), (around[:, half:] @ weights).mean()
    side = around[:, half:] if right_lum > left_lum else around[:, :half]
    lums = side.reshape(-1, 3) @ weights
    key = side.reshape(-1, 3)[lums >= np.percentile(lums, 90)].mean(0)
    key = key / max(float(key @ weights), 1)
    across = np.linspace(0, 1, rgb.shape[1], dtype=np.float32)
    if right_lum <= left_lum:
        across = across[::-1]
    strength = float(np.clip(abs(right_lum - left_lum) / max(scene_lum, 1) * 2, .1, .3))
    light = (1 - strength / 2 + strength * across)[None, :, None]
    rgb = rgb * (light * (1 + .5 * (key - 1) * across[None, :, None]))
    return rgb


# A cropped figure's height is a share of the frame's height, which on a wide frame left faces small: a waist-up pair on
# 1344 x 768 had faces about 110 px and half the frame empty, and scored 0.44-0.63 on video against 0.65-0.68 when the
# same picture was cropped 1.5 times closer (2 Dec 2026). So on a wide frame cropped figures stand taller, and on any
# frame several people are kept narrow enough to stand side by side.
WIDE_FRAME, WIDE_TALLER, TALLEST = 1.2, 1.45, .95
SIDE_BY_SIDE = 1.1     # the widths of all the people together, as a share of the frame's width, at most


def figure_height(height, crop, width_each, W, H, count):
    """The height in pixels of one placed person: `height` of the frame, taller for a cropped figure on a wide frame,
    and smaller when `count` people of `width_each` (width over height of the cut figure) would not fit side by side."""
    share = min(TALLEST, height * WIDE_TALLER) if crop < 1 and W >= H * WIDE_FRAME else height
    h = H * share
    if count > 1 and width_each * h * count > W * SIDE_BY_SIDE:
        h = W * SIDE_BY_SIDE / (width_each * count)
    return max(1, int(h))


def composite(scene, people, out, size=None):
    """Places people [(photo path, x, feet, height, crop)] on the scene picture, light-matched, with a contact shadow
    under whole figures; writes `out`."""
    import numpy as np
    from PIL import Image, ImageDraw, ImageFilter
    picture = Image.open(scene).convert('RGB')
    if size:
        picture = picture.resize(tuple(size), Image.LANCZOS)
    W, H = picture.size
    canvas = picture.convert('RGBA')
    bg = np.asarray(picture, np.float32)
    sized = []
    for path, x, feet, height, crop, *more in people:
        ratio, framed, low = list(more) + [1., None, 1.][len(more):]
        framed = crop if framed is None else framed       # the framing's own cut, when the photo is already cut to it
        person = cut_person(Image.open(path))
        box = person.getchannel('A').getbbox()
        start = person.info.get('origin', (0, 0))[0] + box[0]     # the cut figure's left edge, in the photo's pixels
        person = person.crop(box)
        # A shorter person beside a taller one: everyone is cut at the same line above the ground (the tallest
        # person's waist), so less of the shorter body shows and their head sits lower, as it would in the room.
        shown = 1.
        if ratio < 1 and framed < 1:
            seen = max(.2, 1 - (1 - framed) / ratio)
            shown, crop = ratio * seen / framed, crop * seen / framed
        elif ratio < 1:
            shown = ratio
        face = face_height(path)
        # The face, not the middle of the cut figure, stands at x: an arm held out moved the whole person sideways, and
        # two people sat further apart in one picture than in the next of the same scene (2 Dec 2026).
        middle = face_middle(path)
        centre = (middle - start) / person.width if face and middle is not None and 0 <= middle - start <= person.width else .5
        if face:
            # Everyone at one scale, by the face. Sizing by the cut figure's height made a seated person nearly twice
            # the size of a standing one beside them and a waist-up photo small (2 Dec 2026). The face gets the size
            # a standing person's has in this framing; the head sits where a standing person's would, lower when
            # seated, and the picture's bottom edge cuts the body.
            stand = figure_height(height / low, framed, 0, W, H, 1)
            h = max(1, int(person.height * stand / min(1., framed) * FACE_OF_BODY * ratio / face))
            # Seated, people differ in height by about half of what they do standing (the legs are folded away).
            head = min(h, stand * low * (shown if low >= 1 else 1 - (1 - shown) / 2)) if framed < 1 else h
            sized.append([person, x, feet, h, head, framed, True, centre])
            continue
        if crop < 1:
            person = person.crop((0, 0, person.width, max(1, int(person.height * crop))))
        h = max(1, int(shown * figure_height(height, framed, person.width / person.height * shown, W, H, len(people))))
        sized.append([person, x, feet, h, h, framed, False, .5])
    # Too wide to stand side by side, or two standing closer than their widths allow (the cast keeps to part of the
    # picture beside a drawn waiter, and James stood half behind Scarlett, 2 Dec 2026): all smaller, by one measure.
    faced = sorted((one for one in sized if one[6]), key=lambda one: one[1])
    widths = [one[0].width * one[3] / one[0].height for one in faced]
    less = 1.
    if len(sized) > 1 and sum(widths) > W * SIDE_BY_SIDE:
        less = W * SIDE_BY_SIDE / sum(widths)
    for (a, wa), (b, wb) in zip(zip(faced, widths), zip(faced[1:], widths[1:])):
        if b[1] > a[1]:
            less = min(less, max(SMALLEST_TOGETHER, (b[1] - a[1]) * W * OVERLAP / ((wa + wb) / 2)))
    for one in faced:
        one[3], one[4] = max(1, int(one[3] * less)), max(1, int(one[4] * less))
    for person, x, feet, h, head, framed, by_face, centre in sized:
        w = max(1, int(person.width * h / person.height))
        person = person.resize((w, h), Image.LANCZOS)
        # `head`: how far above the feet line the top of the head sits (the whole figure, unless the frame cuts it).
        left, top = int(W * x - w * centre), max(int(H * feet - head), int(H * .03) if by_face and framed < 1 else -h)
        if top + h > H:                          # what hangs below the picture is cut, so the light match reads the room
            person, h = person.crop((0, 0, w, H - top)), H - top
        rgb = np.asarray(person.convert('RGB'), np.float32)
        alpha = np.asarray(person.getchannel('A'), np.float32) / 255
        y0, y1 = max(0, top), min(H, top + h)
        x0, x1 = max(0, left - w // 2), min(W, left + w + w // 2)
        rgb = match_light(rgb, alpha, bg[y0:y1, x0:x1])
        person = Image.fromarray(np.dstack([rgb.clip(0, 255), alpha * 255]).astype(np.uint8), 'RGBA')
        if framed >= 1:
            shadow = Image.new('L', (W, H), 0)
            ImageDraw.Draw(shadow).ellipse((left + w * .1, top + h - h * .02, left + w * .9, top + h + h * .025), fill=140)
            shadow = shadow.filter(ImageFilter.GaussianBlur(12)).point(lambda v: int(v * .6))
            canvas = Image.composite(Image.new('RGBA', (W, H), (0, 0, 0, 255)), canvas, shadow)
        # The cut edge trimmed and softened (its colour was already taken from inside the person, so no pale fringe).
        person.putalpha(person.getchannel('A').filter(ImageFilter.MinFilter(3)).filter(ImageFilter.GaussianBlur(1.2)))
        canvas.alpha_composite(person, (left, top))
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    canvas.convert('RGB').save(out)
    return out


OVERLAP, SMALLEST_TOGETHER = 1.3, .85  # neighbours may overlap a little; nobody shrinks below this share
FACE_OF_BODY = .108   # a face (the finder's box) over the standing body's height


_faces = {}


def one_face(path):
    """The box [left, top, right, bottom] of the one face in a person's photo, or None (no face found, several, or no
    finder). Remembered for the file as it is now."""
    try:
        key = (str(path), Path(path).stat().st_mtime_ns)
    except OSError:
        return None
    if key not in _faces:
        try:
            from .image_gen.face_box import detect
            faces = detect(str(path)).get('faces') or ()
            box = (faces[0]['box'] if isinstance(faces[0], dict) else faces[0]) if len(faces) == 1 else None
        except Exception:  # noqa: BLE001 - sized and placed by the figure, as before
            box = None
        if len(_faces) > 200:
            _faces.clear()
        _faces[key] = box
    return _faces[key]


# Measured on the PC (3 Dec 2026): seated poses 11.8-12.1%, standing poses 10.2-10.5%; the line sits midway.
STANDING_FACE = .111   # a face under this share of the cut figure's height: a whole standing figure


def stands(path):
    """Whether a pose picture shows its person standing, by the face's share of the figure's height; False when it
    cannot be told (no face finder)."""
    from PIL import Image
    face = face_height(path)
    if not face:
        return False
    try:
        figure = cut_person(Image.open(path))
    except (OSError, ValueError):
        return False
    return face / max(1, figure.height) < STANDING_FACE


def face_height(path):
    """The height in pixels of the one face in a person's photo, or None."""
    box = one_face(path)
    return max(1., float(box[3] - box[1])) if box else None


def face_middle(path):
    """The x in pixels of the middle of the one face in a person's photo, or None."""
    box = one_face(path)
    return (box[0] + box[2]) / 2 if box else None


POSE_WIDEST = .68   # width over height of a cut full-length pose: one standing person is 0.3 to 0.5, two touching 0.7 up


def one_person(pose, sitting=False):
    """False when a drawn pose shows two faces, or is too wide to be one person (standing, or seated when `sitting`):
    the picture model sometimes draws a second person touching the first, the cut keeps both as one piece, and the shot
    then shows that person twice (two Scarletts beside James, 2 Dec 2026). The card photo is used instead."""
    from PIL import Image
    try:
        from .image_gen.face_box import detect
        if len(detect(str(pose)).get('faces') or ()) > 1:
            return False
    except Exception:  # noqa: BLE001 - no face finder: the width still tells
        pass
    try:
        figure = cut_person(Image.open(pose))
    except (OSError, ValueError):
        return True
    return figure.width <= figure.height * (POSE_WIDEST_SEATED if sitting else POSE_WIDEST)


# People placed together were all drawn the same height with heads level, so a man beside a woman looked short and
# slight (2 Dec 2026). Each person now has a height: given for the shot, saved on the card ("height_cm"), read from
# the words describing them ("188 cm", "6'2", "tall man"), else a usual adult height.
USUAL_CM, MAN_CM, WOMAN_CM, CHILD_CM = 172., 180., 166., 135.
HEIGHT_RANGE = (90., 215.)
_CM = re.compile(r'\b(\d{2,3})\s*cm\b|\b([12][.,]\d{2})\s*m\b', re.I)
_FEET = re.compile(r'\b([4-7])\s*(?:\'|ft\.?|feet|foot)\s*(\d{1,2})?')
_MAN = re.compile(r'\b(man|male|gentleman|guy|he|his|him|father|husband|boyfriend|businessman)\b', re.I)
_WOMAN = re.compile(r'\b(woman|female|lady|she|her|mother|wife|girlfriend|businesswoman)\b', re.I)
_CHILD = re.compile(r'\b(child|kid|boy|girl|toddler)\b', re.I)


def height_from_words(text, guess=True):
    """A person's height in cm from the words describing them, or None when they say nothing about it."""
    if not isinstance(text, str) or not text.strip():
        return None
    found = _CM.search(text)
    if found:
        return float(found.group(1)) if found.group(1) else float(found.group(2).replace(',', '.')) * 100
    found = _FEET.search(text)
    if found:
        return int(found.group(1)) * 30.48 + int(found.group(2) or 0) * 2.54
    if not guess:
        return None
    base = CHILD_CM if _CHILD.search(text) else MAN_CM if _MAN.search(text) and not _WOMAN.search(text) else \
        WOMAN_CM if _WOMAN.search(text) and not _MAN.search(text) else None
    if base is None:
        return None
    return base + (7 if re.search(r'\btall\b', text, re.I) else -7 if re.search(r'\b(short|petite)\b', text, re.I) else 0)


def stature(identity, output_root, given=None, words=None):
    """One cast member's height in cm: `given`, the card's height_cm, the shot's words about them, the card's own
    words, else USUAL_CM."""
    def number(value):
        ok = isinstance(value, (int, float)) and not isinstance(value, bool) and HEIGHT_RANGE[0] <= value <= HEIGHT_RANGE[1]
        return float(value) if ok else None
    card = {}
    try:
        if isinstance(identity, str) and identity.isalnum():
            card = json.loads((Path(output_root) / 'FreeVideo' / '.agent' / 'jobs' / 'cast' / (identity + '.json'))
                              .read_text(encoding='utf-8')).get('card') or {}
    except (OSError, ValueError, AttributeError):
        pass
    own = ' '.join(str(card.get(key) or '') for key in ('description', 'look', 'notes', 'name'))
    # A height written out anywhere ("185 cm" in the card's description) comes before a guess from "man" or "woman".
    for value in (number(given), number(card.get('height_cm')), number(height_from_words(words, False)),
                  number(height_from_words(own, False)), number(height_from_words(words)), number(height_from_words(own))):
        if value is not None:
            return value
    return USUAL_CM


def compose_shot(output_root, input_root, scene_file, cast, framing, action, size=None, poses=None, heights=None, looks=None, others=(),
                 sides=None):
    """A composite storyboard picture: the drawn set (output/freevideo-image/...) with each cast member placed; `cast`
    is [(card id, name)] in the order the shot names them. `poses` {card id: picture in output/freevideo-image/}: the
    person drawn in the shot's pose on a studio backdrop, used instead of their card photo (card photos stand straight,
    arms down, which made the film stiff: "cardboard cutouts", 29 Nov 2026). `sides` {card id: x} where each stood in the picture
    before. Returns the kept frame and reference names, and `sides` as placed."""
    root = Path(output_root).resolve()
    scene = (root / str(scene_file)).resolve()
    if not scene.is_relative_to(root / FOLDER) or not scene.is_file():
        raise ValueError('Unknown set picture: %s' % scene_file)
    people = []
    tall = [stature(identity, output_root, (heights or {}).get(identity), (looks or {}).get(identity)) for identity, _ in cast]
    given = {name: (sides or {}).get(identity) for identity, name in cast}
    placed, standing = {}, []
    for (identity, _), (x, feet, height, crop), cm in zip(cast, placements(framing, action, [name for _, name in cast], others, given), tall):
        placed[identity] = round(x, 3)
        if not isinstance(identity, str) or not identity.isalnum():
            raise ValueError('Unknown card: %s' % identity)
        pose = poses.get(identity) if isinstance(poses, dict) else None
        if pose:
            path, use = (root / str(pose)).resolve(), crop
            if not path.is_relative_to(root / FOLDER) or not path.is_file():
                raise ValueError('Unknown pose picture: %s' % pose)
            if not one_person(path, seated(action, dict(cast).get(identity, ''))):
                path, use = person_photo(output_root, input_root, identity, crop)
            elif seated(action, dict(cast).get(identity, '')) and stands(path):
                standing.append(identity)
        else:
            path, use = person_photo(output_root, input_root, identity, crop)
        low = (SEATED_CROPPED if crop < 1 else SEATED_WHOLE) if seated(action, dict(cast).get(identity, '')) else 1.
        people.append((path, x, feet, height, use, cm / max(tall), crop, low))
    # Named by what is placed too: two shots in one set picture must not overwrite each other's kept picture.
    import hashlib
    mark = hashlib.sha1(repr((action, framing, [(str(p[0]), p[1]) for p in people])).encode()).hexdigest()[:8]
    out = root / FOLDER / ('composite-%s-%s.png' % (scene.stem, mark))
    composite(scene, people, out, size)
    return dict(keep(output_root, input_root, '%s/%s' % (FOLDER, out.name)), sides=placed, standing=standing)


def check_kept(output_root, input_root, frame, cards, people=None):
    """Face scores and warnings (report_card.check_picture) for a kept storyboard picture (input/freevideo/storyboard/...)."""
    inputs = Path(input_root).resolve()
    picture = (inputs / str(frame)).resolve()
    if not picture.is_relative_to(inputs / KEPT) or not picture.is_file():
        raise ValueError('Unknown picture: %s' % frame)
    ids = [c for c in cards or [] if isinstance(c, str) and c.isalnum()]
    from .report_card import check_picture
    return check_picture(output_root, input_root, picture, ids, people if isinstance(people, int) else None)


def check_made(output_root, input_root, file):
    """Face scores and warnings for a picture the picture model made (output/freevideo-image/...), against every cast
    card: the Image view's own check, so a picture made outside a film gets the same look as a storyboard picture."""
    root = Path(output_root).resolve()
    picture = (root / str(file)).resolve()
    if not picture.is_relative_to(root / FOLDER) or not picture.is_file():
        raise ValueError('Unknown picture: %s' % file)
    from .report_card import check_any_picture
    return check_any_picture(output_root, input_root, picture)


def look_kept(service, output_root, input_root, frame, cards, people=None, words=None):
    """The picture reader's answers (report_card.look.look_picture) about a kept storyboard picture."""
    inputs = Path(input_root).resolve()
    picture = (inputs / str(frame)).resolve()
    if not picture.is_relative_to(inputs / KEPT) or not picture.is_file():
        raise ValueError('Unknown picture: %s' % frame)
    ids = [c for c in cards or [] if isinstance(c, str) and c.isalnum()]
    from .report_card.look import look_picture
    return look_picture(service, output_root, input_root, picture, ids, people if isinstance(people, int) else None,
                        words if isinstance(words, str) else None)


def register():
    from aiohttp import web
    import asyncio
    import folder_paths
    from server import PromptServer
    server = PromptServer.instance
    if server is None or getattr(server, '_freevideo_storyboard', False):
        return
    server._freevideo_storyboard = True

    def guarded(request):
        if request.headers.get('X-FreeVideo-Library') != '1':
            raise web.HTTPForbidden(text='Missing header')

    @server.routes.post('/freevideo/storyboard/cast')
    async def cast_route(request):
        guarded(request)
        try:
            body = await request.json()
            result = await asyncio.to_thread(card_photos, folder_paths.get_output_directory(), folder_paths.get_input_directory(),
                                             list(body.get('cards') or []))
        except (ValueError, TypeError, KeyError, OSError) as error:
            return web.json_response(dict(error=str(error)), status=400)
        return web.json_response(result, headers={'Cache-Control': 'no-store'})

    @server.routes.post('/freevideo/storyboard/set-plan')
    async def set_plan_route(request):
        """{play, sets: [set words per shot]}: which shots share one set (set_plan)."""
        guarded(request)
        try:
            body = await request.json()
            sets = body.get('sets') if isinstance(body.get('sets'), list) else None
            result = set_plan(body.get('play') or {}, [s if isinstance(s, str) else None for s in sets] if sets else None)
        except (ValueError, TypeError, AttributeError) as error:
            return web.json_response(dict(error=str(error)), status=400)
        return web.json_response(result, headers={'Cache-Control': 'no-store'})

    @server.routes.post('/freevideo/storyboard/compose')
    async def compose_route(request):
        """{set, cast: [[card id, name]], framing, action, size}: the drawn set with the cast placed, kept for the film."""
        guarded(request)
        try:
            body = await request.json()
            result = await asyncio.to_thread(compose_shot, folder_paths.get_output_directory(), folder_paths.get_input_directory(),
                                             body.get('set'), [tuple(c) for c in body.get('cast') or []], body.get('framing'),
                                             body.get('action'), body.get('size'), body.get('poses'),
                                             body.get('heights') if isinstance(body.get('heights'), dict) else None,
                                             body.get('looks') if isinstance(body.get('looks'), dict) else None,
                                             [o for o in body.get('others') or [] if isinstance(o, str)][:4],
                                             body.get('sides') if isinstance(body.get('sides'), dict) else None)
        except (ValueError, TypeError, KeyError, OSError) as error:
            return web.json_response(dict(error=str(error)), status=400)
        return web.json_response(result, headers={'Cache-Control': 'no-store'})

    @server.routes.post('/freevideo/image/check-faces')
    async def made_route(request):
        """{file}: cast face scores and warnings for a picture in output/freevideo-image."""
        guarded(request)
        try:
            body = await request.json()
            result = await asyncio.to_thread(check_made, folder_paths.get_output_directory(), folder_paths.get_input_directory(), body.get('file'))
        except (ValueError, TypeError, AttributeError, OSError) as error:
            return web.json_response(dict(error=str(error)), status=400)
        return web.json_response(result or dict(unavailable=True), headers={'Cache-Control': 'no-store'})

    @server.routes.post('/freevideo/storyboard/check')
    async def check_route(request):
        """{frame, cards: [card id], people}: face scores and warnings for a kept picture, before it is filmed."""
        guarded(request)
        try:
            body = await request.json()
            result = await asyncio.to_thread(check_kept, folder_paths.get_output_directory(), folder_paths.get_input_directory(),
                                             body.get('frame'), body.get('cards'), body.get('people'))
        except (ValueError, TypeError, KeyError, OSError) as error:
            return web.json_response(dict(error=str(error)), status=400)
        return web.json_response(result or dict(unchecked=True), headers={'Cache-Control': 'no-store'})

    @server.routes.post('/freevideo/storyboard/look')
    async def look_route(request):
        """{frame, cards, people, words}: the picture reader's check of a kept picture (people, hands, placing, clothes,
        pose). It uses the graphics card, so it is refused while anything renders."""
        guarded(request)
        service = getattr(server, '_freevideo_prompt_vlm', None)
        running, pending = server.prompt_queue.get_current_queue()
        if service is None:
            return web.json_response(dict(error='The picture reader is not available in this installation.'), status=409)
        if running or pending:
            return web.json_response(dict(error='The picture reader uses the graphics card: ask again when nothing is rendering.'), status=409)
        try:
            body = await request.json()
            result = await asyncio.to_thread(look_kept, service, folder_paths.get_output_directory(), folder_paths.get_input_directory(),
                                             body.get('frame'), body.get('cards'), body.get('people'), body.get('words'))
        except ValueError as error:
            words = {'busy': 'The picture reader is busy with another job; try again in a moment.',
                     'model_missing': 'The picture reader is not installed yet (Settings, prompt helper).'}
            return web.json_response(dict(error=words.get(str(error), str(error))), status=409)
        except (TypeError, KeyError, OSError, RuntimeError) as error:
            return web.json_response(dict(error=str(error)), status=400)
        return web.json_response(result, headers={'Cache-Control': 'no-store'})

    @server.routes.post('/freevideo/storyboard/keep')
    async def keep_route(request):
        guarded(request)
        try:
            body = await request.json()
            result = await asyncio.to_thread(keep, folder_paths.get_output_directory(), folder_paths.get_input_directory(), body.get('file'),
                                             'chest' if body.get('crop') == 'chest' else None)
        except (ValueError, TypeError, OSError) as error:
            return web.json_response(dict(error=str(error)), status=400)
        return web.json_response(result, headers={'Cache-Control': 'no-store'})
