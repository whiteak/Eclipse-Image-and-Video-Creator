"""Polish pack (fork addition): a finished film's kept takes, sent to a rented graphics card and brought back better.

Eclipse makes a film on the PC. A larger rented card can then redraw the faces of each kept take from the cast card
photos at full strength (face_detail.py, no quantising, a bigger face window) and make a true 4K copy. This module only
moves files; the rented card runs the same Eclipse with its own models.

- make(): one zip with the film's kept take folders, the cast cards they use and their pictures, the LoRA Studio links
  and the finished film (with its end card when it has one), in the same folder layout as the PC's output and input
  folders, plus polish-manifest.json.
- results(): on the rented card, a zip of what changed: each take folder's new files (the face pass keeps the take's
  original beside it as video.before-face.mp4) and the 4K copies under output/finished/.
- restore(): back on the PC, puts those files in place. A take whose video.mp4 changed since the pack was made (it was
  reshot or redrawn meanwhile) is left alone and named in the answer.

Nothing here knows who is in the film.
"""
import hashlib
import json
import zipfile
from pathlib import Path, PurePosixPath

MANIFEST = 'polish-manifest.json'
VERSION = 1
CAST = PurePosixPath('output/FreeVideo/.agent/jobs/cast')
FILMS = PurePosixPath('output/FreeVideo/.agent/jobs/productions')
LINKS = PurePosixPath('input/lora-studio/links.json')
FINISHED = PurePosixPath('output/finished')
# Files of a take folder the polish needs: the take, what it was made from and its checks. Earlier face clips
# (video.face-*.mp4) are left out: the rented card films its own at a bigger size.
TAKE_FILES = ('video.mp4', 'video.before-face.mp4', 'video.face-detail.json', 'video.report-card.json',
              'video.request.json', 'prompt.txt', 'media.json')


class PolishError(ValueError):
    pass


def _sha(path):
    digest = hashlib.sha256()
    with open(path, 'rb') as stream:
        for block in iter(lambda: stream.read(1 << 20), b''):
            digest.update(block)
    return digest.hexdigest()


def film_record(output_root, film):
    if not isinstance(film, str) or not film.isalnum():
        raise PolishError('Unknown film: %s' % film)
    path = Path(output_root) / Path(*FILMS.parts[1:]) / (film + '.json')
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError) as error:
        raise PolishError('Film %s could not be read (%s)' % (film, type(error).__name__)) from None


def kept_takes(record):
    """[(shot id, take library id)] of the film's chosen takes, in film order."""
    found = []
    for shot in record['state']['shots']:
        for take in shot.get('takes') or ():
            if take.get('take') == shot.get('chosen') and take.get('library_id'):
                found.append((shot.get('id'), take['library_id']))
                break
    return found


def finished_film(record):
    """The newest joined film as the page shows it: the copy with the end card when there is one, else None."""
    branded = record.get('branded') or {}
    for output in reversed(record['state'].get('outputs') or ()):
        video = (branded.get(output.get('job')) or {}).get('video')
        if video:
            return Path(video)
    return None


def _card_pictures(card):
    for image in card.get('images') or ():
        name = ((image or {}).get('media') or {}).get('file')
        if isinstance(name, str) and name:
            yield name


def make(output_root, input_root, film, out):
    """Write the pack for `film` to `out` (a .zip). Returns its manifest."""
    output_root, input_root = Path(output_root).resolve(), Path(input_root).resolve()
    record = film_record(output_root, film)
    takes = kept_takes(record)
    if not takes:
        raise PolishError('The film has no kept takes yet')
    entries = {}     # name in the zip -> file on disk

    def add(name, path):
        path = Path(path)
        if path.is_file():
            entries[str(name)] = path

    rows = []
    for shot, take in takes:
        folder = output_root / 'FreeVideo' / take
        if not (folder / 'video.mp4').is_file():
            raise PolishError('Take %s has no video' % take)
        for name in TAKE_FILES:
            add(PurePosixPath('output/FreeVideo') / take / name, folder / name)
        rows.append(dict(shot=shot, take=take, sha256=_sha(folder / 'video.mp4')))
    cards = []
    for path in sorted((output_root / Path(*CAST.parts[1:])).glob('*.json')):
        try:
            card = json.loads(path.read_text(encoding='utf-8')).get('card') or {}
        except (OSError, ValueError, AttributeError):
            continue
        if card.get('kind') != 'character':
            continue
        cards.append(card.get('name'))
        add(CAST / path.name, path)
        for name in _card_pictures(card):
            source = (input_root / name).resolve()
            if source.is_relative_to(input_root):
                add(PurePosixPath('input') / PurePosixPath(source.relative_to(input_root).as_posix()), source)
    add(LINKS, input_root / Path(*LINKS.parts[1:]))
    finished = finished_film(record)
    film_file = None
    if finished is not None and finished.is_file() and finished.resolve().is_relative_to(output_root):
        film_file = PurePosixPath('output') / PurePosixPath(finished.resolve().relative_to(output_root).as_posix())
        add(film_file, finished)
    manifest = dict(version=VERSION, film=film, title=record['state'].get('title') or
                    (record['state'].get('screenplay') or {}).get('title'), takes=rows, cards=cards,
                    finished=str(film_file) if film_file else None)
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out, 'w', zipfile.ZIP_STORED) as pack:     # videos do not compress
        pack.writestr(MANIFEST, json.dumps(manifest, indent=1))
        for name, path in sorted(entries.items()):
            pack.write(path, name)
    return manifest


