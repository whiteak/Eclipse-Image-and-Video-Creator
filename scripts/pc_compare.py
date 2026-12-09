"""Measures a finished test film and compares it with the run before, so anything that got worse shows at once.

    python scripts/pc_compare.py <out>/standard.json --history C:\\Projects\\eclipse-tests\\standard-history --label <commit>

<out>/standard.json is what scripts/pc_queue.py saves for a film step: the film as Eclipse describes it. The numbers
kept for each run: whether it finished, how long it took, and for every shot the takes it needed, the problems on the
take in the film and each cast face's score. The run is saved in the history folder and set against the one before.
Exit 1 when something got worse, so a queue marks the step failed.
"""
import argparse
import json
from pathlib import Path
import re
import sys
import time

FACE = re.compile(r"([^\s][^']*)'s face (\d\.\d+)")
FACE_DROP, TIME_RISE = .03, .2


def measure(view):
    """The numbers of one run from the film's view."""
    shots = {}
    for shot in view.get('shots') or []:
        takes = [take for take in shot.get('takes') or [] if take.get('state') == 'succeeded']
        chosen = next((take for take in takes if take.get('take') == shot.get('chosen')), None)
        qa = (chosen or {}).get('qa') or {}
        faces = {}
        for text in list(qa.get('problems') or []) + list(qa.get('notes') or []):
            for name, score in FACE.findall(str(text)):
                faces.setdefault(name.strip(), float(score))
        shots[shot['id']] = dict(takes=len(shot.get('takes') or []), kept=chosen is not None,
                                 problems=[str(text) for text in qa.get('problems') or []], faces=faces)
    progress = view.get('progress') or {}
    return dict(status=view.get('status'), seconds=progress.get('elapsed_seconds'), shots=shots)


def compare(before, now):
    """([worse], [better or changed]) in plain words; before may be None (a first run has nothing to set against)."""
    worse, other = [], []
    if now['status'] != 'finished':
        worse.append('The film did not finish (%s).' % now['status'])
    if before is None:
        return worse, ['First run: kept as the one to compare with.']
    if before.get('seconds') and now.get('seconds'):
        change = now['seconds'] / before['seconds'] - 1
        text = 'The film took %.0f min, was %.0f min.' % (now['seconds'] / 60, before['seconds'] / 60)
        if change > TIME_RISE:
            worse.append(text)
        elif change < -TIME_RISE:
            other.append(text)
    for name, shot in now['shots'].items():
        old = before['shots'].get(name)
        if old is None:
            continue
        if old['kept'] and not shot['kept']:
            worse.append('Shot %s has no kept take now.' % name)
        if shot['takes'] > old['takes']:
            worse.append('Shot %s needed %d takes, was %d.' % (name, shot['takes'], old['takes']))
        elif shot['takes'] < old['takes']:
            other.append('Shot %s needed %d takes, was %d.' % (name, shot['takes'], old['takes']))
        fresh = [text for text in shot['problems'] if FACE.sub('', text) not in [FACE.sub('', row) for row in old['problems']]]
        if fresh:
            worse.append('Shot %s has new problems: %s' % (name, '; '.join(fresh)[:300]))
        for person, score in shot['faces'].items():
            was = old['faces'].get(person)
            if was is None:
                continue
            if score < was - FACE_DROP:
                worse.append("Shot %s: %s's face %.2f, was %.2f." % (name, person, score, was))
            elif score > was + FACE_DROP:
                other.append("Shot %s: %s's face %.2f, was %.2f." % (name, person, score, was))
    return worse, other


def in_words(label, worse, other):
    rows = ['Standard test film, run %s.' % label]
    rows.append('WORSE than the run before:' if worse else 'Nothing got worse.')
    rows += ['- ' + text for text in worse]
    if other:
        rows.append('Also:')
        rows += ['- ' + text for text in other]
    return '\n'.join(rows) + '\n'


def run(view_file, history, label):
    history = Path(history)
    history.mkdir(parents=True, exist_ok=True)
    now = measure(json.loads(Path(view_file).read_text(encoding='utf-8')))
    earlier = sorted(history.glob('*.json'))
    before = json.loads(earlier[-1].read_text(encoding='utf-8')) if earlier else None
    worse, other = compare(before, now)
    words = in_words(label, worse, other)
    name = '%s-%s' % (time.strftime('%Y%m%d-%H%M%S'), re.sub(r'[^A-Za-z0-9_.-]+', '-', str(label))[:40])
    if now['status'] == 'finished':      # a run that did not finish is never the one later runs are set against
        (history / (name + '.json')).write_text(json.dumps(now, indent=1), encoding='utf-8')
    (history / 'latest.md').write_text(words, encoding='utf-8')
    return worse, words


def main(argv=None):
    parser = argparse.ArgumentParser(description='Compare a test film with the run before.')
    parser.add_argument('view')
    parser.add_argument('--history', required=True)
    parser.add_argument('--label', default='')
    args = parser.parse_args(argv)
    worse, words = run(args.view, args.history, args.label or time.strftime('%d %b %H:%M'))
    print(words)
    return 1 if worse else 0


if __name__ == '__main__':
    sys.exit(main())
