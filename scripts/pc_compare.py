"""Measures a finished test film and sets it against the approved run, so anything that got worse shows at once.

    python scripts/pc_compare.py <out>/standard.json --history C:\\Projects\\eclipse-tests\\standard-history --label <commit> --script tests/pc-queue/standard-film.json
    python scripts/pc_compare.py --history C:\\Projects\\eclipse-tests\\standard-history --approve [run file]

<out>/standard.json is what scripts/pc_queue.py saves for a film step: the film as Eclipse describes it. The numbers
kept for each run: whether it finished, how long it took, and for every shot the takes it needed, the problems on the
take in the film and each cast face's score. Each finished run is saved in the history folder as a record.

Runs are set against <history>/approved.json, never against the run before: a worse run does not become the next
reference, so small drops cannot add up unseen. approved.json changes only with --approve (Jason's say-so), which
copies a run's record (default: the newest) and refuses one that fails the minimum checks. With --script, every run
must also have every shot of the script with a kept take and a face score for each of its cast. Exit 1 when
something got worse, a minimum check fails, or nothing is approved yet, so a queue marks the step failed.
"""
import argparse
import json
from pathlib import Path
import re
import shutil
import sys
import time

FACE = re.compile(r"([^\s][^']*)'s face (\d\.\d+)")
FACE_DROP, TIME_RISE = .03, .2
APPROVED = 'approved.json'


def measure(view):
    """The numbers of one run from the film's view."""
    shots, seen, twice = {}, set(), []
    for shot in view.get('shots') or []:
        if shot.get('id') in seen:
            twice.append(str(shot.get('id')))
        seen.add(shot.get('id'))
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
    made = dict(status=view.get('status'), seconds=progress.get('elapsed_seconds'), shots=shots)
    if twice:
        made['repeated'] = twice
    return made


def expected(script):
    """{shot id: [cast names]} from a film script: what every run must have."""
    play = script.get('screenplay') if isinstance(script.get('screenplay'), dict) else script
    names = {key: (row or {}).get('name') or key for key, row in (play.get('characters') or {}).items()}
    return {shot['id']: [names.get(who, who) for who in shot.get('cast') or []] for shot in play.get('shots') or []}


def minimum(now, wanted=None):
    """[failed minimum checks]: what any run must have, approved run or not."""
    bad = []
    if now['status'] != 'finished':
        bad.append('The film did not finish (%s).' % now['status'])
    seconds = now.get('seconds')
    if isinstance(seconds, bool) or not isinstance(seconds, (int, float)) or not seconds > 0:
        bad.append('The film\'s time was not recorded (%r).' % (seconds,))
    for name in now.get('repeated') or []:
        bad.append('Shot %s is in the film more than once.' % name)
    for name, shot in now['shots'].items():
        if not shot['kept']:
            bad.append('Shot %s has no kept take.' % name)
    for name, cast in (wanted or {}).items():
        shot = now['shots'].get(name)
        if shot is None:
            bad.append('Shot %s is missing from the film.' % name)
            continue
        for person in cast:
            if shot['kept'] and person not in shot['faces']:
                bad.append("Shot %s: no face score for %s." % (name, person))
    return bad


def compare(before, now):
    """([worse], [better or changed]) in plain words, now set against the approved run before."""
    worse, other = [], []
    if before.get('seconds') and now.get('seconds'):
        change = now['seconds'] / before['seconds'] - 1
        text = 'The film took %.0f min, approved run %.0f min.' % (now['seconds'] / 60, before['seconds'] / 60)
        if change > TIME_RISE:
            worse.append(text)
        elif change < -TIME_RISE:
            other.append(text)
    for name, old in before['shots'].items():
        shot = now['shots'].get(name)
        if shot is None:
            worse.append('Shot %s is missing (it is in the approved run).' % name)
            continue
        if old['kept'] and not shot['kept']:
            worse.append('Shot %s has no kept take now.' % name)
        if shot['takes'] > old['takes']:
            worse.append('Shot %s needed %d takes, approved run %d.' % (name, shot['takes'], old['takes']))
        elif shot['takes'] < old['takes']:
            other.append('Shot %s needed %d takes, approved run %d.' % (name, shot['takes'], old['takes']))
        fresh = [text for text in shot['problems'] if FACE.sub('', text) not in [FACE.sub('', row) for row in old['problems']]]
        if fresh:
            worse.append('Shot %s has new problems: %s' % (name, '; '.join(fresh)[:300]))
        for person, was in old['faces'].items():
            score = shot['faces'].get(person)
            if score is None:
                if shot['kept']:
                    worse.append("Shot %s: no face score for %s now (approved run %.2f)." % (name, person, was))
            elif score < was - FACE_DROP:
                worse.append("Shot %s: %s's face %.2f, approved run %.2f." % (name, person, score, was))
            elif score > was + FACE_DROP:
                other.append("Shot %s: %s's face %.2f, approved run %.2f." % (name, person, score, was))
    for name in now['shots']:
        if name not in before['shots']:
            other.append('Shot %s is new (not in the approved run).' % name)
    return worse, other


