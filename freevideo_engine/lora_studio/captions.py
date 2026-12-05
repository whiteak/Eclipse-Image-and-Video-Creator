"""Training captions and likeness checks, written as questions for the installed prompt model (Qwen3-VL).

A subject LoRA learns what the captions leave out (so lettering on an object is always written out, or the trigger
word becomes the text on its sign): the trigger word comes to mean everything that is in every picture
but never named. So a character caption names the pose, framing, expression, clothes, place and light, and never the
face, hair or body; an object caption names the setting and never the object's own look. A style caption is the
opposite: it names the content and never the style.
"""
import json
import re

SYSTEM = ('You write short training captions for image LoRA datasets. Answer with the caption only: one line, '
          'plain English, comma-separated phrases, no quotes, no lists, no preface.')

_RULES = {
    'subject_character': (
        'Describe this photo for a training caption in 12 to 35 words. Name the camera angle and framing (for example '
        'full body, close-up, three-quarter view, from behind), the pose and action, the facial expression, '
        '{clothes}the background and place, and the lighting. Call a plain backdrop by the colour you actually see. '
        'Do NOT describe the person\'s face, facial features, eye colour, skin tone, hair colour, hairstyle, age, '
        'ethnicity, body shape or name: refer to them only as "the {cls}". Leave out filler such as "no movement" or '
        '"neutral pose".'),
    'subject_object': (
        'Describe this photo for a training caption in 12 to 35 words. Name the camera angle and framing, what the '
        'object is resting on or who is holding or using it, the background and place, and the lighting. Write out '
        'any readable words or numbers on the object exactly (for example: the sign reading LUNA). Apart from that '
        'lettering, do NOT describe the object\'s own colour, shape, material, logo or brand: refer to it only as '
        '"the {cls}".'),
    'style': (
        'Describe the content of this picture for a training caption in 15 to 40 words: the subject, what is '
        'happening, the setting, the composition and the time of day. Do NOT mention the art style, medium, '
        'technique, colour palette, rendering, brushwork or artist.'),
}

DRIFT_SYSTEM = 'You compare pictures carefully and answer only with JSON.'
DRIFT_QUESTION = {
    'character': ('Image 1 is the reference person. Is image 2 the same person? Judge only identity: the face, facial '
                  'features, hair, skin tone, age and body; ignore pose, angle, expression, lighting{clothes}. Be strict: '
                  'give 9 or 10 only when the face is clearly visible in both pictures and every feature matches. If the '
                  'face in image 2 is hidden, turned away or too small to judge, give at most 7 and say "face not '
                  'visible". A different person with similar hair or clothes gets 3 or less. '
                  'Return {{"score": <0-10, 10 = certainly the same person>, "differences": "<the main differences, '
                  'under 25 words, or none>"}}.'),
    'object': ('Image 1 is the reference object. Is image 2 the same object? Judge shape, proportions, colours, '
               'materials and markings; ignore angle, background and lighting. Return {{"score": <0-10, 10 = exactly '
               'the same object>, "differences": "<the main differences, under 25 words, or none>"}}.'),
    'style': ('Image 1 shows the reference art style. Is image 2 in the same style? Judge medium, line work, colour '
              'palette, texture and rendering; ignore the subject. Return {{"score": <0-10, 10 = the same style>, '
              '"differences": "<the main differences, under 25 words, or none>"}}.'),
}
DRIFT_LIMIT = 6  # Scores below this are flagged as drifted.

_QUOTES = re.compile(r'^[\s"\'`]+|[\s"\'`]+$')
_PREFACE = re.compile(r'^(?:caption|here is (?:the|a) caption|training caption)\s*[:\-]\s*', re.IGNORECASE)


def mode_key(kind, mode):
    if kind == 'style' or mode == 'style':
        return 'style'
    return 'subject_object' if kind == 'object' else 'subject_character'


def caption_question(kind, mode, class_word, vary_clothes=False):
    key = mode_key(kind, mode)
    # A fixed outfit is part of the character, so it is never named: the trigger word learns it with the face. When the
    # clothes change between pictures they are named, so the trigger word does not take any one outfit.
    clothes = 'the clothes, ' if vary_clothes else ''
    if not vary_clothes and key == 'subject_character':
        return _RULES[key].format(cls=class_word or 'person', clothes='').replace(
            'Do NOT describe', 'Do NOT describe the clothes, or')
    return _RULES[key].format(cls=class_word or ('person' if kind == 'character' else 'object'), clothes=clothes)


