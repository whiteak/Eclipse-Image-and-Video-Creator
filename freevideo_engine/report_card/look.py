"""Report Card picture questions (plan step 1.1): the installed picture reader (Qwen3-VL, prompt_vlm) is shown four
frames of a take and asked about people count, hands, wardrobe and set. It uses the graphics card, so it runs only
when asked and only while no video renders; the answers are added to the take's Report Card.
"""
import re
import json
import time
from pathlib import Path

FRAMES = 4
WAIT_SECONDS = 600
SYSTEM = ('You check frames of an AI-generated video for continuity mistakes. Look closely and answer only from what '
          'is visible. Never guess: if something cannot be seen, say so.')


def frame_times(count, fps):
    """Four frames spread over the take, skipping the first three frames and the last one (their pops are flagged
    by the frame checks)."""
    first, last = min(3, count - 1), max(0, count - 2)
    return [round(first + (last - first) * i / (FRAMES - 1)) for i in range(FRAMES)]


def save_frames(video, folder, count):
    """Saves the frames as JPEGs in `folder` and returns [(frame index, path)]."""
    import av
    folder.mkdir(parents=True, exist_ok=True)
    wanted = frame_times(count, None)
    saved = []
    with av.open(str(video)) as container:
        for index, frame in enumerate(container.decode(video=0)):
            if index in wanted:
                path = folder / ('frame-%05d.jpg' % index)
                frame.to_image().save(path, quality=90)
                saved.append((index, path))
            if index >= wanted[-1]:
                break
    return saved


def wardrobe_of(card, links):
    """The words that describe what a character wears: the card's LoRA recipe words, else its description."""
    link = links.get(card['id']) if isinstance(links.get(card['id']), dict) else {}
    words = link.get('prompt_suffix') or card.get('description') or ''
    return ' '.join(str(words).split())[:700]


def questions(images, cards, links, action=None):
    """The ask request: images are ComfyUI input names, cards the take's character cards (with 'description')."""
    shown = [dict(file=name, label='frame %d' % (i + 1)) for i, name in enumerate(images)]
    n = len(images)
    rows = [
        # Background and turned-away figures are named: a second copy of a cast member standing behind his own close-up
        # was counted as one person (2 Dec 2026).
        dict(text='How many people are visible in each of the %d frames? Look at the whole picture, the background and '
                  'the edges too: count everyone, including people who are small, far away, out of focus, partly hidden, '
                  'seen from behind or reflected in glass, and count a second copy of the same person as another '
                  'person. Return JSON: {"counts": [one integer per frame]}.' % n, images=shown),
        dict(text='Look at every visible hand. Are there extra, missing, fused or bent-wrong fingers, extra hands or '
                  'limbs, or hands melting into objects? Return JSON: {"problems": [{"frame": number, "what": short '
                  'text}]}, an empty list when the hands look right.', images=shown),
        dict(text='Compare only the set across the frames: the floor, walls and lighting. Ignore the people, what they '
                  'do, and doors opening or closing. Report only a clear change of material or colour (for example a '
                  'black marble floor turning white, or night turning to day). Return JSON: {"changes": [{"frame": '
                  'number, "what": short text}]}, an empty list when the set holds.', images=shown),
    ]
    for card in cards[:5]:
        wear = wardrobe_of(card, links)
        if wear:
            rows.append(dict(text='%s should be wearing: %s. In each frame where %s is visible, check only these: a wrong '
                                  'colour, fabric that is sheer or see-through where it should be solid, a missing item, '
                                  'or an accessory on the wrong side (such as a watch on the wrong wrist). Do not report '
                                  'whether a coat is open or closed, seams, folds, creases or lighting. Return JSON: '
                                  '{"differences": [{"frame": number, "what": short text}]}, an empty list when it matches.'
                                  % (card['name'], wear, card['name']), images=shown))
    if action:
        # Asked last, so the answers before it keep their places (read_answers pairs them by position).
        rows.append(dict(text='The script for this shot says: "%s". Look at frame 1 only. For each person the script '
                              'describes, is their posture what the script says: standing, sitting, lying, kneeling or '
                              'walking? First decide whether every posture matches the script. '
                              'Return JSON: {"posture_matches": true or false, "posture": [{"frame": 1, "what": short text}]}. '
                              'posture_matches is true, with an empty list, when the postures match or the script does not '
                              'say; it is false only for a clear mismatch (for example seated when the script says '
                              'standing), and then "what" names the person, what the script says and what is seen.' % ' '.join(str(action).split())[:600], images=shown[:1]))
    return dict(mode='ask', format='json', max_tokens=500, system=SYSTEM, questions=rows)


