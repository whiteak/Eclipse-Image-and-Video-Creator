"""What to know before a pasted film is shot (fork addition): things the finished film would show, said at Check.

Each warning is one plain sentence. None of them stops the film: they name what will likely come out weaker and what
to do about it, while changing it still costs nothing. productions.plan adds them to the preview as `warnings`.
"""
from . import drama

FACE_LABELS = ('face', 'front', 'other')   # the card pictures the face check reads (report_card.CARD_LABELS)


def _names(play, keys):
    people = play.get('characters', {})
    names = [people[key].get('name') or key for key in keys]
    return names[0] if len(names) == 1 else ', '.join(names[:-1]) + ' and ' + names[-1]


def _list(ids, limit=6):
    return ', '.join(ids[:limit]) + (' and %d more' % (len(ids) - limit) if len(ids) > limit else '')


# Room a film needs on the drive of the output folder, in GB: takes, retakes and spares (kept for days), the joined cuts
# and the 1080p master, then more for a 4K master. A rough upper end: a film that runs out of room fails hours in.
DISK_BASE_GB, DISK_SHOT_GB, DISK_4K_GB = 3., .5, 6.


def disk_needed_gb(play):
    """About how many GB a film of this screenplay can write before it is finished."""
    need = DISK_BASE_GB + DISK_SHOT_GB * len(play.get('shots') or ())
    return need + (DISK_4K_GB if str(play.get('master') or '').startswith('4k') else 0.)


def disk_warning(play, free_bytes):
    """A sentence when the output folder's drive has less room than the film can need, else None."""
    if not isinstance(free_bytes, (int, float)):
        return None
    free, need = free_bytes / 1e9, disk_needed_gb(play)
    if free >= need:
        return None
    return ('Only %.1f GB is free on the drive that holds the output folder, and this film can need about %.0f GB '
            '(takes, retakes and the master copy). Free some space first (Settings, Storage, Clear up), or the film '
            'may stop part way.' % (free, need))


def warnings(play, cards, *, faces=True, speech=True):
    """play: a checked screenplay. cards: {card id: card or None}. faces / speech: whether this computer can run the
    face check and the speech check."""
    found = []
    people = play.get('characters', {})
    carded = {key: cards.get(person['card']) for key, person in people.items()
              if isinstance(person, dict) and isinstance(person.get('card'), str)}
    shots = play.get('shots', [])
    speakers = {}
    for shot in shots:
        rows = list(shot.get('lines') or []) + [line for cut in shot.get('cuts') or [] for line in cut.get('lines') or []]
        for line in rows:
            speakers.setdefault(line['who'], []).append(shot['id'])
    # Voices: a clip on the card is what keeps one voice through the film.
    silent = [key for key, ids in speakers.items() if len(set(ids)) > 1 and (key not in carded or (carded[key] or {}).get('voice') is None)]
    if silent:
        found.append('%s %s in more than one shot with no voice clip on a cast card, so the voice can change from shot '
                     'to shot. To keep one voice, open Cast, pick the character and press Make a voice or Use a recording.'
                     % (_names(play, silent), 'speaks' if len(silent) == 1 else 'speak'))
    # Faces: a card with no face picture cannot be scored.
    blind = [key for key, card in carded.items() if card is not None
             and not any(row.get('label') in FACE_LABELS for row in card.get('images') or [])]
    if blind:
        found.append('The cast card of %s has no face or front picture, so the face cannot be checked. Add one to the card.'
                     % _names(play, blind))
    # Two cast members in one frame hold their faces less well than one person per shot.
    together = [shot['id'] for shot in shots if len([key for key in drama.cast(play, shot) if key in carded]) >= 2]
    if together:
        found.append('%s %s two or more cast members in one frame (%s). Faces hold best with one person per shot: '
                     'where the story allows, cut between them instead.'
                     % ('One shot' if len(together) == 1 else '%d shots' % len(together),
                        'puts' if len(together) == 1 else 'put', _list(together)))
    # A laugh, tears or a shout with two cast members in the frame: on the PC a couple's laugh never passed the face
    # check however it was worded (0.42 loud, 0.59 soft, 0.62-0.64 as a smile, against 0.72), while one person alone
    # on their own LoRA held 0.73-0.83 (3 Dec 2026).
    feeling = [shot['id'] for shot in shots if shot['id'] in together and drama.BIG_FEELING.search(
        ' '.join(str(row.get('action') or '') for row in [shot] + list(shot.get('cuts') or [])))]
    if feeling:
        found.append('%s %s for a laugh or another big expression with two or more cast members in the frame (%s). '
                     'Their faces will not hold there: it is filmed as a small smile, and still looks less like them. '
                     'Give the laugh to a close-up of one person instead.'
                     % ('One shot' if len(feeling) == 1 else '%d shots' % len(feeling),
                        'asks' if len(feeling) == 1 else 'ask', _list(feeling)))
    # A conversation over cuts with no sides written: the singles cannot be turned toward each other (drama.single_eye_line,
    # 11 Dec 2026), so their eyes may not meet when cut together.
    scenes = {}
    for shot in shots:
        if isinstance(shot.get('scene'), str) and shot['scene']:
            for key in dict.fromkeys(drama._speakers(play, shot)):
                scenes.setdefault(shot['scene'], {}).setdefault(key, set()).add(shot['id'])
    for scene, talkers in scenes.items():
        if len(talkers) < 2 or len(set().union(*talkers.values())) < 2:
            continue
        sides = drama.sides_of_scene(play, scene)
        if any(sides.get(key) not in ('left', 'right') for key in talkers):
            found.append('Say who stands left and who stands right in the "%s" scene\'s blocking, so the single shots look '
                         'at each other.' % scene)
    # A look preset with a style that already says how the picture looks: the preset is left out (drama.preset_skipped).
    skipped = drama.preset_skipped(play)
    if skipped:
        name = drama.LOOK_PRESETS[drama.preset_of(play)]['name']
        found.append(('The style is animated or drawn, so the %s look is left out.' % name) if skipped == 'animated' else
                     ('The script\'s style already describes the look (%s), so the %s look is left out and the script\'s '
                      'own words set it. To use the preset, take those words out of "style".' % (skipped, name)))
    if not faces and carded:
        found.append('The face check is not working on this computer, so takes are not scored for likeness and the film '
                     'keeps takes without it. Settings, Page check says what is missing.')
    if not speech and speakers:
        found.append('The speech check is not working on this computer, so spoken lines and lip sync are not checked. '
                     'Settings, Page check says what is missing.')
    # A shot much longer than its words: the model fills the rest with silent mouthing (8 Dec 2026). Shots fitted when
    # planned are already short; this is the one that keeps its length (a motion, a continuing shot, keep_lengths).
    from . import flow
    long = [shot['id'] for shot in shots if shot.get('lines') and not drama.laid_over(shot) and not shot.get('cuts')
            and drama.shot_seconds(play, shot) > flow.needed(shot) + flow.SLACK + 1]
    if long:
        found.append('%s much longer than %s words (%s), so the person may keep mouthing after the line. Shorten it, '
                     'or give them something to do after they speak.'
                     % ('One shot runs' if len(long) == 1 else '%d shots run' % len(long),
                        'its' if len(long) == 1 else 'their', _list(long)))
    return found
