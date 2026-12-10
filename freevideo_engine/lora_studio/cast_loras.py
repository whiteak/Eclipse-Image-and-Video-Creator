"""@Name loads a LoRA: when a video request carries a cast card's pictures, the LoRA linked to that card joins the
request, and its trigger words go in front of the prompt.

The creation panel already sends each mentioned card's pictures as references marked with the card id
(comfy_assets: reference['cast']). LoRA Studio keeps card id -> LoRA in <input>/lora-studio/links.json. Done at the
node, so the creation panel, the editor and the Agent all get it, and the panel's own LoRA list is left as the user set it.
"""
import json
import logging
import re
from pathlib import Path

log = logging.getLogger(__name__)


def cast_ids(media):
    if not isinstance(media, dict):
        return []
    seen = []
    for row in media.get('references') or ():
        identity = row.get('cast') if isinstance(row, dict) else None
        if isinstance(identity, str) and identity not in seen:
            seen.append(identity)
    return seen


def read_links(input_directory):
    try:
        value = json.loads((Path(input_directory) / 'lora-studio' / 'links.json').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


# Which still starts a shot: a face close-up for talking or pushing in, waist-up for walking or turning. As a first
# frame Scarlett scored 0.80-0.92 on Jason's face checker, against 0.69 with the same still as a reference.
_CLOSE = re.compile(r'\b(close[- ]?up|push(?:es|ing)? in|portrait|face|talk|talks|talking|speak|speaks|speaking|says?|'
                    r'saying|whisper|sing|sings|singing|laugh|laughs|smile|smiles|smiling|cries|crying|looks? at)\b', re.I)
_WAIST = re.compile(r'\b(walk|walks|walking|turn|turns|turning|dance|dances|dancing|run|runs|running|wave|waves|'
                    r'waving|gesture|gestures|stride|strides|steps?|moves?|moving|medium shot|waist)\b', re.I)


def shot_of(text):
    text = text if isinstance(text, str) else ''
    return 'close' if _CLOSE.search(text) else 'waist' if _WAIST.search(text) else 'default'


def film(text):
    """Whether a prompt is a film shot's (agent.drama writes them in the structured form)."""
    # With cast cards the prompt opens on subject_definitions and the story moves to detailed_description (drama.ref2va):
    # reading only the first form missed every carded film shot, so each started from the card's full-body backdrop
    # still and "chest up" and close-ups came out wide (7 Sins promo, 6 Dec 2026).
    # The LoRA's trigger words are put in front of the prompt first (extend runs before recipe), so the sections are
    # looked for anywhere, never only at the start: "jmsclnt man, subject_definitions: ..." still started from the still.
    if not isinstance(text, str):
        return False
    return 'integrated_multimodal_description:' in text or ('\ndetailed_description:' in text and 'summary:' in text)


def recipe(text, media, width, height, *, folders=None):
    """(text, media, width, height) with the first linked card's recipe applied: its words after the prompt, its
    size, and a still of the card as the first frame when the request has none. Nothing changes without a recipe."""
    ids = cast_ids(media)
    if not ids:
        return text, media, width, height
    if folders is None:
        import folder_paths as folders
    links = read_links(folders.get_input_directory())
    link = next((links[i] for i in ids if isinstance(links.get(i), dict)
                 and (links[i].get('first_frames') or links[i].get('prompt_suffix') or links[i].get('size'))), None)
    if link is None:
        return text, media, width, height
    shot = shot_of(text)  # from the user's words, before the card's own are added
    suffix = link.get('prompt_suffix')
    if isinstance(suffix, str) and isinstance(text, str) and film(text) and 'the frame stays chest-up' in text:
        # A chest-up film shot (agent.drama.CLOSE_RETENTION): the card's outfit words keep only what the frame shows,
        # or "over-knee boots" pulls the camera back to knees-up (7 Dec 2026).
        from ..agent.drama import above_chest
        suffix = above_chest(suffix) or ''
    elif isinstance(suffix, str) and isinstance(text, str) and film(text):
        # A shot_size film shot (agent.drama.SHOT_SIZES, found by its hold sentence): the same trim for its frame.
        from ..agent.drama import SHOT_SIZES, visible_only
        size = next((v for v in SHOT_SIZES.values() if v['hold'] in text), None)
        if size is not None:
            suffix = visible_only(suffix, size) or ''
    from ..agent.drama import UNDRESSED
    if isinstance(text, str) and film(text) and UNDRESSED in text:
        suffix = None   # an 18+ shot: the card's wardrobe words stay out (agent.drama.undressed)
    if isinstance(suffix, str) and suffix and isinstance(text, str) and suffix.lower() not in text.lower():
        text = '%s %s' % (text.rstrip().rstrip('.') + '.', suffix)
    size = link.get('size')
    # The card's size and stills are for its own shape: a request of another shape (a 16:9 film with a portrait card)
    # keeps its size and starts without the still, or the take comes out the card's shape and the next shot can't join it.
    same_shape = True
    if isinstance(size, list) and len(size) == 2 and all(type(v) is int and 256 <= v <= 2048 for v in size):
        shape = lambda w, h: (w > h) - (w < h)
        same_shape = shape(*size) == shape(width, height)
        if same_shape:
            width, height = size
    # A wide request with a tall card starts from the card's wide stills when it has them ("first_frames_wide").
    frames = (link.get('first_frames') if same_shape else link.get('first_frames_wide') if width > height else None) or {}
    if film(text):
        # A film shot is set somewhere: started from the card's still on its grey studio backdrop, four of five tall solo
        # shots opened on the backdrop and morphed into the set over 1.2-1.7 s, too long to trim (3 Dec 2026). The LoRA
        # holds the face without it, as in wide films (0.74-0.80).
        frames = {}
    if isinstance(media, dict) and 'first' not in media and isinstance(frames, dict) and frames:
        name = frames.get(shot) or frames.get('default') or next(iter(frames.values()))
        root = Path(folders.get_input_directory()).resolve()
        path = (root / str(name)).resolve()
        try:
            path.relative_to(root)
        except ValueError:
            path = None
        if path is not None and path.is_file():
            media = dict(media, first=str(path))
            log.info('[Eclipse] @mention starts the %s shot from the card still %s', shot, name)
        else:
            log.warning('[Eclipse] The first-frame still of a cast card is missing: %s', name)
    return text, media, width, height


def extend(text, media, loras, *, folders=None, check=None):
    """(text, loras) with the linked LoRAs of the cards in `media` added. Nothing changes when no card is linked,
    when a linked file is gone (logged), or when the same file is already in the request."""
    ids = cast_ids(media)
    if not ids:
        return text, loras
    if folders is None:
        import folder_paths as folders
    links = read_links(folders.get_input_directory())
    wanted = [links[identity] for identity in ids if isinstance(links.get(identity), dict)]
    if not wanted:
        return text, loras
    result = list(loras or [])
    have = {str(Path(row['path']).resolve()) for row in result if isinstance(row, dict) and row.get('path')}
    names = set(folders.get_filename_list('loras'))
    words = []
    for link in wanted:
        name, strength = link.get('lora'), link.get('strength', 1.0)
        if not isinstance(name, str) or name not in names or type(strength) not in (int, float) or not strength:
            if name:
                log.warning('[Eclipse] The LoRA linked to a cast card is not in the LoRA folder any more: %s', name)
            continue
        path = str(Path(folders.get_full_path_or_raise('loras', name)).resolve())
        if path in have:
            continue
        if check is not None:
            check(path)
        start = link.get('start_step', 0)
        result.append({'path': path, 'strength': float(strength),
                       **({'start_step': start} if type(start) is int and 0 < start <= 32 else {})})
        have.add(path)
        try:
            from ..lora_triggers import get_trigger_words
            trigger = get_trigger_words(name, folders=folders)
        except Exception:
            trigger = None
        if not trigger:
            # The words LoRA Studio linked with the card, for a file that carries none (an ai-toolkit step checkpoint).
            trigger = link.get('trigger_words') or link.get('trigger')
        if isinstance(trigger, str) and trigger.strip():
            words.append(trigger.strip())
        log.info('[Eclipse] @mention loads LoRA %s at %.2f', name, strength)
    if words and isinstance(text, str):
        from ..lora_triggers import prepend_words
        for phrase in reversed(words):
            text = prepend_words(text, phrase)
    return text, result