def read_answers(request, answers, frames, fps, cards, only=None):
    """Flags and notes from the reader's answers; a reply that is not the asked JSON becomes a note. `only`: how many
    people the shot's prompt says are its only people; then the opening frame does not excuse an extra person (a
    second copy that is there from the first frame used to raise the allowed count to two)."""
    from ..prompt_vlm.rules import parse_json
    flags, notes, at = [], [], lambda k: '%.1f s' % (frames[k - 1] / fps) if 1 <= k <= len(frames) else 'frame %s' % k
    named = [None, None, None] + [c['name'] for c in cards[:5] if c.get('_asked')] + [None]
    for question, answer, name in zip(request['questions'], answers, named):
        try:
            value = parse_json(answer.get('text', ''))[1]
        except ValueError:
            notes.append('The picture reader gave no usable answer to one question.')
            continue
        if not isinstance(value, dict):
            continue
        if 'counts' in value:
            counts = [c for c in value['counts'] if isinstance(c, int)] if isinstance(value['counts'], list) else []
            # People entering is often the story; more people than both the cast and the opening frame is not.
            allowed = only if only is not None else max([len(cards)] + counts[:1])
            extra = [i + 1 for i, c in enumerate(counts) if c > allowed]
            # A shot with no cast card (a waiter at a piano, a hand pouring wine) has nobody to count against: the
            # people in it are whoever the words bring in, and a hand was counted as an extra person (3 Dec 2026).
            if extra and not cards and only is None:
                notes.append('People seen in the four frames: %s.' % '/'.join(map(str, counts)))
            elif extra:
                flags.append(dict(check='people', t=frames[extra[0] - 1] / fps,
                                  text='People count: %s seen, more than the cast cards found and the opening frame (at %s).'
                                       % ('/'.join(map(str, counts)), ', '.join(at(k) for k in extra))))
            elif counts:
                notes.append('People seen in the four frames: %s.' % '/'.join(map(str, counts)))
            continue
        for key, label in (('problems', 'Hands'), ('changes', 'Set'), ('differences', 'Wardrobe'), ('posture', 'Pose')):
            rows = value.get(key)
            # The reader described the posture on every shot ("standing"), right or wrong, and each description counted
            # as a fault: all 13 shots of a film were "worth another look" (2 Dec 2026). Only a stated mismatch counts.
            if key == 'posture' and value.get('posture_matches') is not False:
                continue
            if isinstance(rows, list):
                for row in rows[:4]:
                    if isinstance(row, dict) and isinstance(row.get('what'), str) and row['what'].strip():
                        # Nothing to judge is not a fault: the posture is asked on the opening frame, before a person
                        # the shot brings in has arrived, and fingers hidden behind a bottle are not missing fingers.
                        if key in ('posture', 'problems') and NOT_SEEN.search(row['what']):
                            continue
                        frame = row.get('frame') if isinstance(row.get('frame'), int) else 0
                        who = (' (%s)' % name) if key == 'differences' and name else ''
                        flags.append(dict(check=key, t=frames[frame - 1] / fps if 1 <= frame <= len(frames) else 0,
                                          text='%s%s at %s: %s' % (label, who, at(frame), row['what'].strip()[:160])))
    return flags, notes


def ask(service, request, cancelled=lambda: False):
    """Runs one ask job on the picture reader service and returns its answers."""
    job = service.start('ask', request)['job']
    deadline = time.monotonic() + WAIT_SECONDS
    while time.monotonic() < deadline:
        state = service.status(job)
        if state.get('phase') == 'complete':
            return state['answers']
        if state.get('phase') in ('failed', 'cancelled'):
            raise RuntimeError('the picture reader stopped (%s)' % state.get('error', state['phase']))
        if cancelled():
            service.cancel(job)
        time.sleep(.5)
    service.cancel(job)
    raise RuntimeError('the picture reader took too long')


