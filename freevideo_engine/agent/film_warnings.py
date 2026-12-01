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
                     'to shot. Add a voice clip to the cast card to keep one voice.'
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
    if not faces and carded:
        found.append('The face check is not working on this computer, so takes are not scored for likeness and the film '
                     'keeps takes without it. Settings, Page check says what is missing.')
    if not speech and speakers:
        found.append('The speech check is not working on this computer, so spoken lines and lip sync are not checked. '
                     'Settings, Page check says what is missing.')
    return found
