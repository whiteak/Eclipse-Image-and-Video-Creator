"""Runs on the rented card, next to a running Eclipse whose output and input folders are the unpacked polish pack.

    python -I scripts/polish/pod_polish.py <root> [--url http://127.0.0.1:8188] [--upscale workflow.json ...]

For each kept take of the pack (polish-manifest.json under <root>):
1. the face pass (card photos, strong) through Eclipse's own route; it keeps a redrawn face only when the score rose;
2. each --upscale workflow (a ComfyUI API graph saved on the pod, with "%INPUT%" and "%OUTPUT%" where the clip goes)
   makes video.polish-<name>.mp4 beside the take, and the finished film's copy goes to output/finished/*-polish-<name>.mp4;
3. every cast face of each upscaled take is scored again; a copy whose face fell by more than face_detail.MIN_GAIN
   is marked dropped in polish-report.json, so the PC keeps the take before it.
Run with FREEVIDEO_FACE_DETAIL_SIZE (e.g. 1280x768) to give the face pass a bigger window than the PC can.
"""
import argparse
import json
import sys
import time
import urllib.request
import uuid
from pathlib import Path

HEADERS = {'Content-Type': 'application/json', 'X-FreeVideo-Library': '1'}


def call(url, path, body=None, wait=60):
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(url + path, data=data, headers=HEADERS, method='GET' if body is None else 'POST')
    with urllib.request.urlopen(request, timeout=wait) as answer:
        return json.loads(answer.read() or b'{}')


def face_pass(url, take, limit=3600):
    state = call(url, '/freevideo/face-detail', dict(id=take, level='detail-strong', guide='photos'))
    run, started = state.get('run') or state.get('id'), time.time()
    while time.time() - started < limit:
        state = call(url, '/freevideo/face-detail?run=%s' % run)
        if state.get('phase') in ('complete', 'failed', 'error') or state.get('error'):
            return state
        time.sleep(10)
    return dict(error='face pass took longer than %d s' % limit)


def run_graph(url, graph_path, source, target, root, limit=7200):
    """One ComfyUI API graph with %INPUT% / %OUTPUT% filled in (paths under root/output); waits for it to finish."""
    text = Path(graph_path).read_text(encoding='utf-8')
    relative = lambda p: Path(p).resolve().relative_to(Path(root).resolve() / 'output').as_posix()
    graph = json.loads(text.replace('%INPUT%', relative(source)).replace('%OUTPUT%', relative(target)[:-4]))
    prompt = call(url, '/prompt', dict(prompt=graph, client_id=uuid.uuid4().hex))['prompt_id']
    started = time.time()
    while time.time() - started < limit:
        history = call(url, '/history/%s' % prompt)
        if prompt in history:
            status = history[prompt].get('status') or {}
            if status.get('status_str') == 'error':
                raise RuntimeError('upscale graph failed: %s' % json.dumps(status)[:300])
            if status.get('completed'):
                return time.time() - started
        time.sleep(5)
    raise RuntimeError('upscale graph took longer than %d s' % limit)


def scores(root, take, video):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from freevideo_engine.report_card import cast_cards, run_faces
    from freevideo_engine.face_detail import median_score, STEP
    folder = Path(root) / 'output' / 'FreeVideo' / take
    cards = cast_cards(Path(root) / 'output', Path(root) / 'input', folder)
    seen = run_faces(video, cards, step=STEP)
    return {c['name']: median_score(seen['samples'], c['name']) for c in cards}


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument('root')
    parser.add_argument('--url', default='http://127.0.0.1:8188')
    parser.add_argument('--upscale', nargs='*', default=[])
    parser.add_argument('--no-face-pass', action='store_true')
    args = parser.parse_args(argv)
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from freevideo_engine.face_detail import MIN_GAIN
    root = Path(args.root).resolve()
    manifest = json.loads((root / 'polish-manifest.json').read_text(encoding='utf-8'))
    report = dict(film=manifest['film'], takes=[], finished=[])
    for row in manifest['takes']:
        take, entry = row['take'], dict(shot=row['shot'], take=row['take'])
        folder = root / 'output' / 'FreeVideo' / take
        started = time.time()
        if not args.no_face_pass:
            state = face_pass(args.url, take)
            entry['face_pass'] = ((state.get('report') or {}).get('face_detail') or {}).get('people') or state.get('error')
            entry['face_pass_seconds'] = round(time.time() - started)
        base = scores(root, take, folder / 'video.mp4')
        entry['faces'] = base
        for graph in args.upscale:
            name = Path(graph).stem
            target = folder / ('video.polish-%s.mp4' % name)
            seconds = run_graph(args.url, graph, folder / 'video.mp4', target, root)
            after = scores(root, take, target)
            fell = [n for n, v in after.items() if base.get(n) is not None and (v is None or v < base[n] - MIN_GAIN)]
            entry.setdefault('upscaled', {})[name] = dict(seconds=round(seconds), faces=after, dropped=bool(fell), fell=fell)
        report['takes'].append(entry)
        (root / 'polish-report.json').write_text(json.dumps(report, indent=1), encoding='utf-8')
    if manifest.get('finished'):
        film = root / manifest['finished']
        for graph in args.upscale:
            name = Path(graph).stem
            target = film.with_name('%s-polish-%s.mp4' % (film.stem, name))
            report['finished'].append(dict(name=name, file=target.name, seconds=round(run_graph(args.url, graph, film, target, root))))
    (root / 'polish-report.json').write_text(json.dumps(report, indent=1), encoding='utf-8')
    print(json.dumps(report, indent=1))


if __name__ == '__main__':
    main()
