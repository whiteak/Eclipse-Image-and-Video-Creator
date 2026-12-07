"""Setting the face pass mark again for another face model (fork addition).

Face scores of two models are on different scales, so the 0.72 pass mark set on buffalo_l cannot be carried over to
AuraFace (report_card.face_model). This scores saved takes with both, pairs each cast member's middle score, and says
which AuraFace score sits where 0.72 does. No rendering and no GPU: it only reads takes that are already there.

    python -m freevideo_engine.report_card.face_scale <ComfyUI output folder> <ComfyUI input folder> <take id> [<take id> ...]
    python -m freevideo_engine.report_card.face_scale <output> <input> --recent 40     the 40 latest takes with cast faces
    python -m freevideo_engine.report_card.face_scale --fetch                          fetch AuraFace for the face checker

Use at least ten takes, with good and bad faces among them. With ten or more scored faces the scale is saved
(face-scale.json beside the checkers): after a restart Eclipse scores faces with AuraFace and reads every mark (the
pass mark, someone else, the conversation allowance, ...) on its scale, with no setting to change. AuraFace is the
default even without the file (report_card.AURAFACE_SCALE); FREEVIDEO_FACE_MODEL=buffalo_l goes back to buffalo_l.
"""
import os
import json
import sys

OLD, NEW, MARK = 'buffalo_l', 'auraface', .72
ENOUGH = 10     # pairs before the mark is worth trusting


def medians(result, cards, min_px=80):
    """{name: middle score} of one face-checker answer, as the Report Card scores a take."""
    from . import assign
    known = [c['name'] for c in cards if c['name'] in result.get('refs', {})]
    tracks, _ = assign(result['samples'], known, min_px)
    found = {}
    for name, track in tracks.items():
        values = sorted(p['score'] for p in track if p.get('score') is not None)
        if values:
            found[name] = values[len(values) // 2]
    return found


def mark(pairs, old_mark=MARK):
    """The new model's pass mark from (old score, new score) pairs: the least-squares line through them, read at the
    old mark. Returns dict(mark, slope, offset, pairs, agree) where agree is the share of pairs the two marks judge
    the same way; None with fewer than three pairs or no spread to fit."""
    import numpy as np
    if len(pairs) < 3:
        return None
    old, new = np.array([p[0] for p in pairs], float), np.array([p[1] for p in pairs], float)
    if old.std() < 1e-6:
        return None
    slope, offset = np.polyfit(old, new, 1)
    value = float(slope * old_mark + offset)
    if not 0 < value < 1:
        return None
    agree = float(np.mean((old >= old_mark) == (new >= value)))
    return dict(mark=round(value, 3), slope=round(float(slope), 3), offset=round(float(offset), 3), pairs=len(pairs),
                agree=round(agree, 2), enough=len(pairs) >= ENOUGH)


def recent(output_root, count):
    """Folders of the latest saved takes whose Report Card scored a cast face, newest first."""
    from pathlib import Path
    from . import FILE
    found = []
    for card in Path(output_root, 'FreeVideo').glob('*/*/' + FILE):
        try:
            faces = json.loads(card.read_text(encoding='utf-8')).get('faces') or ()
        except (OSError, ValueError):
            continue
        if any(f.get('median') is not None for f in faces) and (card.parent / 'video.mp4').is_file():
            found.append((card.stat().st_mtime, card.parent))
    return [folder for _, folder in sorted(found, reverse=True)[:count]]


def fetch(run=None):
    """Fetches AuraFace into the folder the face checker reads it from; returns '' or what went wrong."""
    import subprocess
    from . import face_python, face_root
    from .checkers import MODEL
    python = face_python()
    if not python:
        return 'no face checker: press Set up under Settings, Page check, Film checks first'
    target = os.path.join(face_root(NEW), 'models', NEW)
    result = (run or subprocess.run)([python, '-c', MODEL['auraface'], target], capture_output=True, text=True, timeout=1800)
    return '' if result.returncode == 0 else (result.stderr or result.stdout or 'failed').strip().splitlines()[-1]


def save(result):
    """Keeps the scale where the Report Card reads it (report_card.saved_scale)."""
    from . import scale_file
    path = scale_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(dict(model=NEW, **result), indent=1), encoding='utf-8')
    return path


def compare(output_root, input_root, identities, run=None):
    """Scores each saved take with both models; returns dict(rows=[{take, name, old, new}], result=mark(...), skipped)."""
    from . import cast_cards, run_faces, take_folder
    run = run or run_faces
    rows, skipped = [], []
    for identity in identities:
        name = getattr(identity, 'name', identity)
        try:
            folder = identity if hasattr(identity, 'is_dir') else take_folder(output_root, identity)
            cards = cast_cards(output_root, input_root, folder)
            if not cards:
                raise ValueError('no cast cards in this take')
            old = medians(run(folder / 'video.mp4', cards, model=OLD), cards)
            new = medians(run(folder / 'video.mp4', cards, model=NEW), cards)
        except Exception as error:  # noqa: BLE001 - one unreadable take does not stop the comparison
            skipped.append(dict(take=name, why=str(error) or type(error).__name__))
            continue
        rows += [dict(take=getattr(identity, 'name', identity), name=name, old=round(old[name], 3), new=round(new[name], 3)) for name in old if name in new]
    return dict(rows=rows, result=mark([(r['old'], r['new']) for r in rows]), skipped=skipped)


def main(argv):
    if argv[:1] == ['--fetch']:
        wrong = fetch()
        print(wrong or 'AuraFace is ready for the face checker.')
        return 1 if wrong else 0
    if len(argv) == 4 and argv[2] == '--recent':
        identities = recent(argv[0], int(argv[3]))
    elif len(argv) >= 3:
        identities = argv[2:]
    else:
        print(__doc__)
        return 2
    found = compare(argv[0], argv[1], identities)
    for row in found['rows']:
        print('%-28s %-16s %s %.3f   %s %.3f' % (row['take'][:28], row['name'][:16], OLD, row['old'], NEW, row['new']))
    for row in found['skipped']:
        print('skipped %s: %s' % (row['take'], row['why']))
    result = found['result']
    if result is None:
        print('Not enough scored faces to set a pass mark (at least three are needed, ten or more to trust it).')
        return 1
    print('\nWhere %s scores %.2f, %s scores %.3f. The two marks agree on %d%% of %d faces.'
          % (OLD, MARK, NEW, result['mark'], round(100 * result['agree']), result['pairs']))
    if not result['enough']:
        print('That is from fewer than %d faces: add more takes. Nothing was saved.' % ENOUGH)
        print(json.dumps(result))
        return 1
    print('Saved to %s. Restart Eclipse to score faces with %s.' % (save(result), NEW))
    print(json.dumps(result))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