def clean(text):
    """One caption line from the model's answer: no quotes, no preface, no trailing full stop, single spaces."""
    text = ' '.join(str(text or '').split())
    text = _PREFACE.sub('', _QUOTES.sub('', text))
    return text.rstrip('.').strip()


# Shot words a crop's caption must not keep from how the prompt model saw it: "full body" on a head-and-shoulders crop
# teaches the trigger word the wrong thing. Angles ("three-quarter view") are kept: a crop has the same angle.
_SHOT = re.compile(r'\b(?:an?\s+)?(?:(?:extreme\s+)?close[- ]up(?:\s+(?:shot|portrait|view))?|full[- ]body(?:\s+(?:shot|view|portrait))?|'
                   r'full[- ]length(?:\s+(?:shot|view|portrait))?|(?:medium|wide|long|establishing)\s+shot|'
                   r'chest[- ]up(?:\s+shot)?|waist[- ]up(?:\s+shot)?|head[- ]to[- ]toe|from head to (?:toe|feet)|'
                   r'(?:both\s+)?(?:feet|shoes)\s+visible|whole body(?:\s+visible)?)\b', re.IGNORECASE)
CROP_FRAMING = {'face': 'Close-up portrait, head and shoulders', 'half': 'Medium shot from the waist up'}


def fix_framing(caption, crop):
    """A face crop's caption names its own framing and drops the shot words the prompt model gave it, which often
    still calls a crop of a full-body picture "full body" (29 of Scarlett's 32 crops)."""
    lead = CROP_FRAMING.get(crop)
    if not lead or not caption:
        return caption
    for known in CROP_FRAMING.values():  # already fixed once: fixing again changes nothing
        if caption.lower().startswith(known.lower()):
            caption = caption[len(known):].lstrip(' ,')
    phrases = []
    for phrase in caption.split(','):
        phrase = ' '.join(_SHOT.sub(' ', phrase).split())
        phrase = re.sub(r'^(?:of|with|in)\s+', '', phrase, flags=re.IGNORECASE)
        if phrase and phrase.lower() not in ('shot', 'view', 'portrait'):
            phrases.append(phrase[0].lower() + phrase[1:] if phrase[1:2].islower() else phrase)
    return ', '.join([lead] + phrases)


# Words that introduce what a sign says ("the sign reading LUNA", "a plate that says BAR 14").
_READS = r'(?:reading|reads|read|says|saying|spelling|spells|lettering|letters|words?)'


def names_lettering(caption, lettering):
    """True when the caption already writes out the lettering as what the sign says: the whole words, in quotes or
    within a few words after "reading", "says", "the words" and the like. A bare match is not enough: "a bar with stools"
    does not write out a sign reading BAR, and "barrier" or "Luna Park" must not stand in for BAR or LUNA."""
    words = r'\s+'.join(re.escape(w) for w in (lettering or '').split())
    if not words:
        return True
    whole = r'(?<![\w])%s(?![\w])' % words
    quoted = r'["\'\u201c\u2018]\s*%s\s*["\'\u201d\u2019]' % words
    after = r'\b%s\b(?:\W+\w+){0,3}?\W+%s' % (_READS, whole)
    return bool(re.search(quoted, caption, re.IGNORECASE) or re.search(after, caption, re.IGNORECASE))


def with_trigger(caption, trigger, class_word='', kind='character', mode='subject', lettering=''):
    """The caption as written to the .txt file: the trigger word first, then the class word for a subject set.

    `lettering` is what an object's sign or markings read (the set's Lettering field). It is added to every caption
    that does not already say it, so the trigger word never comes to mean the text: the caption model alone did not
    write it out (PC test, 4 Dec 2026), and the trigger word then appeared on the building's sign."""
    caption = clean(caption)
    lettering = (lettering or '').strip().strip('"')
    if lettering and not names_lettering(caption, lettering):
        caption = '%s, the lettering reading "%s"' % (caption, lettering) if caption else 'the lettering reading "%s"' % lettering
    trigger = (trigger or '').strip()
    if not trigger:
        return caption
    lead = trigger if (mode == 'style' or kind == 'style' or not class_word) else '%s %s' % (trigger, class_word.strip())
    if caption.lower().startswith(trigger.lower()):
        return caption
    # "the woman ..." reads better as "ohwx woman ..." than "ohwx woman, the woman ...".
    if class_word and caption.lower().startswith('the %s' % class_word.lower()):
        return lead + caption[len('the %s' % class_word):]
    return '%s, %s' % (lead, caption) if caption else lead


