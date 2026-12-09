"""Turned faces judged two ways on saved takes, to decide whether FREEVIDEO_ANGLE_FACES should be on (9 Dec 2026).

Today a face turned toward the other person in a conversation is scored against the card's front-on pictures and
judged at a lowered bar. With FREEVIDEO_ANGLE_FACES=on it also gets its score against the card's three-quarter and
side pictures and is judged at the full bar. This prints both judgements for each person in saved conversation takes,
so they can be held against what Jason's eye said about those takes. Nothing is rendered and nothing is saved.

    python -m freevideo_engine.report_card.angle_check <ComfyUI output folder> <ComfyUI input folder> --recent 30
    python -m freevideo_engine.report_card.angle_check <output> <input> <take folder or id> [...]
"""
import copy
import sys


def judge(output_root, input_root, folder, run=None):
    """[{name, now: summary, angled: summary}] for one take; raises ValueError for a take that cannot be judged."""
    from . import (MIN_FACE_PX, assign, cast_cards, conversation, face_summary, only_cast, run_faces, use_angles)
    cards = cast_cards(output_root, input_root, folder)
    if not any(card.get('angled') for card in cards):
        raise ValueError('no cast card in this take has a three-quarter or side picture')
    result = (run or run_faces)(folder / 'video.mp4', cards)
    min_px = min(MIN_FACE_PX, max(32, round(MIN_FACE_PX * (result.get('height') or 1472) / 1472)))
    known = [c['name'] for c in cards if c['name'] in result.get('refs', {})]
    talking = len(cards) > 1 and conversation(folder)
    rows = {}
    for way, samples in (('now', copy.deepcopy(result['samples'])), ('angled', use_angles(copy.deepcopy(result['samples'])))):
        tracks, _ = assign(samples, known, min_px, strangers=only_cast(folder, known, samples, min_px))
        for card in cards:
            rows.setdefault(card['name'], {})[way] = face_summary(card, tracks.get(card['name'], []), min_px, talking)
    return [dict(name=name, **ways) for name, ways in rows.items()]


def recent_conversations(output_root, count):
    """The latest saved takes filmed as a conversation, newest first."""
    from . import conversation
    from .face_scale import recent
    return [folder for folder in recent(output_root, count * 4) if conversation(folder)][:count]


def _line(summary):
    if not summary.get('scored'):
        return 'not scored'
    return '%.2f at %.2f %s' % (summary['median'], summary['bar'], 'pass' if summary['passed'] else 'FAIL')


def main(argv):
    from pathlib import Path
    from . import take_folder
    if len(argv) == 4 and argv[2] == '--recent':
        folders = recent_conversations(argv[0], int(argv[3]))
    elif len(argv) >= 3:
        folders = [Path(a) if Path(a).is_dir() else take_folder(argv[0], a) for a in argv[2:]]
    else:
        print(__doc__)
        return 2
    changed = 0
    for folder in folders:
        try:
            rows = judge(argv[0], argv[1], Path(folder))
        except Exception as error:  # noqa: BLE001 - one unreadable take does not stop the rest
            print('skipped %s: %s' % (Path(folder).name, error))
            continue
        for row in rows:
            differs = row['now'].get('passed') != row['angled'].get('passed')
            changed += differs
            print('%-30s %-14s now %-22s angled %-22s%s' % (Path(folder).name[:30], row['name'][:14], _line(row['now']),
                                                         _line(row['angled']), '  <- differs' if differs else ''))
    print('\n%d judgements differ. Compare those takes with what Jason said about them before turning it on.' % changed)
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