def _safe_names(pack):
    for info in pack.infolist():
        name = PurePosixPath(info.filename)
        if info.is_dir():
            continue
        if name.is_absolute() or '..' in name.parts or (name.parts[0] not in ('output', 'input') and str(name) != MANIFEST):
            raise PolishError('The pack has a file outside its folders: %s' % info.filename)
        yield info, name


def unpack(pack_path, root):
    """On the rented card: lay a pack's files out under `root` (root/output, root/input). Returns its manifest."""
    root = Path(root).resolve()
    with zipfile.ZipFile(pack_path) as pack:
        manifest = json.loads(pack.read(MANIFEST))
        for info, name in _safe_names(pack):
            if str(name) == MANIFEST:
                continue
            target = root.joinpath(*name.parts)
            target.parent.mkdir(parents=True, exist_ok=True)
            with pack.open(info) as source, open(target, 'wb') as sink:
                while True:
                    block = source.read(1 << 20)
                    if not block:
                        break
                    sink.write(block)
    (root / MANIFEST).write_text(json.dumps(manifest, indent=1), encoding='utf-8')
    return manifest


def results(root, out, extra=()):
    """On the rented card: zip what the polish made under `root` for the PC: each take's changed files and the files
    under output/finished whose names hold '-polish-'. `extra`: more paths under root to send (frames to compare)."""
    root = Path(root).resolve()
    manifest = json.loads((root / MANIFEST).read_text(encoding='utf-8'))
    names = []
    for row in manifest['takes']:
        folder = root / 'output' / 'FreeVideo' / row['take']
        for path in sorted(folder.glob('*')):
            if path.is_file() and (path.name in TAKE_FILES or path.name.startswith('video.polish')):
                names.append(path)
    names += sorted(p for p in (root / Path(*FINISHED.parts)).glob('*-polish-*') if p.is_file())
    names += [root / p for p in extra if (root / p).is_file()]
    with zipfile.ZipFile(out, 'w', zipfile.ZIP_STORED) as pack:
        pack.writestr(MANIFEST, json.dumps(manifest, indent=1))
        for path in names:
            pack.write(path, path.resolve().relative_to(root).as_posix())
    return [p.relative_to(root).as_posix() for p in names]


def restore(output_root, input_root, result_path):
    """Back on the PC: put a results zip in place. Returns dict(placed=[...], skipped=[{take, why}])."""
    output_root = Path(output_root).resolve()
    placed, skipped = [], []
    with zipfile.ZipFile(result_path) as pack:
        manifest = json.loads(pack.read(MANIFEST))
        changed = set()
        for row in manifest['takes']:
            video = output_root / 'FreeVideo' / row['take'] / 'video.mp4'
            before = output_root / 'FreeVideo' / row['take'] / 'video.before-face.mp4'
            current = video if video.is_file() else None
            # The take as packed is either still video.mp4, or already kept aside as the original by an earlier restore.
            if current is None or (_sha(current) != row['sha256']
                                   and not (before.is_file() and _sha(before) == row['sha256'])):
                changed.add(row['take'])
                skipped.append(dict(take=row['take'], why='the take changed on the PC after the pack was made'))
        for info, name in _safe_names(pack):
            if str(name) == MANIFEST or name.parts[0] != 'output':
                continue
            if any(str(name).startswith('output/FreeVideo/%s/' % take) for take in changed):
                continue
            target = output_root.joinpath(*name.parts[1:])
            if not target.resolve().is_relative_to(output_root):
                raise PolishError('The results have a file outside the output folder')
            target.parent.mkdir(parents=True, exist_ok=True)
            if name.name == 'video.mp4' and target.is_file():
                keep = target.with_name('video.before-face.mp4')
                if not keep.is_file():
                    target.replace(keep)   # the face pass's own rule: the original stays beside the take for Undo
            with pack.open(info) as source, open(target, 'wb') as sink:
                while True:
                    block = source.read(1 << 20)
                    if not block:
                        break
                    sink.write(block)
            placed.append(str(name))
    return dict(placed=placed, skipped=skipped)


def main(argv=None):
    import argparse
    parser = argparse.ArgumentParser(description='Eclipse polish pack: send a finished film to a rented card and back.')
    sub = parser.add_subparsers(dest='do', required=True)
    one = sub.add_parser('make')
    one.add_argument('output_root'), one.add_argument('input_root'), one.add_argument('film'), one.add_argument('out')
    two = sub.add_parser('unpack')
    two.add_argument('pack'), two.add_argument('root')
    three = sub.add_parser('results')
    three.add_argument('root'), three.add_argument('out'), three.add_argument('extra', nargs='*')
    four = sub.add_parser('restore')
    four.add_argument('output_root'), four.add_argument('input_root'), four.add_argument('results')
    args = parser.parse_args(argv)
    if args.do == 'make':
        answer = make(args.output_root, args.input_root, args.film, args.out)
    elif args.do == 'unpack':
        answer = unpack(args.pack, args.root)
    elif args.do == 'results':
        answer = results(args.root, args.out, args.extra)
    else:
        answer = restore(args.output_root, args.input_root, args.results)
    print(json.dumps(answer, indent=1))


if __name__ == '__main__':
    main()