def drift_question(kind, vary_clothes=False):
    return DRIFT_QUESTION['style' if kind == 'style' else kind].format(
        clothes=' and clothes' if vary_clothes else '')


def parse_drift(answer):
    """{'score': 0-10 or None, 'differences': str} from an ask answer (its 'json' or 'text')."""
    value = answer.get('json') if isinstance(answer, dict) else None
    if value is None:
        text = answer.get('text', '') if isinstance(answer, dict) else str(answer or '')
        match = re.search(r'\{.*\}', text, re.DOTALL)
        try:
            value = json.loads(match.group(0)) if match else None
        except ValueError:
            value = None
        if value is None:
            number = re.search(r'\b(10|[0-9])(?:\.\d+)?\b', text)
            return dict(score=float(number.group(0)) if number else None, differences=clean(text)[:200])
    if not isinstance(value, dict):
        return dict(score=None, differences='')
    score = value.get('score')
    try:
        score = max(0., min(10., float(score)))
    except (TypeError, ValueError):
        score = None
    return dict(score=score, differences=clean(value.get('differences', ''))[:200])


def suggest_trigger(name):
    """A rare token from a name: lower-case letters with the vowels thinned, so it is not an everyday word."""
    letters = re.sub(r'[^a-z]', '', (name or '').lower())
    if not letters:
        return 'sks'
    head, rest = letters[0], re.sub(r'[aeiou]', '', letters[1:])
    token = (head + rest)[:6]
    if len(token) < 3:
        token = (letters + 'xq')[:4]
    return token + 'v'


# A LoRA repeats what most of its pictures share: Scarlett's sat down in shots that said standing because too many of
# her training pictures were seated (2 Dec 2026). (words, share above which it is a habit, what the LoRA will do, cure)
HABITS = (
    (r'\b(sitting|seated|sits|sat)\b', .25, 'show them sitting', 'tend to sit them down in every shot', 'Keep seated pictures to about one in ten'),
    (r'\b(lying|reclining|lies)\b', .25, 'show them lying down', 'tend to lay them down', 'Keep these to one or two'),
    (r'\b(kneeling|crouching|squatting)\b', .25, 'show them kneeling or crouching', 'tend to put them low in every shot', 'Keep these to one or two'),
    (r'\b(smil\w*|laugh\w*|grin\w*)\b', .6, 'show them smiling or laughing', 'smile in every shot', 'Add neutral and serious pictures'),
    (r'\barms? (?:firmly )?crossed\b', .25, 'have the arms crossed', 'cross the arms in every shot', 'Keep these to one or two'),
)
_CLOSE = re.compile(r'\b(close[- ]up|head and shoulders|portrait)\b', re.I)
_FULL = re.compile(r'\b(full[- ]body|full[- ]length|whole body|head to (?:feet|toe|shoes))\b', re.I)


def habits(rows):
    """Warnings for a character set whose captions show one pose, expression or framing in too many pictures. `rows`
    are the training pictures; pictures without a caption and close-ups cut from other pictures are not counted."""
    texts = [str(row.get('caption') or '') for row in rows if row.get('caption') and 'face_crop' not in (row.get('notes') or ())]
    if len(texts) < 6:
        return []
    found = []
    for pattern, share, what, will, cure in HABITS:
        count = sum(1 for text in texts if re.search(pattern, text, re.I))
        if count >= 3 and count > share * len(texts):
            found.append('%d of %d pictures %s: the LoRA will %s. %s, or exclude some.' % (count, len(texts), what, will, cure))
    close = sum(1 for text in texts if _CLOSE.search(text))
    if close > .7 * len(texts):
        found.append('%d of %d pictures are close-ups: add waist-up and full-body pictures, or the LoRA will not learn the body and clothes.' % (close, len(texts)))
    elif not any(_FULL.search(text) for text in texts):
        found.append('No picture is captioned as full body: add two or three, or wide shots will guess the body and clothes.')
    return found
