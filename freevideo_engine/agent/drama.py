"""A screenplay in, a finished short drama out: the reference director loop for agents.

    ./freevideo agent drama plan film.json             # preview prompts and take counts
    ./freevideo agent drama start film.json            # start a durable film
    ./freevideo agent drama get ID --since 1 --wait 25
    ./freevideo agent drama sheet ID SHOT              # review the takes of one shot
    ./freevideo agent drama choose ID SHOT --take 2
    ./freevideo agent drama reshoot ID SHOT --note "..."
    ./freevideo agent drama finish ID                  # join the chosen takes
    ./freevideo agent drama cancel ID

The screenplay is structured (characters, shots, lines), so a planner model only
has to decide what happens. This module writes the H3 prompts, links shots that
continue each other, asks the local VLM to score every shot against its own
description, retakes weak shots with new seeds (with the shots that continue
from them), keeps the best take of each and assembles the cut.
"""
import json
import re
import time

from . import spec as specs
from ..chain_plan import CONTINUE_SECONDS, BLOCK_SECONDS

EXAMPLE = {
    'title': '末班车', 'name': 'the-last-train', 'aspect': '9:16', 'quality': 'light',
    'style': 'Live-action, cinematic, rainy night in a modern Chinese city, teal and amber light',
    'characters': {'lin': {'name': 'the young woman', 'look': 'in her twenties with shoulder-length black hair, a '
                           'mustard-yellow raincoat over a white shirt, carrying a small brown leather suitcase',
                           'voice': 'soft, clear'}},
    'shots': [
        {'id': 'platform', 'seconds': 6, 'framing': 'vertical medium-wide shot of an empty elevated platform',
         'action': 'Lin runs in through shallow puddles and stops under a flickering lamp, catching her breath and '
                   'looking up at the departure board.', 'camera': 'The camera tracks her with small amplitude, then '
         'holds still.', 'lines': [{'who': 'lin', 'line': '还来得及吗？', 'how': 'says breathlessly'}],
         'sound': 'Heavy rain on the platform roof, splashing footsteps, the buzz of the lamp.'},
        {'id': 'arrival', 'seconds': 10, 'continue': True, 'framing': 'vertical medium close-up',
         'action': 'A train headlight sweeps across Lin\'s face; the wind of the arriving train lifts her wet hair and '
                   'her worry turns into a relieved smile.', 'camera': 'The camera pushes in slowly toward her face.',
         'lines': [{'who': 'lin', 'line': '来了。', 'how': 'says quietly'}],
         'sound': 'A rising rumble and screech of brakes, a rush of wind, a pneumatic hiss.'},
        {'id': 'window', 'seconds': 6, 'framing': 'vertical medium shot inside a night subway car',
         'action': 'Lin sits by the rain-streaked window with the suitcase on her knees, watching city lights '
                   'slide past.', 'camera': 'The camera pushes in slowly to her profile.',
         'lines': [{'who': 'lin', 'line': '再见了。', 'how': 'says softly'}],
         'sound': 'The hum of the subway, rain tapping on glass.'},
    ],
    'review': {'min_score': 7, 'retakes': 1, 'frames': 6},
    'transition': 'crossfade', 'transition_seconds': .4,
}


class Screenplay(ValueError):
    """All validation problems; the string remains the first legacy message."""
    def __init__(self, problems):
        self.problems = problems if isinstance(problems, list) else [{'path': '', 'message': problems}]
        super().__init__(self.problems[0]['message'])


CAPTIONED = 3  # the score of a take with unwanted captions
BRAND = re.compile(r'[\w][\w .-]{0,79}')  # screenplay.brand: a brand preset's folder name
SCENE = re.compile(r"[\w][\w .'-]{0,63}")   # shot.scene: a short name for the place ("kitchen", "rooftop bar")
CARD = re.compile(r'c[0-9a-f]{12}')  # characters.<key>.card names a cast library card
# How a shot carries its cast cards. Change these after the reference tests; nothing else needs to.
# Each person is two pictures: one sheet of every view (made by the cast library when the card has none), then
# the face close-up. A continuing shot with several people has no room for two each: it carries one picture a person.
# screenplay.cast_pictures: which of a card's pictures a shot with several carded people carries. 'sheet' (the default):
# the sheet of every view and the face. 'photos': the face, a second photo and the front view, as the Ensemble shot does
# (ensemble.card_pictures), which held two faces at 0.85 and 0.73 where films on the sheet scored 0.41-0.61 (2 Dec 2026).
CAST_PICTURES = ('sheet', 'photos')
PHOTO_ORDER = ('face', 'other', 'front')
FACE_ORDER = ('face', 'front', 'three_quarter')  # the one picture standing for a person, then any other label, in card order
MAX_VOICES = 3      # voice clips per shot, the model limit
MAX_REFERENCES = 32
MAX_BEATS = 24      # beats of a screenplay outline


def check(play, single_seconds=BLOCK_SECONDS):
    """Validate every independent field, mutating only missing shot ids.

    single_seconds: the longest shot this machine generates at once, which bounds a shot that carries pictures."""
    problems = []

    def problem(path, message):
        problems.append(dict(path=path, message=message))

    def validate(function, *args, **kwargs):
        try:
            function(*args, **kwargs)
        except specs.SpecError as error:
            problems.extend(error.errors)
        except (TypeError, ValueError, OverflowError):
            problem(args[1] if len(args) > 1 else '', 'must contain valid JSON field values')

    if not isinstance(play, dict) or not isinstance(play.get('shots'), list) or not 1 <= len(play['shots']) <= 40:
        problem('/shots', 'A screenplay needs 1 to 40 shots')
    if not isinstance(play, dict):
        raise Screenplay(problems)
    characters = play.get('characters', {})
    if not isinstance(characters, dict):
        problem('/characters', 'must be an object')
        characters = {}
    for key, person in characters.items():
        path = '/characters/' + str(key).replace('~', '~0').replace('/', '~1')
        if not isinstance(key, str) or not key:
            problem(path, 'character names must be non-empty strings')
        elif '\x00' in key:
            problem(path, 'character names cannot contain NUL')
        if not isinstance(person, dict):
            problem(path, 'must be an object')
            continue
        for field in ('name', 'look', 'voice', 'language'):
            if field in person:
                validate(specs._text, person[field], path + '/' + field, 20000, empty=True)
        if 'card_voice' in person and type(person['card_voice']) is not bool:
            problem(path + '/card_voice', 'must be true or false')
        if 'card' in person and (not isinstance(person['card'], str) or not CARD.fullmatch(person['card'])):
            problem(path + '/card', 'must be a cast card ID like c0123456789ab')
    for field in ('title', 'style', 'music', 'score', 'language'):
        if field in play:
            validate(specs._text, play[field], '/' + field, 20000, empty=True)
    for field in ('camera_look', 'accent'):
        if field in play:
            validate(specs._text, play[field], '/' + field, 1000, empty=True)
    if 'name' in play and (not isinstance(play['name'], str) or not specs.SLUG.fullmatch(play['name'])):
        problem('/name', 'must be a short project name')
    from .schema import LOOKS, TRANSITIONS
    if 'transition' in play and play['transition'] not in TRANSITIONS:
        problem('/transition', 'must be one of: %s' % ', '.join(TRANSITIONS))
    if 'look' in play and play['look'] not in LOOKS:
        problem('/look', 'must be one of: %s' % ', '.join(LOOKS))
    if 'keep_lengths' in play and type(play['keep_lengths']) is not bool:
        problem('/keep_lengths', 'must be true or false')
    if 'letterbox' in play and type(play['letterbox']) is not bool:
        problem('/letterbox', 'must be true or false')
    if 'match_skin' in play and type(play['match_skin']) is not bool:
        problem('/match_skin', 'must be true or false')
    if 'skin_shine' in play and type(play['skin_shine']) is not bool:
        problem('/skin_shine', 'must be true or false')
    if 'finish_sound' in play and type(play['finish_sound']) is not bool:
        problem('/finish_sound', 'must be true or false')
    if 'phone' in play and play['phone'] not in PHONE_STYLES:
        problem('/phone', 'must be one of: %s' % ', '.join(PHONE_STYLES))
    # The brand preset whose end card, look and sound finish the joined film (finish.py); a folder name, never a path.
    if 'cast_pictures' in play and play['cast_pictures'] not in CAST_PICTURES:
        problem('/cast_pictures', 'must be one of: %s' % ', '.join(CAST_PICTURES))
    if 'master' in play and play['master'] not in ('1080p', '4k', '4k-quick', 'off'):
        problem('/master', 'must be one of: 1080p, 4k, 4k-quick, off')
    if 'brand' in play and (not isinstance(play['brand'], str) or not BRAND.fullmatch(play['brand'])):
        problem('/brand', 'must be the name of a brand preset')
    # Word-by-word captions drawn on the branded film (film_captions.py); "captions" above is about the takes themselves.
    if 'caption_style' in play and play['caption_style'] not in CAPTION_STYLES:
        problem('/caption_style', 'must be one of: %s' % ', '.join(CAPTION_STYLES))
    if 'end_card_motion' in play and play['end_card_motion'] not in END_CARD_MOTIONS:
        problem('/end_card_motion', 'must be one of: %s' % ', '.join(END_CARD_MOTIONS))
    if 'app_line' in play:
        validate(specs._text, play['app_line'], '/app_line', 60, empty=True)
    if 'transition_seconds' in play and (type(play['transition_seconds']) not in (int, float)
                                         or not 1 / 24 <= play['transition_seconds'] <= 3):
        problem('/transition_seconds', 'must be between 1/24 and 3 seconds')
    if 'continuity' in play:
        if not isinstance(play['continuity'], dict):
            problem('/continuity', 'must be an object of text by character name, and optionally "set"')
        else:
            for key, text in play['continuity'].items():
                validate(specs._text, text, '/continuity/' + str(key).replace('~', '~0').replace('/', '~1'), 20000, empty=True)
    if 'outline' in play:
        # The story the user confirms before shooting: beats in order, each what happens and why.
        outline = play['outline']
        beats = outline.get('beats') if isinstance(outline, dict) else None
        if not isinstance(beats, list) or not 1 <= len(beats) <= MAX_BEATS or set(outline) - {'beats'}:
            problem('/outline', 'must be {"beats": [{"what", "why"}]} with 1 to %d beats' % MAX_BEATS)
        else:
            for j, beat in enumerate(beats):
                path = '/outline/beats/%d' % j
                if not isinstance(beat, dict) or set(beat) - {'what', 'why'} or not isinstance(beat.get('what'), str):
                    problem(path, 'must be {"what": what happens, "why": what causes it}')
                    continue
                validate(specs._text, beat['what'], path + '/what', 500)
                if 'why' in beat:
                    validate(specs._text, beat['why'], path + '/why', 500, empty=True)
    scenes = play.get('blocking', {})
    if not isinstance(scenes, dict):
        problem('/blocking', 'must be an object of text by scene name')
        scenes = {}
    for key, text in scenes.items():
        path = '/blocking/' + str(key).replace('~', '~0').replace('/', '~1')
        if not isinstance(key, str) or not SCENE.fullmatch(key):
            problem(path, 'scene names must be short names')
        validate(specs._text, text, path, 20000, empty=True)
    if 'captions' in play:
        validate(specs._bool, play['captions'], '/captions')
    if 'quality' in play and (not isinstance(play['quality'], str) or play['quality'] not in specs.QUALITY):
        problem('/quality', 'must be one of ' + ', '.join(specs.QUALITY))
    # Check aspect and megapixels independently before their combined canvas.
    if 'aspect' in play:
        aspect = play['aspect']
        match = re.fullmatch(r'(\d{1,3}):(\d{1,3})', aspect) if isinstance(aspect, str) else None
        if not match or not int(match[1]) or not int(match[2]):
            problem('/aspect', 'must be like "16:9", "9:16" or "1:1"')
    if 'megapixels' in play:
        validate(specs._number, play['megapixels'], '/megapixels', .1, 16)
    if not any(p['path'] in ('/aspect', '/megapixels') for p in problems):
        validate(specs.canvas_size, {key: play[key] for key in ('aspect', 'megapixels') if key in play})
    if 'seconds' in play:
        validate(specs._number, play['seconds'], '/seconds', 1.625, 60.)
    names = set()
    for i, shot in enumerate(play.get('shots', []) if isinstance(play.get('shots'), list) else []):
        path = '/shots/%d' % i
        if not isinstance(shot, dict):
            problem(path, '/shots/%d must be an object' % i)
            continue
        shot.setdefault('id', 'shot-%d' % (i + 1))
        if not isinstance(shot['id'], str) or not specs.SLUG.fullmatch(shot['id']) or shot['id'] in names:
            problem(path + '/id', '/shots/%d/id must be a unique short name' % i)
        if isinstance(shot['id'], str):
            names.add(shot['id'])
        if 'screen' in shot:
            _check_screen(shot, path, problem, validate)
        elif not any(isinstance(shot.get(key), str) and shot[key].strip() for key in ('action', 'idea', 'prompt')) and not shot.get('cuts'):
            problem(path, '/shots/%d needs action, idea, prompt or cuts' % i)
        _check_laid(shot, path, problem, validate)
        if shot.get('continue') and i and isinstance(play['shots'][i - 1], dict) and (
                play['shots'][i - 1].get('over') is not None or 'screen' in play['shots'][i - 1]):
            problem(path + '/continue', 'cannot continue a shot that is laid over another one (over or screen)')
        if shot.get('continue') and i == 0:
            problem(path + '/continue', '/shots/0 cannot continue a previous shot')
        if 'continue' in shot:
            validate(specs._bool, shot['continue'], path + '/continue')
        # A scene is a short name for the place; it no longer needs a blocking entry (11 Dec 2026): shots with the same
        # scene share one storyboard set across cuts (storyboard.set_plan).
        if 'scene' in shot and (not isinstance(shot['scene'], str) or not SCENE.fullmatch(shot['scene'])):
            problem(path + '/scene', 'must be a short name for the place')
        for field in ('action', 'idea', 'prompt', 'camera', 'framing', 'sound', 'music', 'blocking'):
            if field in shot:
                validate(specs._text, shot[field], path + '/' + field, 20000, empty=True)
        if 'shot_size' in shot:
            if shot['shot_size'] not in SHOT_SIZES:
                problem(path + '/shot_size', 'must be one of %s' % ', '.join(SHOT_SIZES))
            elif size_conflict(shot):
                problem(path + '/shot_size', 'says %s but the framing words say %s; keep one'
                        % (shot['shot_size'], size_conflict(shot)))
        if 'continuity' in shot:
            if not isinstance(shot['continuity'], dict):
                problem(path + '/continuity', 'must be an object of text by character name, and optionally "set"')
            else:
                for key, text in shot['continuity'].items():
                    validate(specs._text, text, path + '/continuity/' + str(key).replace('~', '~0').replace('/', '~1'), 20000, empty=True)
        for field, low, high in (('takes', 1, 8), ('seed', 0, specs.MAX_SEED)):
            if field in shot:
                validate(specs._int, shot[field], path + '/' + field, low, high)
        if 'seconds' in shot:
            validate(specs._number, shot['seconds'], path + '/seconds', 1.625, 60.)
        # A continuing shot starts from the previous one and may add reference pictures, never a first frame.
        if shot.get('first') is not None and (shot.get('continue') or shot.get('references')):
            problem(path, 'first is exclusive with continue and references')
        # Continuing a shot, or one longer than one 15 s block, needs two-pass text generation.
        seconds = shot.get('seconds', play.get('seconds'))
        long = isinstance(seconds, (int, float)) and not isinstance(seconds, bool) and seconds > 15
        if ((shot.get('continue') or long) and play.get('quality') in specs.QUALITY
                and not specs.QUALITY[play['quality']][0] and all(p['path'] != '/quality' for p in problems)):
            problem('/quality', '"light" or "medium" (two-pass) when a shot continues another or is longer than 15 s')
        over = (isinstance(seconds, (int, float)) and not isinstance(seconds, bool) and seconds > single_seconds)
        if over and (shot.get('first') is not None or shot.get('references') and not shot.get('continue')):
            problem(path + '/seconds', 'at most %d with a first frame or references on this machine' % single_seconds)
        elif over and not shot.get('continue') and _carded(play, shot):
            # Cast cards travel as references, which one generation (at most single_seconds) carries.
            problem(path + '/seconds', 'at most %d on this machine when a character in the shot has a cast card '
                    '(a following shot with continue=true carries the same people further)' % single_seconds)
        if shot.get('first') is not None:
            validate(specs.media_item, shot['first'], path + '/first', image=True)
        # The last frame (storyboard end picture): where a shot that changes something must end.
        if shot.get('last') is not None:
            if shot.get('continue'):
                problem(path + '/last', 'a continuing shot cannot also have a last frame')
            else:
                validate(specs.media_item, shot['last'], path + '/last', image=True)
        if 'references' in shot:
            refs = shot['references']
            if not isinstance(refs, list) or len(refs) > 32:
                problem(path + '/references', 'must be a list of at most 32 items')
            elif shot.get('continue') and len(refs) > specs.CONTINUED_PICTURES:
                problem(path + '/references', 'at most %d pictures when the shot continues' % specs.CONTINUED_PICTURES)
            if isinstance(refs, list):
                for j, ref in enumerate(refs):
                    validate(specs.media_item, ref, path + '/references/%d' % j, image=bool(shot.get('continue')))
                    if shot.get('continue') and not specs.still_picture(ref):
                        problem(path + '/references/%d' % j, 'must be a picture when the shot continues')
        if 'cast' in shot:
            if not isinstance(shot['cast'], list):
                problem(path + '/cast', 'must be a list of character names')
            else:
                for j, key in enumerate(shot['cast']):
                    if not isinstance(key, str) or key not in characters:
                        problem(path + '/cast/%d' % j, 'must name a character')
        if 'cuts' in shot:
            _check_cuts(shot, path, characters, seconds, problem, validate)
        lines = shot.get('lines', [])
        if not isinstance(lines, list):
            problem(path + '/lines', 'must be a list')
            continue
        for j, line in enumerate(lines):
            line_path = path + '/lines/%d' % j
            if not isinstance(line, dict):
                problem(line_path, 'must be an object')
                continue
            if not isinstance(line.get('who'), str) or line['who'] not in characters:
                problem(line_path + '/who', '/shots/%d/lines/%d/who must name a character' % (i, j))
            validate(specs._text, line.get('line'), line_path + '/line', 20000)
            for field in ('how', 'language'):
                if field in line:
                    validate(specs._text, line[field], line_path + '/' + field, 20000, empty=True)
    screens = play.get('screens', [])
    if not isinstance(screens, list) or len(screens) > MAX_SCREENS:
        problem('/screens', 'must be a list of at most %d screen shots' % MAX_SCREENS)
        screens = []
    for j, item in enumerate(screens):
        path = '/screens/%d' % j
        if not isinstance(item, dict) or 'screen' not in item:
            problem(path, 'must be a screen shot: {id, screen, over, ...}')
            continue
        if not isinstance(item.get('id'), str) or not specs.SLUG.fullmatch(item['id']) or item['id'] in names:
            problem(path + '/id', 'must be a unique short name')
        else:
            names.add(item['id'])
        _check_screen(item, path, problem, validate)
        _check_laid(item, path, problem, validate)
        if not isinstance(item.get('over'), str):
            problem(path + '/over', 'must name the shot this screen is shown over')
    # What each laid shot plays over: a filmed shot of its own picture and sound, and a line it has.
    rows = [s for s in (play.get('shots') if isinstance(play.get('shots'), list) else []) if isinstance(s, dict)]
    hosts = {s.get('id'): s for s in rows if s.get('over') is None and 'screen' not in s}
    laid = [('/shots/%d' % i, s) for i, s in enumerate(play.get('shots') or []) if isinstance(s, dict)]
    laid += [('/screens/%d' % j, s) for j, s in enumerate(screens) if isinstance(s, dict)]
    for path, item in laid:
        over = item.get('over')
        if over is None:
            continue
        host = hosts.get(over) if isinstance(over, str) else None
        if host is None or over == item.get('id'):
            problem(path + '/over', 'must name a filmed shot of this film that is not itself laid over another')
            continue
        line = item.get('line')
        if type(line) is int and line > len(host.get('lines') or ()):
            problem(path + '/line', 'must be a line of shot "%s" (it has %d)' % (over, len(host.get('lines') or ())))
    if problems:
        raise Screenplay(problems)
    return play