def in_words(label, worse, other):
    rows = ['Standard test film, run %s.' % label]
    rows.append('WORSE than the approved run, or below the minimum:' if worse else 'Nothing got worse than the approved run.')
    rows += ['- ' + text for text in worse]
    if other:
        rows.append('Also:')
        rows += ['- ' + text for text in other]
    return '\n'.join(rows) + '\n'


def approve_command(history, record):
    return 'python scripts\\pc_compare.py --history "%s" --approve "%s"' % (history, record)


def keep(history, label, now):
    """Saves a run's record under a name no other run has; returns its path."""
    stem = '%s-%s' % (time.strftime('%Y%m%d-%H%M%S'), re.sub(r'[^A-Za-z0-9_.-]+', '-', str(label))[:40])
    path, n = history / (stem + '.json'), 1
    while path.exists() or path.name == APPROVED:
        n += 1
        path = history / ('%s-%d.json' % (stem, n))
    path.write_text(json.dumps(now, indent=1), encoding='utf-8')
    return path


def run(view_file, history, label, script=None):
    history = Path(history)
    history.mkdir(parents=True, exist_ok=True)
    now = measure(json.loads(Path(view_file).read_text(encoding='utf-8')))
    wanted = expected(json.loads(Path(script).read_text(encoding='utf-8'))) if script else None
    worse, other = minimum(now, wanted), []
    record = keep(history, label, now) if now['status'] == 'finished' else None   # an unfinished run is never kept
    approved = history / APPROVED
    if approved.is_file():
        more, other = compare(json.loads(approved.read_text(encoding='utf-8')), now)
        worse += more
    else:
        worse.append('No approved run to set this against yet.')
        if record and len(worse) == 1:
            other.append('If this run looks right, make it the approved one: ' + approve_command(history, record))
    words = in_words(label, worse, other)
    (history / 'latest.md').write_text(words, encoding='utf-8')
    return worse, words


def approve(history, record=None, script=None):
    """Makes a run's record the approved one (the newest record when none is named). Returns words; raises on refusal."""
    history = Path(history)
    if record:
        path = Path(record) if Path(record).is_file() else history / record
    else:
        records = sorted((path for path in history.glob('*.json') if path.name != APPROVED), key=lambda path: (path.stat().st_mtime, path.name))
        if not records:
            raise ValueError('No runs in %s to approve.' % history)
        path = records[-1]
    now = json.loads(path.read_text(encoding='utf-8'))
    bad = minimum(now, expected(json.loads(Path(script).read_text(encoding='utf-8'))) if script else None)
    if bad:
        raise ValueError('Not approved, %s fails the minimum: %s' % (path.name, ' '.join(bad)))
    approved = history / APPROVED
    if approved.is_file():   # the one it replaces is kept, so going back is a copy
        shutil.copyfile(approved, history / ('approved-until-%s.json.old' % time.strftime('%Y%m%d-%H%M%S')))
    shutil.copyfile(path, approved)
    return 'Approved %s: later runs are set against it.' % path.name


def main(argv=None):
    parser = argparse.ArgumentParser(description='Compare a test film with the approved run.')
    parser.add_argument('view', nargs='?')
    parser.add_argument('--history', required=True)
    parser.add_argument('--label', default='')
    parser.add_argument('--script', help='the film script: every run must have its shots, kept, with every cast face scored')
    parser.add_argument('--approve', nargs='?', const='', metavar='RUN', help='make a run (default the newest) the approved one')
    args = parser.parse_args(argv)
    if args.approve is not None:
        try:
            print(approve(args.history, args.approve or None, args.script))
        except ValueError as error:
            print(error)
            return 1
        return 0
    if not args.view:
        parser.error('give the film\'s view file, or --approve')
    worse, words = run(args.view, args.history, args.label or time.strftime('%d %b %H:%M'), args.script)
    print(words)
    return 1 if worse else 0


if __name__ == '__main__':
    sys.exit(main())