def look(service, output_root, input_root, identity, report):
    """Asks the picture questions about one take and folds the answers into its Report Card."""
    from . import FILE, cast_cards, take_folder
    from ..lora_studio.cast_loras import read_links
    folder = take_folder(output_root, identity)
    root = Path(input_root).resolve()
    shots = root / 'freevideo' / 'report-card' / identity.replace('/', '-')
    frames = save_frames(folder / 'video.mp4', shots, report['frames'])
    cards = cast_cards(output_root, input_root, folder)
    store = Path(output_root) / 'FreeVideo' / '.agent' / 'jobs' / 'cast'
    for card in cards:   # the description lives on the card itself
        try:
            card['description'] = json.loads((store / (card['id'] + '.json')).read_text(encoding='utf-8'))['card'].get('description')
        except (OSError, ValueError, KeyError, TypeError):
            card['description'] = ''
    links = read_links(input_root)
    try:   # the shot's own words, between "[Shot 1]" and the sound lines of its prompt
        action = (folder / 'prompt.txt').read_text(encoding='utf-8').split('overall_soundscape:')[0]
        action = action.split('[Shot 1]', 1)[-1].strip()
    except OSError:
        action = None
    request = questions([p.relative_to(root).as_posix() for _, p in frames], cards, links, action)
    for card in cards[:5]:
        card['_asked'] = bool(wardrobe_of(card, links))
    answers = ask(service, request)
    fps = report.get('fps') or 24.
    try:
        from . import ONLY_PEOPLE
        import re
        listed = ONLY_PEOPLE.search((folder / 'prompt.txt').read_text(encoding='utf-8'))
        only = len([x for x in re.split(r',| and ', listed.group(1)) if x.strip()]) if listed else None
    except OSError:
        only = None
    flags, notes = read_answers(request, answers, [i for i, _ in frames], fps, cards, only)
    report = dict(report, look=dict(flags=flags, notes=notes, frames=[i for i, _ in frames], at=time.time()))
    report['passed'] = report.get('checks_passed', report['passed']) and not flags
    (folder / FILE).write_text(json.dumps(report, indent=1), encoding='utf-8')
    return report


def picture_questions(image, cards, links, action=None):
    """The ask request for one still (a storyboard picture, input name `image`): people, hands, each card's clothes and
    the posture the shot's words give, asked before any film is shot from it."""
    shown = [dict(file=image, label='the picture')]
    rows = [
        dict(text='How many people are visible in the picture? Look at the whole picture, the background and the edges '
                  'too: count everyone, including people who are small, far away, out of focus, partly hidden, seen from '
                  'behind or reflected in glass, and count a second copy of the same person as another person. '
                  'Return JSON: {"count": integer}.', images=shown),
        dict(text='Look at every visible hand. Are there extra, missing, fused or bent-wrong fingers, extra hands or '
                  'limbs, or hands melting into objects? Return JSON: {"problems": [short text]}, an empty list when '
                  'the hands look right.', images=shown),
        dict(text='Does any person look pasted in: floating above the floor, cut off at an edge of their body, the wrong '
                  'size for the room or for the person beside them, or lit from a clearly different side than the room? '
                  'Return JSON: {"problems": [short text]}, an empty list when everyone sits naturally in the place.',
             images=shown),
    ]
    kinds = ['people', 'hands', 'placing']
    for card in cards[:5]:
        wear = wardrobe_of(card, links)
        if wear:
            rows.append(dict(text='%s should be wearing: %s. If %s is visible, check only these: a wrong colour, fabric '
                                  'that is sheer or see-through where it should be solid, a missing item, or an accessory '
                                  'on the wrong side. Do not report whether a coat is open or closed, seams, folds, '
                                  'creases or lighting. Return JSON: {"problems": [short text]}, an empty list when it '
                                  'matches.' % (card['name'], wear, card['name']), images=shown))
            kinds.append('wardrobe:' + card['name'])
    if action:
        rows.append(dict(text='The script for this moment says: "%s". For each person the script describes, is their '
                              'posture what the script says: standing, sitting, lying, kneeling or walking? Return JSON: '
                              '{"matches": true or false, "problems": [short text]}. matches is true, with an empty list, '
                              'when the postures match or the script does not say; false only for a clear mismatch, and '
                              'then each text names the person, what the script says and what is seen.' % ' '.join(str(action).split())[:600], images=shown))
        kinds.append('posture')
        # Both guests held a menu the script gave only to the waiter, and no check said so (2 Dec 2026).
        rows.append(dict(text='The script for this moment says: "%s". Look at what each person holds or carries. Does '
                              'anyone hold a thing the script gives to somebody else, or are there clearly more of a thing '
                              'than the script says (three menus when one person carries the menus, a glass in each hand)? '
                              'Return JSON: {"matches": true or false, "problems": [short text]}. matches is true, with an '
                              'empty list, when the things held fit the script or the script does not say; false only for '
                              'a clear mismatch.' % ' '.join(str(action).split())[:600], images=shown))
        kinds.append('props')
    return dict(mode='ask', format='json', max_tokens=300, system=SYSTEM, questions=rows), kinds