MAX_SCREENS = 40
# How a phone-shaped screen is shown (phone_frame.py): as a phone over the shot, in a studio, face on with a push in, or
# flat on a blurred copy of itself (none). A screenplay's "phone" sets every screen; a screen shot's own wins.
PHONE_STYLES = ('scene', 'studio', 'hero', 'none')
CAPTION_STYLES = ('highlight', 'box', 'single', 'off')   # film_captions.STYLES and off
END_CARD_MOTIONS = ('fade', 'sweep', 'wipe')            # card_motion.REVEALS
SCREEN_ONLY = ('lines', 'cast', 'continue', 'cuts', 'first', 'last', 'references', 'idea', 'prompt')
LAID_NOT = ('lines', 'continue', 'cuts')


def _check_screen(shot, path, problem, validate):
    """A screen shot shows a recording or picture the user made (an app screen, a product shot) instead of a filmed take:
    {"file": input path} or a saved work {"library": id}, with start and end seconds of a recording."""
    source = shot['screen']
    if isinstance(source, str):
        source = {'file': source}
    if not isinstance(source, dict) or len([k for k in ('file', 'library') if k in source]) != 1 or set(source) - {'file', 'library', 'start', 'end'}:
        problem(path + '/screen', 'must be a recording or picture file name, or {"file", "start", "end"}')
        return
    name = source.get('file', source.get('library'))
    if not isinstance(name, str) or not name.strip() or len(name) > 4096 or '\x00' in name:
        problem(path + '/screen', 'must name a recording or picture file')
        return
    if 'file' in source:
        from ..comfy_assets import media_kind
        try:
            kind = media_kind(name)
        except ValueError:
            kind = None
        if kind not in ('video', 'image'):
            problem(path + '/screen', 'must be a video recording or a picture (mp4, mov, webm, png, jpg…)')
    for key in ('start', 'end'):
        if key in source:
            validate(specs._number, source[key], path + '/screen/' + key, 0., 3600.)
    if all(type(source.get(k)) in (int, float) for k in ('start', 'end')) and source['end'] <= source['start']:
        problem(path + '/screen/end', 'must be after start')
    if 'phone' in shot and shot['phone'] not in PHONE_STYLES:
        problem(path + '/phone', 'must be one of: %s' % ', '.join(PHONE_STYLES))
    tap = shot.get('tap', False)
    if not (tap is False or (isinstance(tap, list) and len(tap) == 2 and all(type(v) in (int, float) and 0 <= v <= 1 for v in tap))):
        problem(path + '/tap', 'must be [x, y], where a finger taps as shares of the picture (0 to 1), or false')
    for key in SCREEN_ONLY:
        if shot.get(key):
            problem(path + '/' + key, 'is not used on a screen shot: it shows the recording, not a filmed take')


def _check_laid(shot, path, problem, validate):
    """A shot laid over another (over: that shot's id) shows only its picture there, while the other shot's sound plays on:
    line (1 = its first line) starts it as that line starts, at adds seconds, show is how long it stays."""
    if shot.get('over') is not None and not isinstance(shot['over'], str):
        problem(path + '/over', 'must name the shot it is shown over')
    laid = shot.get('over') is not None or 'screen' in shot
    for key in ('phone', 'tap'):
        if key in shot and 'screen' not in shot:
            problem(path + '/' + key, 'goes with screen')
    for key in ('line', 'at', 'show'):
        if key in shot and not laid:
            problem(path + '/' + key, 'goes with over or screen')
    if 'line' in shot:
        validate(specs._int, shot['line'], path + '/line', 1, 40)
    if 'at' in shot:
        validate(specs._number, shot['at'], path + '/at', 0., 60.)
    if 'show' in shot:
        validate(specs._number, shot['show'], path + '/show', .5, 60.)
    if 'insert' in shot:
        validate(specs._bool, shot['insert'], path + '/insert')
    if shot.get('over') is not None and 'screen' not in shot:
        for key in LAID_NOT:
            if shot.get(key):
                problem(path + '/' + key, 'is not used on a shot laid over another: only its picture is shown')


def laid_over(shot):
    """Whether a screenplay shot is shown over another shot (picture only) rather than as a clip of its own."""
    return isinstance(shot, dict) and (shot.get('over') is not None or 'screen' in shot)


def _check_cuts(shot, path, characters, seconds, problem, validate):
    """Numbered cuts inside one generation: each starts at "at" seconds (the first at 0), strictly later than the one before."""
    cuts = shot['cuts']
    if not isinstance(cuts, list) or not 1 <= len(cuts) <= 8:
        problem(path + '/cuts', 'must be a list of 1 to 8 cuts')
        return
    last = None
    for j, cut in enumerate(cuts):
        here = '%s/cuts/%d' % (path, j)
        if not isinstance(cut, dict):
            problem(here, 'must be an object')
            continue
        for key in cut:
            if key not in CUT_FIELDS:
                problem(here + '/' + key, 'is not a cut field (%s)' % ', '.join(CUT_FIELDS))
        at = cut.get('at', 0 if j == 0 else None)
        if isinstance(at, bool) or not isinstance(at, (int, float)) or at < 0 or (j == 0 and at != 0):
            problem(here + '/at', 'must be the second the cut starts (0 for the first cut)')
        elif last is not None and at <= last:
            problem(here + '/at', 'must be later than the cut before')
        elif isinstance(seconds, (int, float)) and not isinstance(seconds, bool) and at >= seconds:
            problem(here + '/at', 'must be before the end of the shot (%s s)' % seconds)
        else:
            last = at
        for field in ('framing', 'action', 'camera'):
            if field in cut:
                validate(specs._text, cut[field], here + '/' + field, 20000, empty=True)
        if not any(isinstance(cut.get(k), str) and cut[k].strip() for k in ('action', 'framing')):
            problem(here, 'needs an action or framing')
        for k, line in enumerate(cut.get('lines', []) if isinstance(cut.get('lines', []), list) else [None]):
            if not isinstance(line, dict) or line.get('who') not in characters:
                problem('%s/lines/%d' % (here, k), 'must be a line from a named character')
            else:
                validate(specs._text, line.get('line'), '%s/lines/%d/line' % (here, k), 20000)


CUT_FIELDS = ('at', 'framing', 'action', 'camera', 'lines')


