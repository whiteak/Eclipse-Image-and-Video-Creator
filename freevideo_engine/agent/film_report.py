"""One page per finished film: what each shot's kept take scored, how many takes it needed, and what could not be
checked on this computer. Built from the film's own check results (nothing is measured again), so it can be read
after the fact or sent along with the film."""
import html
import re

FACE = re.compile(r"(.+?)'s face (\d\.\d+)(?:, under (\d\.\d+)|, but (\d\.\d+) at its worst second)?")


def rows(shots):
    """One dict per shot: id, takes made, the kept take, its faces [(name, score, state)], problems, notes worth
    reading and the checks that did not run."""
    from ..report_card import unchecked
    found = []
    for shot in shots:
        takes = [t for t in shot.get('takes') or () if t.get('state') == 'succeeded']
        kept = next((t for t in shot.get('takes') or () if t.get('take') == shot.get('chosen')), None)
        qa = (kept or {}).get('qa') or {}
        faces, problems, notes = [], [], []
        for state, lines in (('fail', qa.get('problems') or ()), ('pass', qa.get('notes') or ())):
            for line in lines:
                match = FACE.fullmatch(str(line))
                if match:
                    name, score, _, dip = match.groups()
                    faces.append((name, float(score), 'fail' if state == 'fail' else 'dip' if dip else 'pass',
                                  float(dip) if dip else None))
                elif state == 'fail':
                    if not BARE_POSE.fullmatch(str(line).strip()):
                        problems.append(str(line))
                elif str(line).startswith(('Made-up talking', 'silent gap')):
                    notes.append(str(line))
        missed = list(dict.fromkeys(unchecked(qa.get('notes')) + (['picture and sound'] if qa.get('error') else [])))
        found.append(dict(id=str(shot.get('id')), takes=len(takes), kept=shot.get('chosen'), checked=kept is not None and 'qa' in kept and kept['qa'] is not None,
                          faces=faces, problems=problems, notes=notes, missed=missed, heard=qa.get('heard')))
    return found


# Takes read before 2 Dec 2026 carry the reader's description of a posture ("Pose at 0.1 s: standing") as a problem,
# right or wrong; a description alone is not a fault, so a report made from such takes leaves it out.
BARE_POSE = re.compile(r'Pose at [\d.]+ s: (?!.*\b(but|not|instead|script|should|while)\b)(standing|sitting|seated|walking|kneeling|lying|leaning|crouching)\b.{0,60}', re.I)


def verdict(found):
    """(state, sentence): 'clean', 'look' (something is worth another look) or 'unchecked' (checks did not run)."""
    weak = [r['id'] for r in found if r['problems'] or any(f[2] == 'fail' for f in r['faces'])]
    missed = sorted({m for r in found for m in r['missed']}) + (['some shots'] if any(not r['checked'] for r in found) else [])
    if weak:
        return 'look', 'Worth another look: %s.' % ', '.join(weak)
    if missed:
        return 'unchecked', 'No problems found, but not everything was checked on this computer: %s.' % ', '.join(missed)
    return 'clean', 'Every shot passed every check.'


STYLE = ('body{font:15px/1.5 system-ui,sans-serif;margin:32px auto;max-width:860px;padding:0 16px;background:#111;color:#eee}'
         'h1{font-size:22px;margin:0 0 4px}p.sum{font-size:16px}table{border-collapse:collapse;width:100%;margin-top:16px}'
         'th,td{text-align:left;padding:8px 10px;border-bottom:1px solid #333;vertical-align:top}th{color:#aaa;font-weight:500}'
         '.pass{color:#7bd88f}.dip{color:#e6c35c}.fail{color:#ff7b72}.unchecked{color:#e6c35c}.look{color:#ff7b72}.clean{color:#7bd88f}'
         'small{color:#999}')


def page(title, shots, continuity=None):
    """The report as a self-contained HTML page; `continuity` ({flags, notes}, report_card.continuity.check) adds a
    Continuity section, each line naming its shot."""
    found = rows(shots)
    state, sentence = verdict(found)
    e = html.escape
    lines = []
    for r in found:
        faces = '<br>'.join('<span class="%s">%s %.2f%s</span>' % (s, e(n), v, ' (%.2f at its worst second)' % d if d is not None else '')
                            for n, v, s, d in r['faces']) or '<small>no cast face scored</small>'
        said = ''.join('<div class="fail">%s</div>' % e(p) for p in r['problems'])
        said += ''.join('<div>%s</div>' % e(n) for n in r['notes'])
        said += ''.join('<div class="unchecked">Not checked: %s</div>' % e(m) for m in r['missed'])
        if not r['checked']:
            said += '<div class="unchecked">This take was not checked.</div>'
        if r['heard']:
            said += '<small>Heard: "%s"</small>' % e(str(r['heard'])[:200])
        lines.append('<tr><td>%s</td><td>%s</td><td>%s</td><td>%s</td></tr>'
                     % (e(r['id']), 'take %s of %d' % (e(str(r['kept'])), r['takes']) if r['kept'] is not None else '-', faces,
                        said or '<span class="pass">clean</span>'))
    return ('<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            '<title>Film report</title><style>%s</style><h1>%s</h1><small>Film report</small><p class="sum %s">%s</p>'
            '<table><tr><th>Shot</th><th>Kept</th><th>Faces</th><th>Checks</th></tr>%s</table>%s</html>'
            % (STYLE, e(title or 'Film'), state, e(sentence), ''.join(lines), _continuity(continuity)))


def _continuity(found):
    if not found:
        return ''
    e = html.escape
    lines = ''.join('<div class="dip">%s</div>' % e(f.get('text') or '') for f in found.get('flags') or ())
    lines += ''.join('<div><small>%s</small></div>' % e(n) for n in found.get('notes') or ())
    return '<h2>Continuity</h2>%s' % (lines or '<span class="pass">Every cut matches.</span>')