NOT_SEEN = re.compile(r'\b(no|not|none)\b[^.;]{0,60}\b(visible|in (the )?(frame|picture|shot)|seen|shown)\b|\bno visible\b', re.I)
LABELS = dict(hands='Hands', placing='Placing', posture='Pose', props='Things held')
# A "problem" that says nothing is wrong: the reader listed "James is seated as the script says" beside a real mismatch.
NO_FAULT = re.compile(r"\b(no (issues?|problems?|mismatch\w*)|nothing (is )?wrong|looks? (right|fine|correct|natural|good)|"
                      r"as (described|the script says|scripted|expected)|match(es)? the script|is correct|correctly|none)\b", re.I)
FAULT = re.compile(r"\b(but|not|instead|wrong|missing|extra|should|rather than|however|while the script)\b", re.I)


def brief(text, most=220):
    """`text` in at most `most` characters, cut at a word with an ellipsis rather than mid-word."""
    text = ' '.join(text.split())
    return text if len(text) <= most else text[:most].rsplit(' ', 1)[0].rstrip(',;:') + '…'


def read_picture_answers(kinds, answers, people=None):
    """[{check, text}] from the reader's answers about one still; an unusable answer is left out (the check is advice)."""
    from ..prompt_vlm.rules import parse_json
    flags = []
    for kind, answer in zip(kinds, answers):
        try:
            value = parse_json(answer.get('text', ''))[1]
        except (ValueError, AttributeError):
            continue
        if not isinstance(value, dict):
            continue
        if kind == 'people':
            count = value.get('count')
            if isinstance(count, int) and not isinstance(count, bool) and isinstance(people, int) and people > 0 and count > people:
                flags.append(dict(check='people', text='%d people in the picture, but the shot has %d.' % (count, people)))
            continue
        if kind in ('posture', 'props') and value.get('matches') is not False:
            continue
        label = 'Clothes (%s)' % kind.split(':', 1)[1] if kind.startswith('wardrobe:') else LABELS[kind]
        for what in (value.get('problems') if isinstance(value.get('problems'), list) else [])[:3]:
            what = what.get('what') if isinstance(what, dict) else what
            if isinstance(what, str) and what.strip() and not (NO_FAULT.search(what) and not FAULT.search(what)):
                flags.append(dict(check=kind.split(':')[0], text='%s: %s' % (label, brief(what))))
    return flags


def look_picture(service, output_root, input_root, picture, ids, people=None, words=None):
    """The picture questions on one kept picture under the input folder: dict(flags=[{check, text}])."""
    from . import cast_cards
    from ..lora_studio.cast_loras import read_links
    root = Path(input_root).resolve()
    picture = Path(picture).resolve()
    cards = cast_cards(output_root, input_root, picture.parent / '.none', wanted=ids)
    store = Path(output_root) / 'FreeVideo' / '.agent' / 'jobs' / 'cast'
    for card in cards:
        try:
            card['description'] = json.loads((store / (card['id'] + '.json')).read_text(encoding='utf-8'))['card'].get('description')
        except (OSError, ValueError, KeyError, TypeError):
            card['description'] = ''
    request, kinds = picture_questions(picture.relative_to(root).as_posix(), cards, read_links(input_root), words)
    return dict(flags=read_picture_answers(kinds, ask(service, request), people))