def _stamp(seconds):
    whole = int(seconds)
    return '%02d:%02d.%03d' % (whole // 60, whole % 60, round((seconds - whole) * 1000))


def _mentions(text, word):
    """Whole-word, case-insensitive match; a blank word never matches."""
    word = (word or '').strip()
    return bool(word) and re.search(r'(?<!\w)' + re.escape(word) + r'(?!\w)', text, re.I) is not None


# "Scarlett faces James, who is off screen" names James without putting him in the picture: a name followed closely,
# in the same sentence, by one of these is not in the shot (he was placed in her close-up and counted as a second face).
OFF_SCREEN = re.compile(r'\b(off[- ]?screen|off[- ]?camera|out of (the )?(frame|shot|view|sight)|unseen|not in (the )?(frame|shot)|'
                        r'behind the camera|past the camera)\b', re.I)


def _in_picture(text, word):
    """Whether `word` is mentioned in the text at least once without being called off screen right after."""
    word = (word or '').strip()
    if not word:
        return False
    for found in re.finditer(r'(?<!\w)' + re.escape(word) + r'(?!\w)', text, re.I):
        after = text[found.end():found.end() + 60]
        # Up to three small words may come between ("James said, off camera" cast James into a one-person shot and
        # sent it to the two-person model, 3 Dec 2026); only words of speaking count, so "James looks off camera" keeps James in the picture.
        if not re.match(r"(?:\s+(?:just|has|had|said|says|spoke|speaks|called|calls|asked|asks|answered|answers|replied|replies|whispered|whispers|did|does|told|tells|her|him|them)){0,3}\s*[,(]?\s*(who|standing|sitting|waiting)?\s*(is|are|stands|sits|waits|remains|stays)?\s*"
                        r"(just|still|somewhere)?\s*" + '(?:' + OFF_SCREEN.pattern + ')', after, re.I):
            return True
    return False


NAMED_FIELDS = ('action', 'idea', 'prompt', 'framing', 'blocking')   # where a cast name puts someone in the shot


def cast(play, shot):
    """Characters in this shot, speakers first, in order of appearance: those the shot lists in `cast` and whoever
    speaks; without a list, whoever speaks or is mentioned in the shot's written text or its cuts (plan 5.2)."""
    order = [line['who'] for line in shot.get('lines', [])]
    cuts = [cut for cut in shot.get('cuts') or () if isinstance(cut, dict)]
    order += [line['who'] for cut in cuts for line in cut.get('lines') or () if isinstance(line, dict) and 'who' in line]
    action = ' '.join(text for text in [*(shot.get(k) for k in NAMED_FIELDS), *(c.get(k) for c in cuts for k in ('action', 'framing'))]
                      if isinstance(text, str))
    listed = [key for key in shot.get('cast') or [] if isinstance(key, str)]
    if listed:
        # A shot's own "cast" is its whole cast (with whoever speaks in it): a shot listing only Scarlett still got
        # James from a sentence that mentioned him, and went to the two-person model (3 Dec 2026).
        order += [key for key in play.get('characters', {}) if key in listed]
        return list(dict.fromkeys(order))
    order += [key for key, person in play.get('characters', {}).items()
              if _in_picture(action, person.get('name', key)) or _in_picture(action, key)]
    return list(dict.fromkeys(order))


def _carded(play, shot):
    """Whether check() can already see a cast card on someone in this shot; malformed fields are reported elsewhere."""
    try:
        return any(isinstance(play['characters'][key].get('card'), str) for key in cast(play, shot))
    except (AttributeError, KeyError, TypeError):
        return False


def needs_machine_limit(play):
    """Whether check() would refuse this film at the 15 s default but might accept it at this machine's own limit."""
    for shot in play['shots']:
        seconds = shot.get('seconds', play.get('seconds'))
        if (isinstance(seconds, (int, float)) and not isinstance(seconds, bool) and seconds > BLOCK_SECONDS
                and (shot.get('first') is not None
                     or not shot.get('continue') and (shot.get('references') or _carded(play, shot)))):
            return True
    return False


SHOWN_TEXT = re.compile(r'["“「][^"”」]+["”」]')


def _cap(name):
    """A name as written, with its first letter upper-case: 'Old Ren' stays 'Old Ren'."""
    return name[:1].upper() + name[1:]


PAPER = re.compile(r'\b(note|letter|paper|card|sign|screen|book|poster|message|menu|map)\b', re.I)
# Words that bring other people into a shot; without them the cast is alone (a bar or a street otherwise fills with strangers).
CROWD = re.compile(r'\b(crowd|people|guests?|patrons?|customers?|strangers?|passers?-?by|extras?|others|staff|waiters?|waitress|'
                   r'bartenders?|barman|driver|security|friends?|couples?|audience|dancers?|everyone)\b', re.I)   # not "someone": "sees someone off camera" brings nobody in


# A shot whose words ask for a strong feeling keeps it; every other shot with people is asked for a quiet, living face.
BIG_FEELING = re.compile(r'\b(laugh\w*|grin\w*|beam\w*|scream\w*|shout\w*|yell\w*|cr(y|ies|ying)|sob\w*|weep\w*|furious|rage\w*|'
                         r'terrified|horrified|shock\w*|gasp\w*|ecstatic|overjoyed|cheer\w*|roar\w*)\b', re.I)
NATURAL_FACES = ('The acting is natural and understated: relaxed faces with soft, steady eyes that '
                 'blink naturally, small changes of expression that come and go, and a relaxed mouth.')
# A laugh played big threw the head back and opened the mouth wide: the teeth came out wrong and the face stopped being
# the person's ("Scarlett's teeth looked weird, I don't think it looked like Scarlett when she was laughing", 2 Dec 2026).
# The acting line alone lost to the script's own words ("laughs out loud, her head tipping back": mouth wide, teeth a
# flat band, eyes shut, a different woman), so the words themselves are made small before the model reads them.
LOUD = ((re.compile(r'\b(bursts?|burst) (out |into )?(laughing|laughter)\b', re.I), 'laughs softly'),
        (re.compile(r'\b(roars?|howls?|shrieks?|cackles?|guffaws?)( with laughter)?\b', re.I), 'laughs softly'),
        (re.compile(r'\blaugh(s|ing)? (out loud|loudly|hard|wildly|uncontrollably|hysterically)\b', re.I), r'laugh\1 softly'),
        (re.compile(r',?\s*(with )?(her|his|their|the) head (tipping|tips|tipped|tilting|tilts|thrown|falling|falls|rocking|rocks) back\b[^,.;]*', re.I), ''),
        (re.compile(r',?\s*(and )?(throws?|throwing|tips?|tipping|tilts?|tilting) (her|his|their) head back\b[^,.;]*', re.I), ''),
        (re.compile(r'\b(mouth|jaw) (wide open|open wide|dropping open|drops open|falls open)\b', re.I), 'lips parted'))


# "laughs softly" still gave a wide open smile with every tooth showing and the eyes squeezed shut for the whole shot:
# mouth and teeth normal, but "a similar woman rather than Scarlett" (0.59 against 0.83 in the picture, 3 Dec 2026).
# The laugh is written as what the face does: lips together, eyes open.
QUIET_LAUGH = 'smiles with lips together and eyes open, a quiet laugh only in the breath and shoulders'
LAUGH = ((re.compile(r'\blaughs?( softly| quietly)?( along)? with (her|him|them)\b', re.I), r'smiles with \3, lips together and eyes open'),
         (re.compile(r'\blaughs?( softly| quietly| gently| a little| lightly)?\b', re.I), QUIET_LAUGH),
         (re.compile(r'\blaughing( softly| quietly| gently)?\b', re.I), 'smiling with lips together and eyes open'),
         (re.compile(r'\b(grins?|beams?)( widely| broadly| from ear to ear)?\b', re.I), 'smiles with lips together'),
         (re.compile(r'\b(grinning|beaming)\b', re.I), 'smiling with lips together'))


def small(text):
    """A shot's action with its big laughs made small: a wide-open laugh or a head thrown back costs the face its
    likeness, whatever the acting line says beside it."""
    for pattern, new in LOUD + LAUGH:
        text = pattern.sub(new, text)
    return re.sub(r'\s+([,.;])', r'\1', re.sub(r'  +', ' ', text))


SMALL_FEELING = ('The feeling is played small and real: the head stays level and the face stays '
                 'toward the camera, the lips stay together or barely part with the teeth hardly seen, and the eyes stay '
                 'open and bright the whole time, never squeezed shut. A laugh is a closed-lip smile and a quiet breath.')
# Notes on a finished promo (2 Dec 2026): a speaker flicked her neck as she began, another waited before his line for
# no reason, and a woman glanced away during a push-in on her. Each is asked for in plain positive words, unless the
# shot's own words ask for the opposite (a pause before the line, a look somewhere).
WAITS = re.compile(r'\b(paus\w*|beat|waits?|waiting|hesitat\w*|silence|silent|after a moment|a moment|then (says|speaks|answers|replies)|'
                   r'before (speaking|answering|she speaks|he speaks|they speak)|finally)\b', re.I)
LOOKS_AWAY = re.compile(r'\b(glanc\w*|look(s|ing)? (away|down|up|over|out|back|around|at|to|toward|towards|past)|turn(s|ing)?|gaz\w* (at|out|toward|towards)|'
                        r'fac(es|ing) (?!the camera|the lens|us\b)|'
                        r'watch\w*|stares? (at|out)|eyes (on|to|toward|towards|follow))\b', re.I)
PUSH_IN = re.compile(r'\b(push(es|ing)? in|zoom(s|ing)? in|doll(y|ies) in|moves? (in|closer)|closes? in|creeps? in|slow push)\b', re.I)
# Steady is not stiff ("still has to look natural, not like a cardboard cutout"): the head faces one way through the
# line, and the face stays alive with blinks, breathing and small expressions.
SPEAKS_AT_ONCE = ('%s %s speaking at once as the shot opens and faces the same way through the whole line, relaxed and '
                  'alive: natural blinks, easy breathing and small changes of expression while speaking.')
STEADY_GAZE = '%s %s a steady gaze on the camera for the whole shot.'
# Cast who only listen while someone else speaks held so still beside a talking waiter that the shot did not look
# natural (Jason, 3 Dec 2026): the steady, understated acting line reads as stillness on someone with nothing to do.
# Asked for as a mood ("react naturally: small glances, a slight nod") it added only 15% movement: the model took looking
# at the speaker as the whole action. Concrete beats at a time in the line are what a video model acts out.
# People who talk to each other looked into the lens instead of at each other (Jason, 3 Dec 2026): nothing said who
# to look at, the card photos are all front on, and the acting line for a big feeling asked for the face "toward the
# camera". A shot with two or more cast and a line now says where the eyes go, unless its own words already do.
# Asked only for "three-quarter view", heads turned on into near profile (turn 1.5 to 2.5 in the first test, 3 Dec 2026),
# where no face score holds: the bodies stay angled to the camera and only the heads turn, never side-on.
EYE_LINE = ('%s talk to each other, not to the camera: whoever speaks looks at the other, who looks back at them. '
            'Their bodies stay angled toward the camera and only the heads turn partly toward each other, so both faces '
            'are seen in three-quarter view with both eyes visible, never side-on in profile, and nobody looks into the lens.')
# The script guide used to ask two-person shots to face the camera, so scripts say "faces to the camera": in a shot
# where two or more talk, those words are what EYE_LINE replaces, so they are turned toward the others and do not count
# as the shot directing the eyes itself.
TO_CAMERA = re.compile(r'\b(?P<verb>(?:fac(?:e|es|ing)(?: turned)?)|turn(?:s|ed|ing)?|look(?:s|ing)?|gaz(?:e|es|ing)|eyes)'
                       r'(?P<to>\s+(?:(?:in)?to|toward|towards|at|on))?\s+(?:the )?(?:camera|lens)(?: at a slight angle)?\b', re.I)


def off_camera(text, many=False):
    """A conversation shot's words with their asks to face the camera turned toward the other people (TO_CAMERA)."""
    if not text:
        return text

    def other(hit):
        verb, others = hit.group('verb'), ('the others' if many else 'the other person')
        if verb.lower().startswith('facing'):
            return verb + ' partly toward each other'
        if verb.lower().startswith('fac') and hit.group('to'):
            return verb + ' turned partly toward each other'     # "faces to the camera": their faces
        if verb.lower().startswith('fac'):
            return verb + ' ' + others             # "she faces the camera"
        return verb + ' toward ' + others
    return TO_CAMERA.sub(other, text)


EYE_LINE_MANY = ('%s are in one conversation, not talking to the camera: everyone looks at whoever is speaking. The '
                 'bodies stay angled toward the camera and only the heads turn partly toward the speaker, so the faces '
                 'are seen in three-quarter view with both eyes visible, never side-on in profile, and nobody looks into the lens.')
def _names(play, key):
    """The words a script may use for a character: its name, the name's first word, and its key."""
    name = str(play.get('characters', {}).get(key, {}).get('name') or key)
    return list(dict.fromkeys(w for w in (name, name.split()[0] if name.split() else '', key) if w))


def sides_of_scene(play, scene):
    """{character key: 'left' | 'right'} for a scene: from the scene's blocking, else from the first shot of the scene
    with two or more cast whose words (action, blocking) give them a side. {} when nothing says; a side is never guessed."""
    from .screen import side_of
    if not isinstance(scene, str) or not scene:
        return {}
    blocking = play.get('blocking') if isinstance(play.get('blocking'), dict) else {}
    texts = [blocking.get(scene)] if isinstance(blocking.get(scene), str) and blocking[scene].strip() else []
    texts += [' '.join(str(shot.get(k) or '') for k in ('blocking', 'action')) for shot in play.get('shots') or ()
              if isinstance(shot, dict) and shot.get('scene') == scene and len(cast(play, shot)) > 1]
    for text in texts:
        found = {}
        for key in play.get('characters', {}):
            side = next((side_of(text, word) for word in _names(play, key)
                         if len(word) >= 3 and re.search(r'(?<!\w)%s(?!\w)' % re.escape(word), text, re.I)
                         and side_of(text, word)), None)
            if side:
                found[key] = side
        if found:
            return found
    return {}


def _speakers(play, shot):
    characters = play.get('characters', {})
    return [line['who'] for row in (shot.get('cuts') or [shot]) for line in row.get('lines') or ()
            if isinstance(line, dict) and line.get('who') in characters]


def partner(play, index):
    """For a single (one cast member) in a scene: the other character who speaks in this shot, or in the nearest shot
    before or after it in the same scene. None when there is none (a monologue, a line to the viewer)."""
    shots = play.get('shots') or []
    shot = shots[index] if 0 <= index < len(shots) and isinstance(shots[index], dict) else None
    if shot is None or not shot.get('scene'):
        return None
    people = cast(play, shot)
    if len(people) != 1:
        return None
    others = [key for key in _speakers(play, shot) if key != people[0]]
    if others:
        return others[0]
    for distance in range(1, len(shots)):
        for j in (index - distance, index + distance):
            if 0 <= j < len(shots) and isinstance(shots[j], dict) and shots[j].get('scene') == shot['scene']:
                others = [key for key in _speakers(play, shots[j]) if key != people[0]]
                if others:
                    return others[0]
    return None


# A single in a conversation said nothing of where the other person stood, so the two singles' eyes did not meet and a
# push-in single stared into the lens (11 Dec 2026, from the coverage spec). Names only: Eclipse never guesses gender.
SINGLE_EYE_LINE = ('%(me)s talks with %(them)s, who is off screen to the %(side)s. %(me)s looks just past the %(side)s side '
                   'of the lens at %(them)s, head turned partly toward screen %(side)s in three-quarter view with both eyes '
                   'visible, never into the lens and never side-on. %(me)s is framed slightly %(own)s of centre, with open '
                   'space on the %(side)s.')


def single_eye_line(play, shot):
    """The eye-line line for a partnered single whose scene says who stands where, else None."""
    shots = play.get('shots') or []
    index = next((i for i, s in enumerate(shots) if s is shot), None)
    if index is None:
        index = next((i for i, s in enumerate(shots) if isinstance(s, dict) and s.get('id') and s.get('id') == shot.get('id')), None)
    if index is None or shot.get('cuts'):
        return None
    them = partner(play, index)
    people = cast(play, shot)
    if them is None or len(people) != 1:
        return None
    sides = sides_of_scene(play, shot.get('scene'))
    me = people[0]
    if sides.get(me) not in ('left', 'right') or sides.get(them) not in ('left', 'right') or sides[me] == sides[them]:
        return None
    characters = play.get('characters', {})
    return SINGLE_EYE_LINE % dict(me=_cap(characters[me].get('name') or me), them=_cap(characters[them].get('name') or them),
                                  side=sides[them], own=sides[me])


# Shots asked for as "close-up, head and shoulders" came out full figure and standing (3 Dec 2026, a tall film whose
# solo shots started from the card's full-length still): the framing is said once more as something that holds.
CLOSE_FRAMING = re.compile(r'\b(extreme close[- ]?up|close[- ]?up|head and shoulders|head-and-shoulders|tight shot)\b', re.I)
MEDIUM_FRAMING = re.compile(r'\b(medium shot|medium close[- ]?up|waist[- ]?up|mid shot)\b', re.I)
# The camera brief (Jason, 6 Dec 2026: "we need a new camera briefing"): the script's framing and camera words said in
# a camera crew's terms (lens, where the frame cuts, height, movement), straight after the framing at the head of the
# prompt. Loose words alone ("chest up", "still camera") came out wide and drifting in the 7 Sins promo.
# Framing only (Jason, 7 Dec 2026: "no look preset to any video, it should be dictated by prompts"): where the frame
# cuts and the lens length; no apertures or depth of field, which are a look the script's own words decide.
LENSES = (
    (re.compile(r'\bextreme close[- ]?up\b', re.I),
     'Shot on a 100mm lens at eye level: the frame holds only the eyes and mouth (or the one small object).'),
    (re.compile(r'\b(medium close[- ]?up|chest[- ]?up)\b', re.I),
     'Shot on an 85mm lens at eye level: the frame runs from mid-chest to just above the head, chest-up and no wider, the eyes on the upper third.'),
    (re.compile(r'\b(close[- ]?up|head and shoulders|head-and-shoulders|tight shot)\b', re.I),
     'Shot on an 85mm lens at eye level: the frame runs from just below the shoulders to just above the head, head and shoulders and no wider, the eyes on the upper third.'),
    (re.compile(r'\b(medium full|knees[- ]?up|cowboy)\b', re.I),
     'Shot on a 35mm lens at chest height: the frame runs from the knees to just above the head, knees-up and no wider.'),
    (re.compile(r'\b(medium shot|medium two[- ]?shot|waist[- ]?up|mid shot)\b', re.I),
     'Shot on a 50mm lens at chest height: the frame runs from the waist to just above the head, waist-up and no wider.'),
    (re.compile(r'\b(wide|full[- ]?(body|length|shot)|establishing)\b', re.I),
     'Shot on a 24-35mm wide lens at chest height: the whole body is in frame with room above the head and below the feet.'),
    (re.compile(r'\b(detail|insert)\b', re.I),
     'Shot on a 100mm macro lens: one object fills the frame.'),
)
MOVES = (
    (re.compile(r'\b(still camera|locked[- ]?off|static|tripod|no camera movement)\b', re.I),
     'The camera is locked off on a tripod: no pan, no tilt, no zoom, no push, and the framing never changes.'),
    (PUSH_IN,
     'The camera makes one slow, smooth dolly push-in, ending only slightly closer than it starts; it never pulls back or widens.'),
    (re.compile(r'\b(track(s|ing)? back(wards?)?|backward track|leads? (her|him|them))\b', re.I),
     'The camera dollies smoothly backward at walking pace in front of the subject, keeping the same framing all the way; the subject really walks toward it.'),
    (re.compile(r'\b(track(s|ing)?|follow(s|ing)?|dolly)\b', re.I),
     'The camera moves smoothly on a dolly, keeping the same framing all the way.'),
)


# The look of the picture (Jason's "D" camera briefing, 6 Dec 2026): a modern digital cinema image, said in every live-
# action shot unless the script asks otherwise. Film grain, neon tubes and bulb-ringed mirrors read retro.
CAMERA_LOOKS = {
    'digital': ('Shot on a modern large-sensor digital cinema camera, clean crisp high-definition image with no film '
                'grain, wide dynamic range with clean controlled highlights, neutral white balance and true-to-life skin '
                'tones, rich but detailed shadows, soft diffused modern lighting from large sources.'),
}
# Look presets (Jason, 7 Dec 2026: "presets are fine, but they should be options not defaults"): chosen per film as
# camera_look '<key>', never on by itself. Each is the words said in every shot (and in the storyboard pictures,
# web/look_presets.js holds the same words), the light grade the joined film gets unless a film look is picked
# (film_look.PRESETS), and a music style the page offers for the film score.
LOOK_PRESETS = {
    # Light, colour and contrast only, never a time of day or a place (7 Dec 2026 test: "daylight" moved a bar scene to a
    # daytime window): the script's set and style say where and when.
    'commercial': dict(
        name='Clean commercial', grade='modern', music='modern, bright and confident, light electronic pulse',
        words=('Clean commercial look: crisp high-definition detail, bright soft even light, neutral white balance, '
               'true-to-life colours and natural skin tones, soft controlled highlights on the skin, gentle contrast.')),
    'night': dict(
        name='Premium night (low-key)', grade='night', music='sleek late-night electronic, deep bass, slow groove',
        words=('Premium low-key look: light only from the scene\'s own lamps and screens, deep true blacks with pools of '
               'shadow, controlled highlights, rich natural colour, faces lit softly and clearly.')),
    'luxury': dict(
        name='Luxury', grade='luxury', music='elegant and minimal, soft piano and strings, slow tempo',
        words=('Luxury look: high contrast with rich deep blacks, one sculpted soft key light shaping the face from the '
               'side with a gentle fall into shadow, glossy reflections on polished surfaces, a refined palette of '
               'blacks, golds and creams.')),
    'lifestyle': dict(
        name='Warm lifestyle', grade='lifestyle', music='warm acoustic guitar and light percussion, easy and upbeat',
        words=('Warm lifestyle look: warm golden light on the faces, inviting honey-toned colour, glowing natural skin, '
               'soft low contrast, open bright shadows.')),
    'documentary': dict(
        name='Natural documentary', grade='none', music='soft ambient piano, understated and honest',
        words=('Natural documentary look: plain available light as the place really has it, true-to-life muted colour, '
               'low contrast, natural matte skin, a slightly handheld camera with small natural movement.')),
    'social': dict(
        name='Social phone style', grade='social', music='upbeat modern pop beat, punchy and short',
        words=('Social phone look: a bright, flat, evenly lit image like a modern smartphone camera, vivid saturated '
               'colour, sharp detail everywhere with little background blur, casual and authentic.')),
    'classic': dict(
        name='Classic film', grade='classic', music='warm orchestral strings, emotional and timeless',
        words=('Classic film look: shot on 35mm colour negative film, visible fine film grain, soft creamy highlight '
               'roll-off, gently faded blacks, warm amber-tinted colour, slightly softer detail.')),
    'mono': dict(
        name='Black and white', grade='mono', music='sparse solo piano, moody and dramatic',
        words=('Black and white look: a monochrome image with deep blacks, bright clean whites and a full range of greys, '
               'strong shaped light, timeless and dramatic.')),
}
CAMERA_LOOKS.update({key: preset['words'] for key, preset in LOOK_PRESETS.items()})
# Off by default (Jason, 6 Dec 2026: "a clear start and let the prompt guide the look"): the script's own words set
# the look; camera_look 'digital', a LOOK_PRESETS key or the script's own words bring one in for a film.
CAMERA_LOOK = 'off'
# A style that already says how the picture looks: a preset is then left out, so the two never fight (film_warnings).
LOOK_WORDS = re.compile(r'\b(light\w*|lit|glow\w*|shadows?|colou?r\w*|grade[ds]?|grading|grain\w*|film|35 ?mm|16 ?mm|lens\w*|'
                        r'camera|contrast\w*|warm\w*|cool|golden|amber|teal|neon|moody|monochrome|black and white|b&w|'
                        r'sepia|saturat\w*|desaturat\w*|cinematic|glossy|matte|high[- ]key|low[- ]key|vintage|retro)\b', re.I)


def preset_of(play):
    """The look preset the film picked (a LOOK_PRESETS key), or None."""
    chosen = str(play.get('camera_look') or '').strip().lower()
    return chosen if chosen in LOOK_PRESETS else None


def preset_skipped(play):
    """Why the film's look preset is left out ('animated' or the style's own look words), or None when it is used."""
    if preset_of(play) is None:
        return None
    style = play.get('style') or ''
    if NOT_LIVE.search(style):
        return 'animated'
    words = list(dict.fromkeys(hit.group(0).lower() for hit in LOOK_WORDS.finditer(style)))
    return ', '.join('"%s"' % w for w in words[:4]) if words else None


def preset_grade(play):
    """The film look the joined film gets when the script picks none: its look preset's grade, else 'none'."""
    key = preset_of(play)
    return LOOK_PRESETS[key]['grade'] if key and not preset_skipped(play) else 'none'
# Night keeps its dark (the office of "Your Night, Handled" came out evenly lit like day): the even large-source light of
# the digital look gives way to the scene's own sources.
NIGHT = re.compile(r'\b(night\w*|dusk|after dark|midnight|evening|moonlit|candle\w*)\b', re.I)
NIGHT_LIGHT = ('It is night: the light comes only from the scene\'s own sources (lamps, screens, windows, city glow), '
               'with deep true blacks and pools of shadow, never evenly lit like day.')
NOT_LIVE = re.compile(r'\b(anim\w*|cartoon|anime|illustrat\w*|2d|3d render|pixar|claymation|stop[- ]motion|watercolou?r|'
                      r'painted|sketch\w*|comic)\b', re.I)


def camera_look(play, shot=None):
    """The picture look said in every shot: the script's camera_look ('digital', 'off' or its own words), else the default
    for live action; nothing for an animated or drawn style. An accent (one small light colour) comes after it."""
    chosen = play.get('camera_look')
    if chosen is None:
        chosen = '' if NOT_LIVE.search(play.get('style') or '') else CAMERA_LOOK
    chosen = str(chosen or '').strip()
    text = '' if chosen.lower() in ('', 'off', 'none') or preset_skipped(play) else CAMERA_LOOKS.get(chosen.lower(), chosen)
    shot = shot or {}
    place = ' '.join(str(x or '') for x in (play.get('style'), shot.get('set'), (shot.get('continuity') or {}).get('set')
                                            if isinstance(shot.get('continuity'), dict) else '', shot.get('action')))
    if text and NIGHT.search(place) and preset_of(play) != 'night':   # Premium night says its own night light
        text += ' ' + NIGHT_LIGHT
    accent = str(play.get('accent') or '').strip().rstrip('.')
    if accent:
        text = (text + ' ' if text else '') + 'Colour accent: %s, kept small and soft in the background.' % accent
    return text.strip()


def camera_brief(framing, camera):
    """The camera brief for a shot's framing and camera words (LENSES, MOVES): '' when neither is recognised."""
    parts = []
    lens = next((brief for pattern, brief in LENSES if pattern.search(framing or '')), None)
    if lens:
        parts.append(lens)
    move = next((brief for pattern, brief in MOVES if pattern.search(camera or '')), None)
    if move:
        parts.append(move)
    return ' '.join(parts)


HOLD_CLOSE = ('The framing stays this close for the whole shot: the head and shoulders fill the frame, and the camera '
              'never pulls back to show the body, legs or feet.')
HOLD_MEDIUM = ('The framing stays waist-up for the whole shot: the camera never pulls back to show the legs or feet.')
HOLD_CHEST = ('The framing stays chest-up for the whole shot: the camera never pulls back to show the waist, legs or feet.')
# A close shot's setting is a blurred background, and nobody "stands" in it: on 8 Dec 2026 the same chest-up film shot
# (Scarlett, seed 111) came out mid-thigh up with "stands at the counter" and the card's full outfit words (face 20% of
# the frame height), and chest-up for the whole take with "is at a modern bar, the counter softly blurred behind her"
# and only the neckline described (face 31%). Rendering at the high level instead changed nothing.
STANDING = re.compile(r'\b(?:stands|is standing)\b(?=\s+(?:at|by|behind|beside|near|against|in front of)\b)', re.I)
CLOSE_SET = 'The setting is only a softly blurred background behind the face.'
CHEST_FRAMING = re.compile(r'\b(medium close[- ]?up|chest[- ]?up)\b', re.I)

# Opt-in shot sizes (Jason, 8 Dec 2026): the close-up fix above, extended. A one-person shot with "shot_size" says where
# the frame cuts, holds it, and names only the clothes that frame can show (the card and continuity keep the full facts;
# wider shots of the same film still name them). Absent, or on shots with two or more people, cuts, a continuation or a
# raw prompt, nothing changes. Chest-up and close-ups keep their own proven path (close_framed, CLOSE_SET).
FOOTWEAR = (r'boots?|heels?|stilettos?|shoes?|sneakers?|trainers?|sandals?|pumps|loafers|feet|foot|ankles?|calf|calves|'
            r'\d{2,3}\s?cm|\d\s?(?:ft|foot|feet)|\d\s?\'|tall|height|full[- ]length|floor[- ]length|ankle[- ]length|hem|hemline')
SHOT_SIZES = {
    'medium_waist': dict(
        framing='medium shot, waist-up',
        lens='Shot on a 50mm lens at chest height: the frame runs from the waist to just above the head, waist-up and no wider.',
        hold='The framing stays waist-up for the whole shot: the knees, legs and feet are never in frame.',
        hidden=re.compile(r'\b(?:' + FOOTWEAR + r'|legs?|thighs?|knees?(?![- ]length)|stockings?|tights|hosiery|very short|over[- ]knee)\b', re.I),
        lengths=True),
    'medium_long_thigh': dict(
        framing='medium long shot, mid-thigh up',
        lens='Shot on a 40mm lens at chest height: the frame runs from mid-thigh to just above the head; the knees and feet stay out of frame.',
        hold='The framing stays mid-thigh up for the whole shot: the knees and feet are never in frame.',
        hidden=re.compile(r'\b(?:' + FOOTWEAR + r'|knees?(?![- ]length)|over[- ]knee)\b', re.I),
        lengths=False),
    'full_body_wide': dict(
        framing='full-body wide shot',
        lens='Shot on a 28mm wide lens at chest height: the whole body from the head to both feet is in frame, with floor visible below the feet and room above the head.',
        hold='The whole figure stays in frame for the whole shot: both feet and the floor below them are always visible, never cropped.',
        hidden=None, lengths=False),
}
# Framing words that name another size than shot_size: a contradiction is a validation problem, never two directions.
SIZE_WORDS = (
    ('close', re.compile(r'\b(extreme close[- ]?up|close[- ]?up|head and shoulders|head-and-shoulders|tight shot|chest[- ]?up)\b', re.I)),
    ('medium_waist', re.compile(r'\b(medium shot|waist[- ]?up|mid shot)\b', re.I)),
    ('medium_long_thigh', re.compile(r'\b(medium long|mid[- ]?thigh|thigh[- ]?up|knees[- ]?up|medium full|cowboy)\b', re.I)),
    ('full_body_wide', re.compile(r'\b(wide|full[- ]?(body|length|shot)|establishing|head to toe)\b', re.I)),
)


def size_conflict(shot):
    """The size the shot's framing words name when it differs from its shot_size, else None."""
    size, framing = shot.get('shot_size'), shot.get('framing') or ''
    for name, pattern in SIZE_WORDS:
        if pattern.search(framing) and name != size:
            return name
    return None


# Mid-thigh framing words get the mid-thigh policy without asking for it (PC pilot, 10 Dec 2026, Scarlett at a bar):
# "medium long shot, mid-thigh up" came out full length with boots in 0/12 frames, the policy held mid-thigh in 12/12 at
# two seeds, faces all passing. Waist-up (both came out mid-thigh) and full-body wide (both already right) stay opt-in.
THIGH_WORDS = re.compile(r'\b(medium long|mid[- ]?thigh|thigh[- ]?up)\b', re.I)


def shot_size(play, shot):
    """The shot's SHOT_SIZES policy when it applies (one person, one generation, structured), else None."""
    name, framing = shot.get('shot_size'), shot.get('framing') or ''
    if name is None and THIGH_WORDS.search(framing) and not any(
            pattern.search(framing) for size, pattern in SIZE_WORDS if size != 'medium_long_thigh'):
        name = 'medium_long_thigh'
    # Medium / waist-up framing words take the waist wording too (Jason, 10 Dec 2026: he preferred its take, which
    # still comes out about mid-thigh, to the plain medium shot). Close and chest-up framings keep their own route.
    if name is None and dict(SIZE_WORDS)['medium_waist'].search(framing) and not close_framed(shot) and not any(
            pattern.search(framing) for size, pattern in SIZE_WORDS if size != 'medium_waist'):
        name = 'medium_waist'
    size = SHOT_SIZES.get(name)
    if size is None or shot.get('prompt') or shot.get('cuts') or shot.get('continue') or len(cast(play, shot)) != 1:
        return None
    return size


def visible_only(text, size):
    """Clothes words a size cannot show taken out (sentences, then comma parts), as above_chest does for chest-up."""
    if size is None or size['hidden'] is None or not isinstance(text, str) or not text.strip():
        return text
    kept = []
    for sentence in re.split(r'(?<=[.;])\s+', text.strip()):
        parts = [part for part in re.split(r',\s*', sentence.rstrip('.;')) if part.strip() and not size['hidden'].search(part)]
        if parts:
            kept.append(', '.join(parts).strip())
    out = '. '.join(kept)
    if size['lengths']:
        out = re.sub(r'\b(?:mini|micro|short|knee[- ]length|midi|maxi)[- ](?=(?:[\w-]+ ){0,3}(?:dress|skirt|coat|trench|jacket|parka|cardigan)\b)', '', out, flags=re.I)
    return out or None


def outside_lines(pattern, repl, text):
    """pattern.sub on everything but spoken lines (<d>...</d>), which stay word for word."""
    return ''.join(part if part.startswith('<d>') else pattern.sub(repl, part) for part in re.split(r'(<d>.*?</d>)', text, flags=re.S))
LISTEN_ONE = ('While the line is spoken, %s listens with the lips closed: halfway through, %s gives a small nod, then '
              'shifts a little in the seat and settles again.')
LISTEN_TWO = ('While the line is spoken, %s and %s listen with the lips closed: halfway through, they exchange a quick '
              'glance with each other and %s gives a small nod, then both look back and %s shifts a little in the seat.')
LISTEN_MANY = ('While the line is spoken, %s listen with the lips closed: halfway through, they exchange quick glances '
               'with each other and nod, then look back, shifting a little in their seats.')



def is_insert(play, shot):
    """Whether a shot is an insert (an app screen, a product, an object, a place) rather than people: marked "insert",
    or with nobody in it, carded or not."""
    if not isinstance(shot, dict) or not shot:
        return False
    if shot.get('insert') is True:
        return True
    words = ' '.join(shot.get(k) or '' for k in ('framing', 'action', 'idea') if isinstance(shot.get(k), str))
    return not cast(play, shot) and not shot.get('lines') and not CROWD.search(words) and not re.search(
        r'\b(he|she|they|man|woman|men|women|person|someone|hand|hands|fingers?)\b', words, re.I)


def prompt(play, shot):
    """The H3 prompt of one shot, from its structured fields."""
    if shot.get('prompt'):
        return shot['prompt']
    characters = play.get('characters', {})
    people = cast(play, shot)
    # Two or more cast and a line: a conversation, whose eyes EYE_LINE directs, so its asks to face the camera go.
    talk = len(people) > 1 and any(isinstance(line, dict) and line.get('who') in characters
                                   for row in (shot.get('cuts') or [shot]) for line in row.get('lines') or ())
    # The shot's own words on where the eyes go, before any ask to face the camera is turned (EYE_LINE reads these).
    asked = ' '.join(TO_CAMERA.sub('', x.get(k) or '') for x in [shot] + list(shot.get('cuts') or [])
                     for k in ('framing', 'action', 'camera') if isinstance(x.get(k) or '', str))
    # A single in a conversation (spec 3, 11 Dec 2026): its eyes go toward where the partner stands, so its asks to face
    # the lens go too, and it gets no steady gaze on the camera.
    single = None if talk or LOOKS_AWAY.search(asked) else single_eye_line(play, shot)
    if talk or single:
        many = len(people) > 2
        shot = dict(shot, **{k: off_camera(shot[k], many) for k in ('framing', 'action', 'camera') if isinstance(shot.get(k), str)})
        if shot.get('cuts'):
            shot['cuts'] = [dict(c, **{k: off_camera(c[k], many) for k in ('framing', 'action', 'camera') if isinstance(c.get(k), str)})
                            for c in shot['cuts']]
    size = shot_size(play, shot)
    if size is not None and not (shot.get('framing') or '').strip():
        shot = dict(shot, framing=size['framing'])
    lead = ', '.join(x for x in (play.get('style'), shot.get('framing')) if x).rstrip().rstrip('.')
    # A speaker's number is its place in the order of vocal events of this video (the official rule): the first
    # voice heard is (S1), the next new one (S2); the number is reused at every later line of the same shot.
    heard = [line['who'] for cut in (shot.get('cuts') or [shot]) for line in cut.get('lines', [])]
    numbers = {key: number for number, key in enumerate(dict.fromkeys(heard), 1)}
    spoken = set()

    def say(line):
        who = line['who']
        person = characters[who]
        first = who not in spoken
        spoken.add(who)
        voice = (' with a %s voice' % person['voice']) if first and person.get('voice') else ''
        language = line.get('language') or person.get('language') or play.get('language') or guess(line['line'])
        return '%s%s (S%d) %s: <d>[%s] %s</d>' % (_cap(person.get('name') or who), voice,
                                                  numbers[who], line.get('how') or 'says', language, line['line'])

    def looks():
        # A cast member looks as their card shows (its pictures, its own description, their LoRA's wardrobe line): the
        # script's own words for them ("white shirt, open collar") changed James's clothes away from his card, with a
        # storyboard picture (2 Dec 2026) and without one (3 Dec 2026). People with no card keep the script's words.
        return ['%s is %s.' % (_cap(characters[key].get('name') or key), (visible_only(characters[key]['look'], size) or '').rstrip('.'))
                for key in people if characters[key].get('look') and not isinstance(characters[key].get('card'), str)
                and (visible_only(characters[key]['look'], size) or '').strip()]

    def continuity():
        """The film's table of clothes, props and places, the rows of the people in this shot (and 'set'), in every shot.
        A row written in the shot itself replaces the film's row of that person (or 'set') for this shot only."""
        table = {**(play.get('continuity') if isinstance(play.get('continuity'), dict) else {}),
                 **(shot.get('continuity') if isinstance(shot.get('continuity'), dict) else {})}
        if not table:
            return []
        # A person's row names only what the frame shows (chest-up: above_chest; a shot_size: visible_only), as their
        # card description does, or a full outfit here undoes the framing.
        trim = (above_chest if close_framed(shot) and len(people) == 1 and not cuts else
                (lambda text: visible_only(text, size)))
        rows = ['%s: %s.' % (_cap(characters[key].get('name') or key), trimmed.strip().rstrip('.'))
                for key in people if isinstance(table.get(key), str) and table[key].strip()
                for trimmed in [trim(table[key]) or ''] if trimmed.strip()]
        if isinstance(table.get('set'), str) and table['set'].strip():
            rows.append(table['set'].strip().rstrip('.') + '.')
        return ['Continuity - ' + ' '.join(rows)] if rows else []

    def blocking():
        """Who stands where in this shot's scene; a shot's own blocking replaces its scene's for this shot only."""
        scenes = play.get('blocking') if isinstance(play.get('blocking'), dict) else {}
        text = shot.get('blocking') if isinstance(shot.get('blocking'), str) and shot['blocking'].strip() else scenes.get(shot.get('scene'))
        return ['Blocking - ' + text.strip().rstrip('.') + '.'] if isinstance(text, str) and text.strip() else []

    cuts = shot.get('cuts')
    if cuts:
        # Numbered cuts inside one generation: [Shot 1] has no time, the others say when they start.
        seconds = shot.get('seconds')
        parts = []
        for number, cut in enumerate(cuts, 1):
            row = [('[Shot 1] ' if number == 1 else '[Shot %d] At %s, ' % (number, _stamp(cut['at']))).rstrip()]
            if number == 1:
                row += [lead + '.' if lead else '']
                if shot.get('continue'):
                    row.append('Continuing from the opening frame, the scene keeps its exact layout, lighting and characters.')
                row += looks() + continuity() + blocking()
            elif cut.get('framing'):
                row.append(cut['framing'].strip().rstrip('.') + '.')
            if number == 1 and cut.get('framing'):
                row.append(cut['framing'].strip().rstrip('.') + '.')
            if cut.get('action'):
                row.append(named(play, people, small(cut['action'])))
            if cut.get('camera'):
                row.append(cut['camera'])
            row.append(camera_brief(cut.get('framing') or (shot.get('framing') if number == 1 else ''), cut.get('camera')))
            if number == 1:
                row.append(camera_look(play, shot))
            row += [say(line) for line in cut.get('lines', [])]
            if number == len(cuts) and isinstance(seconds, (int, float)) and not isinstance(seconds, bool):
                row.append('The shot ends at %s.' % _stamp(seconds))
            parts.append(' '.join(x for x in row if x))
        body = '\n'.join(parts)
    else:
        parts = ['[Shot 1] ' + (lead + '.' if lead else '')]
        if shot.get('continue'):
            parts.append('Continuing from the opening frame, the scene keeps its exact layout, lighting and characters.')
        parts.append(size['lens'] + (' ' + camera_brief('', shot.get('camera'))).rstrip() if size is not None
                     else camera_brief(shot.get('framing'), shot.get('camera')))
        parts.append(camera_look(play, shot))
        parts += looks() + continuity() + blocking()
        parts.append(named(play, people, small(shot.get('action', ''))))
        if shot.get('camera'):
            parts.append(shot['camera'])
        parts += [say(line) for line in shot.get('lines', [])]
        body = ' '.join(p for p in parts if p)
    if not play.get('captions'):
        # Quoted words are text the shot shows (a sign, a menu); then only captions are ruled out.
        scene = ' '.join(shot.get(k) or '' for k in ('framing', 'action', 'camera')) + ' ' + (play.get('style') or '')
        scene += ' ' + ' '.join(c.get(k) or '' for c in (cuts or []) for k in ('framing', 'action', 'camera'))
        body += ' ' + ('No subtitles or captions.' if SHOWN_TEXT.search(scene) else 'No subtitles, no on-screen text.')
        if PAPER.search(scene) and not SHOWN_TEXT.search(scene):
            # A model writes the spoken line on any note it is asked to show close; a blank or unreadable face avoids it.
            body += ' Any note, paper or sign in frame has a blank face with only faint folds, seen from the side or out of focus.'
    scene_words = ' '.join(shot.get(k) or '' for k in ('framing', 'action', 'camera'))
    scene_words += ' ' + ' '.join(c.get(k) or '' for c in (cuts or []) for k in ('framing', 'action', 'camera'))
    if people and not CROWD.search(scene_words):
        names = [characters[key].get('name') or key for key in people]
        who = names[0] if len(names) == 1 else ', '.join(names[:-1]) + ' and ' + names[-1]
        body += (' %s is the only person in the frame; the space around them is empty.' % who if len(names) == 1 else
                 ' %s are the only people in the frame; the space around them is empty.' % who)
    speakers = list(dict.fromkeys(line['who'] for row in (cuts or [shot]) for line in row.get('lines') or ()
                                  if isinstance(line, dict) and line.get('who') in characters))
    if speakers and not cuts and not WAITS.search(scene_words):
        # One shot, one opening: the first speaker starts straight away (cuts carry their own timing).
        body += ' ' + SPEAKS_AT_ONCE % (_cap(characters[speakers[0]].get('name') or speakers[0]), 'begins')
    if single:
        body += ' ' + single
    elif len(people) == 1 and not cuts and PUSH_IN.search(shot.get('camera') or '') and not LOOKS_AWAY.search(shot.get('action') or ''):
        body += ' ' + STEADY_GAZE % (_cap(characters[people[0]].get('name') or people[0]), 'holds')
    if len(people) > 1 and speakers and not LOOKS_AWAY.search(asked):
        names = [_cap(characters[key].get('name') or key) for key in people]
        body += ' ' + (EYE_LINE if len(names) == 2 else EYE_LINE_MANY) % (', '.join(names[:-1]) + ' and ' + names[-1])
    framing = shot.get('framing') or ''
    if size is not None:
        body += ' ' + size['hold']
    elif people and not cuts and CLOSE_FRAMING.search(framing) and 'medium' not in framing.lower():
        body = outside_lines(STANDING, 'is', body) + ' ' + CLOSE_SET + ' ' + HOLD_CLOSE
    elif people and not cuts and CHEST_FRAMING.search(framing):
        body = outside_lines(STANDING, 'is', body) + ' ' + CLOSE_SET + ' ' + HOLD_CHEST
    elif people and not cuts and MEDIUM_FRAMING.search(framing):
        body += ' ' + HOLD_MEDIUM
    listeners = [key for key in people if key not in speakers]
    if speakers and listeners and not cuts:
        names = [_cap(characters[key].get('name') or key) for key in listeners]
        if len(names) == 1:
            body += ' ' + LISTEN_ONE % (names[0], names[0])
        elif len(names) == 2:
            body += ' ' + LISTEN_TWO % (names[0], names[1], names[0], names[1])
        else:
            body += ' ' + LISTEN_MANY % (', '.join(names[:-1]) + ' and ' + names[-1])
    if people and not BIG_FEELING.search(scene_words):
        # Left alone the model holds a wide, toothy, posed smile at the lens for the whole shot (proof film, 2 Dec 2026).
        body += ' ' + NATURAL_FACES
    elif people:
        # Two or more face each other (EYE_LINE), not the camera.
        body += ' ' + (SMALL_FEELING if len(people) == 1 else
                       SMALL_FEELING.replace('the head stays level and the face stays toward the camera,', 'the head stays level,'))
    sound = shot.get('sound') or 'Natural ambience of the scene.'
    if not shot.get('lines') and not any(c.get('lines') for c in cuts or []):
        # Without this the model fills a quiet shot with made-up words (James's bar shot babbled "Gering, ling round the seas").
        sound = sound.rstrip().rstrip('.') + '. No dialogue and no speech: nobody talks.'
        if people:
            # The sound line alone stopped the words but not the mouths: silent mouthing showed in no-line moments of the
            # 7 Sins promo (6 Dec 2026), so the picture says it too.
            body = body.rstrip() + ' Lips stay closed or softly parted, with no talking or mouthing.'
    # Only a shot's own music is written; a score for the whole film is imported and laid on the sound track.
    music = shot.get('music') or 'N/A'
    return ('integrated_multimodal_description: ' + body +
            '\n\noverall_soundscape: ' + sound + '\n\nnon_diegetic_music: ' + music)


# Words that say music belongs to the scene itself (a band, a radio, somebody singing): such a shot keeps its music.
SCENE_MUSIC = re.compile(r'\b(music|musicians?|songs?|sing(s|ing)?|sung|humming|hums (a|to)|bands?|orchestra|choir|radio|jukebox|'
                         r'piano|guitar|violin|cello|drum(s|mer|ming)?|saxophone|trumpet|flute|harp|organ|DJ|karaoke|'
                         r'concert|gig|nightclub|disco|dance floor|danc(e|es|ing)|melody|tune|whistl(e|es|ing)|'
                         r'ringtone|lullaby|anthem|hymn|chant(s|ing)?|rave|festival|busker|record player|vinyl|'
                         r'speakers?|stereo|soundtrack|score)\b', re.I)


def music_in_scene(shot):
    """Whether the shot's own words put music in the scene (a piano in the room, a radio, someone singing)."""
    if not isinstance(shot, dict):
        return False
    rows = [shot] + [c for c in shot.get('cuts') or () if isinstance(c, dict)]
    words = ' '.join(str(row.get(k) or '') for row in rows for k in ('action', 'idea', 'prompt', 'sound', 'framing', 'blocking'))
    return bool(SCENE_MUSIC.search(words))


def no_music(shot):
    """Whether a shot is meant to have no music at all: it names no music of its own and nothing in its words puts
    music in the scene. A score heard in such a shot was made up by the video model, and the join takes it out."""
    if not isinstance(shot, dict) or shot.get('music'):
        return False
    rows = [shot] + [c for c in shot.get('cuts') or () if isinstance(c, dict)]
    words = ' '.join(str(row.get(k) or '') for row in rows for k in ('action', 'idea', 'prompt', 'sound', 'framing', 'blocking'))
    return not SCENE_MUSIC.search(words)


def subject_definitions(subjects):
    """The prompt prefix tying cast cards to their reference tags; the one place its wording lives.

    subjects: [{'name', 'description', 'pictures': (first, last), a list of such pairs, or None, 'audio': number or None}].
    The page writes the same prompt from the same wording (web/cast_mention.js); tests/fixtures/subject_definitions.json
    holds the cases both sides must reproduce exactly."""
    parts = []
    for number, subject in enumerate(subjects, 1):
        text = '<Subject %d> is %s' % (number, subject['name'])
        description = (subject.get('description') or '').strip().rstrip('.')
        text += (': %s.' % description) if description else '.'
        tags = []
        if subject.get('pictures'):
            # One (first, last) pair, or several when the person's pictures are not side by side.
            ranges = [subject['pictures']] if isinstance(subject['pictures'][0], int) else subject['pictures']
            pictures = ', '.join('<Picture %d>' % a if a == b else '<Picture %d> to <Picture %d>' % (a, b)
                                 for a, b in ranges)
            single = len(ranges) == 1 and ranges[0][0] == ranges[0][1]
            tags.append('%s show%s its appearance' % (pictures, 's' if single else ''))
        if subject.get('audio'):
            tags.append('<Audio %d> is its voice' % subject['audio'])
        if tags:
            text += ' ' + '; '.join(tags) + '.'
        parts.append(text)
    return 'subject_definitions: ' + ' '.join(parts)


def _views(card):
    """The card's pictures other than a sheet, best stand-in first: the face, the front, the three-quarter view, the rest."""
    rank = {label: i for i, label in enumerate(FACE_ORDER)}
    rows = [(i, row) for i, row in enumerate(card.get('images') or []) if row['label'] != 'sheet']
    rows.sort(key=lambda r: (rank.get(r[1]['label'], len(rank)), r[0]))
    return [row['media'] for _, row in rows]


def sheet_of(card):
    """The card's sheet of every view: one it carries itself, else the one the cast library made from its pictures."""
    own = next((row['media'] for row in card.get('images') or [] if row['label'] == 'sheet'), None)
    return own or card.get('_sheet')


def person_photos(card, count=3):
    """The pictures one person carries in 'photos' mode: the face (else the front view), a second photo and the front
    view for the clothes; a card without those labels falls back to its other pictures. No sheet."""
    by_label, rest = {}, []
    for row in card.get('images') or []:
        if row['label'] != 'sheet':
            by_label.setdefault(row['label'], row['media'])
            rest.append(row['media'])
    chosen = []
    for media in [by_label.get(label) for label in PHOTO_ORDER] + _views(card) + rest:
        if media is not None and media.get('file') not in [seen.get('file') for seen in chosen]:
            chosen.append(media)
    return chosen[:count]


def person_pictures(card, *, alone=True, continues=False):
    """The pictures one person carries into a shot, in order: the sheet, then the face close-up (the front view
    when there is no face). Two of them on every device. A card that has no sheet (one picture, or none could be
    made) carries its face alone (else the front view). A shot that continues the previous one with several
    people carries only the face (else the front view) of each, with no sheet."""
    views = _views(card)
    if continues and not alone:
        return views[:1] or ([sheet_of(card)] if sheet_of(card) else [])
    sheet = sheet_of(card)
    if sheet is None:
        return views[:1]
    return [sheet] + [view for view in views[:1] if view.get('file') != sheet.get('file')]


# A close shot of one person carries only close pictures (Jason, 7 Dec 2026): with the full-length sheet as a reference,
# nine "medium close-up, chest up" look tests and the YNH office shot all came out knees-up or full length, the model
# drawing the whole figure the sheet shows. Only the face close-up goes in (on the PC's cards every other label, 'other'
# too, is a full-length picture); the card's words and LoRA keep the clothes.
CLOSE_LABELS = ('face',)


def close_framed(shot):
    """Whether a shot's framing is a close-up or chest-up (not a medium shot from the waist, not wide)."""
    framing = (shot or {}).get('framing') or ''
    return bool(CLOSE_FRAMING.search(framing) and 'medium shot' not in framing.lower() or CHEST_FRAMING.search(framing))


# Words for what a chest-up frame cannot show. With only the face picture, the close test still came out knees-up
# (7 Dec 2026): the card's words (height, over-knee boots) were read as a whole figure to draw. A close shot's
# definition keeps the face, hair and top; the LoRA and pictures still hold the rest when a wider shot shows it.
BELOW_CHEST = re.compile(r'\b(\d{2,3}\s?cm|\d\s?(?:ft|foot|feet)|\d\s?\'|tall|height|boots?|heels?|stilettos?|shoes?|'
                         r'sneakers?|trainers?|sandals?|pumps|loafers|legs?|thighs?|knees?|calf|calves|ankles?|feet|foot|'
                         r'stockings?|tights|hosiery|trousers|pants|jeans|leggings|shorts|hem|hemline|full[- ]length|figure|stomach|'
                         r'midriff|belly|waist|waistline|hips?|very short)\b', re.I)


# Whole garments named in a close shot pull the camera back to show them (8 Dec 2026, see STANDING): a coat is named by
# its collar and a dress or jumpsuit by its bodice, the visible part of the same garment (never a new "top").
OUTERWEAR = re.compile(r'\b((?:an?|the)\s+)?((?:[\w-]+\s+){0,5}?)(coat|jacket|blazer|cardigan)\b', re.I)
LENGTH_WORDS = re.compile(r'\b(?:open|long|longline|trench|over|knee[- ]length|ankle[- ]length|full[- ]length|floor[- ]length)\s+', re.I)
WHOLE_GARMENT = re.compile(r'\b(dress|gown|jumpsuit|playsuit|romper|catsuit)\b', re.I)


def neckline_only(text):
    """Garments as the chest-up frame shows them: "an open black leather trench coat" -> "the black leather coat collar",
    "a black dress with a laced neckline" -> "a black dress bodice with a laced neckline"."""
    def collar(m):
        words = LENGTH_WORDS.sub('', m.group(2))
        lead = 'the ' if m.group(1) else ''
        return ('%s%s%s collar' % (lead, words, m.group(3).lower())).capitalize() if m.start() == 0 or text[m.start() - 2:m.start()].strip() in ('.', ';') \
            else '%s%s%s collar' % (lead, words, m.group(3).lower())
    text = OUTERWEAR.sub(collar, text)
    return WHOLE_GARMENT.sub(lambda m: m.group(1) + ' bodice', text)


def above_chest(description):
    """A card description with the parts a chest-up frame cannot show taken out (sentences, then comma parts)."""
    if not isinstance(description, str) or not description.strip():
        return description
    kept = []
    for sentence in re.split(r'(?<=[.;])\s+', description.strip()):
        parts = [part for part in re.split(r',\s*', sentence.rstrip('.;')) if part.strip() and not BELOW_CHEST.search(part)]
        if parts:
            kept.append(', '.join(parts).strip())
    text = '. '.join(kept)
    # A dress's length is only seen in a wide frame: "mini dress" pulled back to show it.
    text = re.sub(r'\b(?:mini|micro|short|knee[- ]length|midi|maxi|floor[- ]length)[- ](?=(?:dress|skirt)\b)', '', text, flags=re.I)
    return neckline_only(text) or None


CLOSE_RETENTION = 'the frame stays chest-up'
# An 18+ shot (adult.film_loras): the card's outfit stays out, so what the shot's own words say is worn wins. With the
# outfit in the card text, the retention line and the LoRA's wardrobe line, Scarlett kept her coat and boots on a shot
# written nude (10 Dec 2026). cast_loras.recipe leaves the wardrobe line off a prompt carrying this phrase.
UNDRESSED = 'the clothing in the reference pictures is not used'
_WORN = re.compile(r'[^.]*\b(wears?|wearing|dressed|outfit)\b[^.]*\.?\s*', re.I)


def undressed(resolved):
    """The resolved cast of an 18+ shot with each card's outfit sentences out of its description and the prefix."""
    for subject in resolved.get('subjects') or ():
        description = subject.get('description')
        if description:
            bare = _WORN.sub('', description).strip() or None
            if resolved.get('prefix'):
                resolved['prefix'] = resolved['prefix'].replace(description.strip().rstrip('.'), (bare or '').rstrip('.'), 1)
            subject['description'] = bare
    resolved['undressed'] = True
    return resolved


def close_pictures(card):
    """The card's face close-up for a close shot; [] when it has none, and the shot then carries the usual sheet and face."""
    rows = [row for row in card.get('images') or [] if row.get('label') in CLOSE_LABELS]
    rows.sort(key=lambda row: CLOSE_LABELS.index(row['label']))
    return [row['media'] for row in rows][:1]


def cast_references(play, shot, cards, *, continues=False):
    """Which cast cards a shot carries, as references and a prompt prefix.

    cards maps a card ID to the current card, or None once it is gone. The same
    function serves plan previews and the moment a take is submitted.
    pictures_each is the most pictures one person carries in this shot.
    cast_reference: None (no character in the shot has a card), 'own' (the shot
    names its own first frame, which carries only the written descriptions, or an empty list of references), 'missing' (a card was deleted),
    'partial' (not everyone fit) or 'cards'. 'omitted' lists people left out
    entirely; 'voice_omitted' lists people whose pictures are carried but whose
    voice did not fit. A shot that continues the previous one carries no voice
    clip (its voices carry on from the previous shot) and at most CONTINUED_PICTURES
    pictures: two for a single person, else one for each of up to that many people."""
    characters = play.get('characters', {})
    keys = [k for k in cast(play, shot) if isinstance(characters[k].get('card'), str)]
    result = dict(cast_reference=None, people=[], omitted=[], voice_omitted=[], missing=[], references=[],
                  prefix=None, subjects=[], cards={}, pictures_each=None, clip_seconds=[], own_pictures=0)
    if not keys:
        return result
    own = shot.get('references') if isinstance(shot.get('references'), list) else None
    if own is not None and not own:
        # An empty list is the shot's own choice of no pictures: no cards are added.
        result['cast_reference'] = 'own'
        return result
    # Carded people with a first frame (a storyboard picture): the Ensemble model takes the first frame and their pictures
    # together, so the first frame is Picture 1 (the shot's own picture) and the cards follow it. One person too: with the
    # first frame alone (no pictures, no LoRA) Scarlett's face came out 0.53-0.61 (1 Dec 2026).
    # One cast member in a close or chest-up shot with a storyboard picture keeps their LoRA and face picture, and the
    # picture is the opening frame (Jason chose this, 7 Dec 2026): from words alone H3 drew chest-up as hips- or
    # knees-up in all seven tests, and the Ensemble model (no LoRA) lost a lone face before (0.19-0.61, 1-2 Dec 2026).
    lone_card = cards.get(characters[keys[0]]['card']) if len(keys) == 1 else None
    first_lora = (shot.get('first') is not None and own is None and lone_card is not None and not continues
                  and close_framed(shot) and bool(close_pictures(lone_card)))
    first_and_cast = shot.get('first') is not None and own is None and len(keys) >= 1 and not first_lora
    if first_and_cast:
        own = [dict(shot['first'])]
    if shot.get('first') is not None and own is None and not first_lora:
        # A first frame cannot travel with reference pictures; the people still get their written descriptions.
        subjects = []
        for key in keys:
            card = cards.get(characters[key]['card'])
            if card is None:
                result['missing'].append(key)
                continue
            subjects.append(dict(name=characters[key].get('name') or key, description=card.get('description'),
                                 pictures=None, audio=None))
        subjects = [s for s in subjects if (s['description'] or '').strip()]
        if subjects:
            result['prefix'] = subject_definitions(subjects)
            result['subjects'] = subjects
        result['cast_reference'] = 'missing' if result['missing'] else 'own'
        return result
    offset = len(own or [])  # the shot's own pictures come first; the cards follow them
    photos = play.get('cast_pictures') == 'photos' and (len(keys) >= 2 or first_and_cast)
    spoken = {}
    for line in shot.get('lines', []):
        spoken[line['who']] = spoken.get(line['who'], 0) + 1
    # People with more lines come first when not everyone fits; ties keep the order of appearance.
    chosen, pictures, voices = [], 0, 0
    alone = sum(1 for k in keys if cards.get(characters[k]['card']) is not None
                and (cards[characters[k]['card']].get('images') or [])) == 1
    for key in sorted(keys, key=lambda k: -spoken.get(k, 0)):
        identity = characters[key]['card']
        card = cards.get(identity)
        if card is None:
            result['missing'].append(key)
            continue
        if photos and not continues:
            images = person_photos(card, 3 if len(keys) <= 2 else 2)
        elif alone and not continues and close_framed(shot) and close_pictures(card):
            images = close_pictures(card)
            card = dict(card, description=above_chest(card.get('description')))
            result['close'] = True
        else:
            images = person_pictures(card, alone=alone, continues=continues)
        if continues:
            if images and offset + len(chosen) < specs.CONTINUED_PICTURES:
                chosen.append((key, card, images, False))
            else:
                result['omitted'].append(key)
            continue
        # card_voice false: the card's pictures without its voice clip (Make a new voice, so the old voice isn't copied).
        carded = card.get('voice') is not None and characters[key].get('card_voice', True) is not False
        # Only someone who speaks in the shot carries their voice clip: on James's no-line shot the clip came with every
        # take and his face fell from about 0.85 (3 Dec, no clips) to about 0.57 (6 Dec 2026).
        carded = carded and spoken.get(key, 0) > 0
        voice = carded and voices < MAX_VOICES
        if offset + pictures + len(images) + voices + voice > MAX_REFERENCES:
            result['omitted'].append(key)
            continue
        if carded and not voice:
            result['voice_omitted'].append(key)  # shown, without the voice that did not fit
        pictures, voices = pictures + len(images), voices + voice
        chosen.append((key, card, images, voice))
    chosen.sort(key=lambda row: keys.index(row[0]))
    subjects, clips, picture = [], [], offset
    # One carded person: their pictures name the card, so the LoRA and recipe linked to it in LoRA Studio join the take
    # (LoRA, trigger, wardrobe line, opening still). Films never got them before (29 Nov 2026), and that recipe held
    # faces at 0.75-0.88 where the same shots without it drifted to about 0.6. Two or more people use no LoRA (one drags
    # the other's face; the ensemble model holds both).
    # Wide films too, since her v6 LoRA was trained on close, waist-up and full pictures in both shapes (2 Dec 2026: 16:9
    # faces 0.74-0.80 with the LoRA, against 0.60 on the ensemble model). A storyboard first frame still goes to the ensemble
    # model with the cards, which takes no LoRA.
    solo = len(chosen) == 1 and not continues and not first_and_cast
    result['ensemble'] = first_and_cast
    for key, card, images, voice in chosen:
        result['cards'][card['id']] = card['revision']
        result['references'].extend(dict(item, cast=dict(id=card['id'])) if solo else dict(item) for item in images)
        if voice:
            clips.append(dict(card['voice']['clip']))
            result['clip_seconds'].append(card['voice'].get('end', 15.) - card['voice'].get('start', 0.))
        person = characters[key]
        # With a storyboard frame the picture shows how everyone looks; the card's written description is left out so
        # it cannot pull the look away from the approved picture (Scarlett's card text brought back a sheer panel the
        # picture did not have). Ensemble shots, which name pictures only, kept it opaque.
        subject = dict(name=person.get('name') or key,
                       description=None if first_and_cast else visible_only(card.get('description'), shot_size(play, shot)),
                       pictures=(picture + 1, picture + len(images)) if images else None,
                       audio=len(clips) if voice else None)
        picture += len(images)
        if images or voice:
            subjects.append(subject)
        result['people'].append(dict(character=key, card=card['id'], revision=card['revision'],
                                     pictures=len(images), voice=voice))
    # Someone left out of the pictures still gets a written definition, numbered after the pictured people,
    # so every carded person in the shot is a Subject and keeps one number in the story and in the voice lines.
    for key in result['omitted']:
        card = cards.get(characters[key]['card'])
        if card is not None and (card.get('description') or '').strip():
            subjects.append(dict(name=characters[key].get('name') or key, description=card.get('description'),
                                 pictures=None, audio=None))
    result['references'].extend(clips)
    result['own_pictures'] = offset
    result['photos'] = bool(photos)
    result['pictures_each'] = max((len(images) for _, _, images, _ in chosen), default=0) or None
    if subjects:
        result['prefix'] = subject_definitions(subjects)
        result['subjects'] = subjects
    if first_lora and result['prefix']:
        result['first_lora'] = True
        result['prefix'] += (' The video starts exactly on its opening frame, with the same framing, set, light, clothes '
                             'and face, and keeps that framing.')
    if first_and_cast:
        result['references'][:0] = own   # the first frame leads the pictures, as Picture 1
        result['prefix'] = (result['prefix'] or '') + (' <Picture 1> is the first frame: the video starts exactly on '
                            '<Picture 1>, with the same framing, set, light, clothes and faces.')
    result['cast_reference'] = ('missing' if result['missing'] else
                                'partial' if result['omitted'] or result['voice_omitted'] else 'cards')
    return result


PROMPT_LIMIT = 20000
DESCRIPTION_CUTS = (500, 250, 120, 0)


def kept_line(number, appears='all shots'):
    """The retention_analysis line for a person carried by reference pictures; Films (ref2va) and the Ensemble shot both
    use it, so the two paths cannot drift apart (11 Dec 2026)."""
    return ('<Subject %d> (appears in %s): fully_preserved - identity, hair, clothing and accessories are kept exactly as '
            'in the reference pictures.' % (number, appears))


def voice_line(audio, number):
    """The retention_analysis line tying a voice clip to a person (Films and the Ensemble shot)."""
    return "<Audio %d>: reference - the target references the voice timbre of <Audio %d> for <Subject %d>'s lines." % (
        audio, audio, number)


def summary_of(text):
    """The summary sentence: the first line's text without spoken words (<d>...</d>), at most 240 characters cut at a
    sentence end. The summary never carries the spoken words: a long line cut at 240 left an open <d>, so the line check
    read the rest of the prompt as the line and failed every take, and a line written twice was said twice (6 Dec 2026)."""
    first = re.sub(r'\s{2,}', ' ', re.sub(r'<d>.*?(?:</d>|$)', ' ', text, flags=re.S)).strip()
    if len(first) > 240:
        cut = first[:240]
        first = (cut[:cut.rfind('. ') + 1] if '. ' in cut else cut.rstrip()).strip()
    return first


def ref2va(text, resolved):
    """A prompt written for pictures: tags in the story, then summary, retention_analysis and detailed_description.

    Reference generation takes six sections in a fixed order (subject_definitions comes from the cards, see with_cast);
    the first-frame form keeps integrated_multimodal_description. Names become <Subject N> everywhere in the story."""
    head = 'integrated_multimodal_description: '
    subjects = resolved.get('subjects') or []
    if not resolved.get('references') or not subjects or not text.startswith(head) or '\n\noverall_soundscape:' not in text:
        return text
    body, rest = text[len(head):].split('\n\noverall_soundscape:', 1)
    tags = {}
    for number, subject in enumerate(subjects, 1):
        name = (subject.get('name') or '').strip()
        if name:
            tags[name] = number
    for name, number in sorted(tags.items(), key=lambda kv: -len(kv[0])):
        body = re.sub(r'(?<![\w<])%s(?!\w)' % re.escape(name), '<Subject %d>' % number, body, flags=re.I)
    marks = [(m.start(), int(m.group(1))) for m in re.finditer(r'\[Shot (\d+)\]', body)]
    total = len(marks)

    def appears(number):
        tag = '<Subject %d>' % number
        shots = [n for i, (at, n) in enumerate(marks)
                 if tag in body[at:marks[i + 1][0] if i + 1 < total else len(body)]]
        if total and len(shots) == total:
            return 'all shots'
        return ', '.join('[Shot %d]' % n for n in shots) if shots else 'the story'

    voiced = any(s.get('audio') for s in subjects)
    first = summary_of(re.sub(r'\[Shot \d+\](?: At [\d:.]+,)?\s*', '', body.split('\n')[0]))
    summary = ('[reference generation%s] ' % (' + audio reference' if voiced else '')) + first
    lines = []
    for number, subject in enumerate(subjects, 1):
        if not subject.get('pictures'):
            lines.append('<Subject %d> (appears in %s): described - identity, hair, clothing and accessories follow '
                         'the written description.' % (number, appears(number)))
            continue
        if resolved.get('undressed'):
            lines.append('<Subject %d> (appears in %s): fully_preserved - face, identity and hair are kept exactly as in the '
                         'reference pictures; %s: the description says what is worn.' % (number, appears(number), UNDRESSED))
            continue
        if resolved.get('close'):
            # A close shot shows only the face picture; "clothing kept exactly" asked for the whole outfit.
            lines.append('<Subject %d> (appears in %s): fully_preserved - face, hair and the clothing at the neckline are '
                         'kept exactly as in the reference pictures; %s, nothing below the chest is seen.'
                         % (number, appears(number), CLOSE_RETENTION))
            continue
        lines.append(kept_line(number, appears(number)))
    for number, subject in enumerate(subjects, 1):
        if subject.get('audio'):
            lines.append(voice_line(subject['audio'], number))
    return ('summary: ' + summary + '\n\nretention_analysis:\n' + '\n'.join(lines) +
            '\n\ndetailed_description:\n' + body + '\n\noverall_soundscape:' + rest)


def with_cast(text, resolved, *, limit=PROMPT_LIMIT):
    """The submitted prompt: the subject definitions, then the shot's own prompt.

    Cards can grow after a plan; when the whole prompt would pass the limit, the card descriptions are
    shortened (the pictures still show each person). Plan previews and submissions both call this."""
    if not resolved.get('prefix'):
        return text
    text = ref2va(text, resolved)
    full = resolved['prefix'] + '\n\n' + text
    if len(full) <= limit or not resolved.get('subjects'):
        return full
    for cut in DESCRIPTION_CUTS:
        subjects = [dict(s, description=(s.get('description') or '')[:cut].rstrip() or None)
                    for s in resolved['subjects']]
        short = subject_definitions(subjects) + '\n\n' + text
        if len(short) <= limit:
            return short
    return full  # Too long even without descriptions: the prompt check reports it.


def named(play, people, text):
    """Screenplays use short names; prompts and the reviewer see the full description's name."""
    for key in people:
        name = play.get('characters', {})[key].get('name')
        if name and key.lower() != name.lower():
            text = re.sub(r'(?<!\w)(?:%s|%s)(?!\w)' % (re.escape(key.capitalize()), re.escape(key)),
                          lambda hit: name[:1].upper() + name[1:] if hit.start() == 0 and hit.group() == key.capitalize()
                          else name, text)
    return text


def guess(text):
    if any('぀' <= c <= 'ヿ' for c in text):
        return 'Japanese'
    if any('가' <= c <= '힯' for c in text):
        return 'Korean'
    if any('一' <= c <= '鿿' for c in text):
        return 'Chinese'
    return 'English'


def intent(play, shot):
    """What the shot should show, in plain words, for the reviewer."""
    lines = ' '.join('%s says "%s".' % (play['characters'][l['who']].get('name', l['who']), l['line'])
                     for l in shot.get('lines', []))
    looks = ' '.join('%s: %s.' % (play['characters'][k].get('name', k), play['characters'][k].get('look', ''))
                     for k in cast(play, shot))
    action = named(play, cast(play, shot), shot.get('action') or shot.get('idea') or '')
    return ' '.join(x.strip().rstrip('.') + '.' for x in (shot.get('framing'), action,
                                                          shot.get('camera'), lines, looks) if x and x.strip())


def shot_seconds(play, shot):
    """A shot says its length; else the film does; else 6 s, and CONTINUE_SECONDS for a shot that continues the
    one before (a full continuing part, which keeps the video to the full number of parts)."""
    return shot.get('seconds', play.get('seconds', CONTINUE_SECONDS if shot.get('continue') else 6))


def shot_job(play, shot, index, ref):
    job = dict(ref=ref, label='%s · %s' % (play.get('title') or 'drama', shot['id']), project=play.get('name'),
               aspect=play.get('aspect', '9:16'), quality=play.get('quality', 'medium'),
               seconds=shot_seconds(play, shot), metadata={'drama_shot': shot['id']})
    if play.get('megapixels'):
        job['megapixels'] = play['megapixels']
    if shot.get('seed') is not None:
        job['seed'] = shot['seed']
    if shot.get('idea') and not shot.get('action') and not shot.get('prompt'):
        job['prompt'] = {'from_job': '@%s-idea' % ref}
    else:
        job['prompt'] = prompt(play, shot)
    if shot.get('continue'):
        job['media'] = {'first': {'from_job': '@s%d' % (index - 1), 'frame': 'last'}}
    elif shot.get('first'):
        job['media'] = {'first': shot['first']}
    if shot.get('last') and not shot.get('continue'):
        job.setdefault('media', {})['last'] = shot['last']
    return job


def review_job(play, refs, ref='review'):
    """One VLM job (one model load) scoring every listed shot against its intent."""
    frames = play.get('review', {}).get('frames', 6)
    questions = []
    for shot, shot_ref in refs:
        questions.append({'text': 'These frames are from one shot of a short drama. The shot should show: %s '
                          'Score 0-10 how well the frames match this and how good the shot looks (faces, hands, '
                          'motion, consistent character appearance). Also say whether any subtitle, caption or '
                          'other text is drawn over the picture (signs and screens in the scene do not count). '
                          'Answer only JSON {"score": integer, "captions": boolean, "issues": [string]}.'
                          % intent(play, shot),
                          'video': {'from_job': shot_ref, 'frames': frames}})
    return dict(ref=ref, kind='vlm', format='json', max_tokens=300, label='%s · review' % (play.get('title') or 'drama'),
                project=play.get('name'), questions=questions)


def batch(play):
    """The whole first pass as one batch: ideas, shots, one review."""
    check(play)
    rows = []
    for i, shot in enumerate(play['shots']):
        if shot.get('idea') and not shot.get('action') and not shot.get('prompt'):
            rows.append(dict(ref='s%d-idea' % i, kind='enhance', text=shot['idea'],
                             seconds=shot_seconds(play, shot), project=play.get('name'),
                             label='%s · %s idea' % (play.get('title') or 'drama', shot['id'])))
        rows.append(shot_job(play, shot, i, 's%d' % i))
    rows.append(review_job(play, [(shot, '@s%d' % i) for i, shot in enumerate(play['shots'])]))
    return rows


def run(client, play, *, log=print):
    """Generate, review, retake weak shots, assemble; returns a report."""
    started = time.monotonic()
    rows = batch(play)
    made = client.batch(rows)
    ids = {row['ref']: job['id'] for row, job in zip(rows, made)}
    shots = play['shots']
    takes = {i: [ids['s%d' % i]] for i in range(len(shots))}
    # Which take of the previous shot each take of a continuing shot starts from.
    parents = {ids['s%d' % i]: ids['s%d' % (i - 1)] for i in range(1, len(shots)) if shots[i].get('continue')}
    scores = {}
    log('submitted %d jobs' % len(made))

    def score(review_id, refs):
        view = client.wait(review_id)
        answers = (view.get('result') or {}).get('answers') or []
        if len(answers) != len(refs):
            # A failed review is not a bad review: leave these takes unscored instead of retaking them.
            log('review %s: %s, %d of %d answers; takes stay unscored' % (review_id, view.get('status'),
                                                                         len(answers), len(refs)))
        for (i, job), answer in zip(refs, answers):
            value = (answer.get('json') or {}).get('score')
            scores[job] = value if isinstance(value, (int, float)) else None
            # H3 sometimes draws spoken lines as captions even when told not to; a new seed usually avoids it.
            if not play.get('captions') and (answer.get('json') or {}).get('captions') is True and scores[job]:
                scores[job] = min(scores[job], CAPTIONED)
                answer['json'].setdefault('issues', []).insert(0, 'captions drawn on the picture')
            log('shot %s take %s: score %s %s' % (shots[i]['id'], job, scores[job],
                                                  '; '.join((answer.get('json') or {}).get('issues') or [])[:200]))
    for i in range(len(shots)):
        view = client.wait(ids['s%d' % i])
        log('shot %s: %s' % (shots[i]['id'], view['status']))
    score(ids['review'], [(i, ids['s%d' % i]) for i in range(len(shots))])
    review = play.get('review', {})
    for _ in range(review.get('retakes', 1)):
        chosen = best(shots, takes, scores, parents)
        weak = [i for i in range(len(shots)) if scores.get(chosen[i]) is not None
                and scores[chosen[i]] < review.get('min_score', 7)]
        if not weak:
            break
        # A retaken shot changes its last frame: the shots that continue from it are retaken too.
        redo = set()
        for i in weak:
            redo.add(i)
            j = i + 1
            while j < len(shots) and shots[j].get('continue'):
                redo.add(j)
                j += 1
        rows = []
        for i in sorted(redo):
            job = shot_job(play, dict(shots[i], seed=None), i, 'r%d' % i)
            if shots[i].get('continue'):
                job['media']['first']['from_job'] = ('@r%d' % (i - 1)) if i - 1 in redo else chosen[i - 1]
            if isinstance(job['prompt'], dict):
                job['prompt'] = {'from_job': ids['s%d-idea' % i]}
            rows.append(job)
        rows.append(review_job(play, [(shots[i], '@r%d' % i) for i in sorted(redo)]))
        made = client.batch(rows)
        new = {row['ref']: job['id'] for row, job in zip(rows, made)}
        log('retaking %s' % ', '.join(shots[i]['id'] for i in sorted(redo)))
        for i in sorted(redo):
            client.wait(new['r%d' % i])
            takes[i].append(new['r%d' % i])
            if shots[i].get('continue'):
                parents[new['r%d' % i]] = new['r%d' % (i - 1)] if i - 1 in redo else chosen[i - 1]
        score(new['review'], [(i, new['r%d' % i]) for i in sorted(redo)])
    chosen = best(shots, takes, scores, parents)
    kind = play.get('transition', 'crossfade')
    finish = {k: play[k] for k in ('look', 'letterbox') if k in play}
    if 'look' not in finish and preset_grade(play) != 'none':
        finish['look'] = preset_grade(play)
    if kind not in ('cut', 'crossfade') and len(shots) > 1:
        finish['transitions'] = ['cut' if shot.get('continue') else kind for shot in shots[1:]]
    final = client.submit(dict(kind='assemble', clips=chosen, transition=kind, **finish,
                               transition_seconds=play.get('transition_seconds', .4), name=play.get('name') or 'drama',
                               label=play.get('title') or 'drama', project=play.get('name')))
    final = client.wait(final['id'])
    report = dict(title=play.get('title'), status=final['status'], video=(final.get('result') or {}).get('video'),
                  seconds=(final.get('result') or {}).get('seconds'), elapsed_seconds=time.monotonic() - started,
                  shots=[dict(id=shot['id'], takes=[dict(job=j, score=scores.get(j)) for j in takes[i]], chosen=chosen[i])
                         for i, shot in enumerate(shots)], assemble=final['id'],
                  unreviewed=[shot['id'] for i, shot in enumerate(shots) if scores.get(chosen[i]) is None])
    return report


def best(shots, takes, scores, parents):
    """The takes to assemble. Shots joined by "continue" are chosen together: of the chains of takes in which
    each take starts from the previous one, the one whose weakest take scores highest (then the highest total,
    then the earliest)."""
    chosen, i = [], 0
    while i < len(shots):
        end = i
        while end + 1 < len(shots) and shots[end + 1].get('continue'):
            end += 1
        def chains(k, parent):
            options = takes[k] if k == i else [j for j in takes[k] if parents.get(j) == parent]
            for take in options:
                if k == end:
                    yield [take]
                else:
                    for rest in chains(k + 1, take):
                        yield [take] + rest
        found = list(chains(i, None))
        if not found:   # a broken chain cannot happen through run(); keep each shot's best take
            found = [[max(takes[k], key=lambda j: scores.get(j) or 0) for k in range(i, end + 1)]]
        order = {take: n for k in range(i, end + 1) for n, take in enumerate(takes[k])}
        value = lambda chain: (min(scores.get(j) or 0 for j in chain), sum(scores.get(j) or 0 for j in chain),
                               -sum(order[j] for j in chain))
        chosen += max(found, key=value)
        i = end + 1
    return chosen


def main(client, path, *, dry_run=False):
    play = EXAMPLE if path == 'example' else json.loads(open(path, encoding='utf-8').read())
    if dry_run:
        return dict(prompts={shot['id']: prompt(play, shot) for shot in check(play)['shots']
                             if not (shot.get('idea') and not shot.get('action'))}, batch={'jobs': batch(play)})
    import sys
    return run(client, play, log=lambda text: print(text, file=sys.stderr, flush=True))
