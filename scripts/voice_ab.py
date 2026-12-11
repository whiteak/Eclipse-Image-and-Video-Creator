"""Listen test for the dubbing voice: the same lines in one voice from dots.tts and from CosyVoice3 (11 Dec 2026).

Run on the PC with Eclipse's Python from the repository folder, with nothing else on the graphics card:

    python scripts/voice_ab.py --reference <voice clip (audio or video)> --text "<what the clip says>" --out <folder>

dots.tts is set up first if it is not yet (its own Python under ~/.eclipse/voice-dots, about 5.2 GB of model).
CosyVoice3 runs only when its download is already in place (--models names the model folder when it is not the
default). Each line is written as <backend>-<line>.wav, plus results.json with timings and fit, for a blind listen.
"""
import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from freevideo_engine.dubbing import dots, pack, reference  # noqa: E402

LINES = (
    "Hi, it's really good to see you. I've been looking forward to this all week.",
    "Book in two taps, pay securely, and you're done. It really is that simple.",
    "Honestly? I didn't think tonight could get any better, and then you walked in.",
)
WORDS_PER_SECOND = 2.6   # an even speaking pace: the target each line is fitted to


def run_worker(python, model_dir, runtime, request):
    command = [str(python), '-B', '-X', 'utf8', '-m', 'freevideo_engine.dubbing.worker', str(model_dir), runtime or '']
    started = time.monotonic()
    child = subprocess.run(command, input=json.dumps(request), capture_output=True, text=True, encoding='utf-8',
                           cwd=str(ROOT), env=dict(os.environ, PYTHONPATH=str(ROOT)))
    rows = [json.loads(line) for line in child.stdout.splitlines() if line.startswith('{')]
    last = rows[-1] if rows else dict(phase='failed', error=(child.stderr or '').strip().splitlines()[-1:] or ['no output'])
    return last, round(time.monotonic() - started, 1), child.stderr[-4000:]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--reference', required=True, help='the voice to copy: an audio or video file')
    parser.add_argument('--text', required=True, help='exactly what the reference says')
    parser.add_argument('--out', required=True)
    parser.add_argument('--models', help='model folder holding dubbing/ (default: Eclipse\'s model folder)')
    parser.add_argument('--line', action='append', help='a line to say (repeatable; default: three test lines)')
    args = parser.parse_args(argv)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    ref = out / 'reference.wav'
    seconds = reference.extract(args.reference, ref)
    print('reference: %.1f s' % seconds)

    if not dots.ready():
        print('setting dots.tts up (packages + 5.2 GB model), this takes a while...')
        if dots.main(['setup']) != 0:
            return 1
    lines = args.line or list(LINES)
    report = dict(reference_seconds=seconds, lines=lines, runs={})
    backends = [('dots', dots.own_python(), dots.model_folder(), '')]
    if pack.ready(args.models):
        backends.append(('cosyvoice3', sys.executable, pack.directory(args.models), pack.runtime_path(args.models)))
    else:
        print('CosyVoice3 is not downloaded here, so only dots.tts is made')
    for name, python, model_dir, runtime in backends:
        folder = out / name
        folder.mkdir(exist_ok=True)
        request = dict(backend=name, output_dir=str(folder), seed=7, reference=dict(path=str(ref), text=args.text),
                       lines=[dict(id='%s-%d' % (name, index + 1), text=text,
                                   seconds=round(max(1.5, len(text.split()) / WORDS_PER_SECOND), 2))
                              for index, text in enumerate(lines)])
        result, elapsed, log = run_worker(python, model_dir, runtime, request)
        report['runs'][name] = dict(elapsed_seconds=elapsed, result=result)
        print('%s: %s in %.0f s' % (name, result.get('phase'), elapsed))
        if result.get('phase') != 'complete':
            print(log)
        for row in result.get('lines', ()):
            if row.get('file'):
                os.replace(folder / row['file'], out / row['file'])
    (out / 'results.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    return 0 if all(run['result'].get('phase') == 'complete' for run in report['runs'].values()) else 1


if __name__ == '__main__':
    raise SystemExit(main())
