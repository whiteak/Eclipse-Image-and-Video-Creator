// Next steps under a finished take: what the automatic checks found, and the things people do next (another take,
// notes and a retake, the brand finish and social sizes, a pinned graphic), so none of it hides in a menu.
import { api } from '../../scripts/api.js';
import { openReportCard, openFinish, openRanking, ensureStyle } from './report_card.js';
import { openReviewNotes } from './review_notes.js';
import { openTrackedGraphic } from './tracked_graphics.js';
import { openEffects } from './effects_menu.js';

const css = `
.fv-next{display:flex;flex-wrap:wrap;gap:8px;justify-content:center;align-items:center;margin:8px auto 0;max-width:100%;font-family:var(--fv-font,system-ui,sans-serif)}
.fv-next button{display:inline-flex;align-items:center;gap:6px;min-height:32px;padding:0 10px;border-radius:999px;border:1px solid var(--fv-line,#3a3a44);
  background:rgb(var(--fv-solid2,30 30 36));color:var(--fv-fg2,#d8d3c8);font:500 12px/1.2 var(--fv-font,system-ui,sans-serif);cursor:pointer;white-space:nowrap;
  transition:border-color .12s,color .12s,background .12s}
.fv-next button:hover:not(:disabled){border-color:var(--fv-accent-line,#8a6a2a);color:var(--fv-fg,#f4f1ea)}
.fv-next button:disabled{opacity:.55;cursor:default}
.fv-next button svg{width:15px;height:15px;flex:none;fill:none;stroke:currentColor;stroke-width:1.6;stroke-linecap:round;stroke-linejoin:round;opacity:.9}
.fv-next .fv-next-actions{flex-basis:100%;display:flex;flex-wrap:wrap;justify-content:center;align-items:center;gap:6px 16px}
.fv-next .fv-next-group{display:inline-flex;flex-wrap:wrap;justify-content:center;gap:6px}
.fv-next button.fv-next-finish{border-color:var(--fv-accent-line,#8a6a2a);color:var(--fv-accent-ink,#f2b544);font-weight:600}
.fv-next .fv-next-verdict[data-state=pass]{border-color:#3d7a52;color:#8fe0a9}
.fv-next .fv-next-verdict[data-state=look]{border-color:#8a6a2a;color:#f0c76a}
:root[data-theme=light] .fv-next .fv-next-verdict[data-state=pass]{border-color:#7cc49a;color:#1f7a44}
:root[data-theme=light] .fv-next .fv-next-verdict[data-state=look]{border-color:#d9b46a;color:#8a5a00}
.fv-next .fv-next-say{flex-basis:100%;text-align:center;font-size:12px;color:var(--fv-fg2,#cdc8be);min-height:0}
.fv-next .fv-next-say:empty{display:none}
.fv-next .fv-next-checks{display:flex;flex-wrap:wrap;justify-content:center;gap:6px;margin:0;padding:0;list-style:none}
.fv-next .fv-next-checks:empty{display:none}
.fv-next .fv-next-checks li{display:inline-flex;align-items:center;gap:6px;min-height:28px;padding:0 10px;border-radius:999px;font:12px/1.3 var(--fv-font,system-ui,sans-serif);
  background:transparent;border:1px solid var(--fv-line,#2a2a35);color:var(--fv-fg2,#cdc8be)}
.fv-next .fv-next-checks li::before{content:"";width:7px;height:7px;border-radius:50%;background:#5fcf86}
.fv-next .fv-next-checks li[data-state=look]::before{background:#f0c76a}
.fv-next .fv-next-checks li b{color:var(--fv-fg,#f4f1ea);font-weight:600}
.fv-next button.fv-next-fix{background:var(--fv-accent-fill,#f2b544);border-color:transparent;color:var(--fv-on-accent,#1a1204);font-weight:600}
.fv-next button.fv-next-fix:hover:not(:disabled){background:var(--fv-accent-fill-hover,#ffc65f);color:var(--fv-on-accent,#1a1204)}`;
let styled = false;
const ICONS = {
    again: '<path d="M13 8a5 5 0 1 1-1.5-3.6M13 2.5V5h-2.5"/>',
    best: '<path d="M8 2l1.8 3.7 4 .6-2.9 2.8.7 4L8 11.2l-3.6 1.9.7-4L2.2 6.3l4-.6z"/>',
    notes: '<path d="M3 3.5h10v7H7l-3 2.5v-2.5H3z"/>',
    effects: '<path d="M8 2v2M8 12v2M2 8h2M12 8h2M4 4l1.3 1.3M10.7 10.7 12 12M4 12l1.3-1.3M10.7 5.3 12 4"/><circle cx="8" cy="8" r="2"/>',
    pin: '<path d="M8 14s4.5-4 4.5-7.5a4.5 4.5 0 0 0-9 0C3.5 10 8 14 8 14z"/><circle cx="8" cy="6.5" r="1.6"/>',
    finish: '<path d="M8 10V2.5M5 5.5l3-3 3 3"/><path d="M3 9.5V13h10V9.5"/>',
};

// The checks one by one, in plain words: each face's likeness, the movement, the voice. state 'pass' or 'look'.
const MOTION = new Set(['pop', 'end_pop', 'cut', 'flicker', 'back_to_start', 'walk_back']);
export function checkList(card, t = (en) => en) {
    const rows = [], flags = card?.flags || [];
    const fill = (text, values) => text.replace(/\{(\w+)\}/g, (_, key) => String(values[key]));
    for (const face of card?.faces || []) {
        if (!Number.isFinite(face.median)) continue;
        rows.push({state: face.passed === false ? 'look' : 'pass', name: face.name, value: fill(t('face {score}', '脸 {score}'), {score: Math.round(100 * face.median)})});
    }
    const motion = flags.filter(flag => MOTION.has(flag.check));
    rows.push(motion.length ? {state: 'look', name: t('Movement', '动作'), value: motion.length === 1 ? (motion[0].check === 'pop' ? t('jump at the start', '开头跳帧') : t('1 problem', '1 处问题')) : fill(t('{n} problems', '{n} 处问题'), {n: motion.length})}
        : {state: 'pass', name: t('Movement', '动作'), value: t('smooth', '流畅')});
    const sync = flags.find(flag => flag.check === 'lip_sync');
    const heard = (card?.notes || []).some(note => /^Heard: /.test(note));
    if (sync) rows.push({state: 'look', name: t('Voice', '声音'), value: Number.isFinite(sync.ms) ? fill(t('{ms} ms off the lips', '与口型差 {ms} 毫秒'), {ms: Math.abs(Math.round(sync.ms))}) : t('off the lips', '没对上口型')});
    else if (heard) rows.push({state: 'pass', name: t('Voice', '声音'), value: t('in sync', '口型对齐')});
    const other = flags.filter(flag => !MOTION.has(flag.check) && flag.check !== 'lip_sync').length;
    if (other) rows.push({state: 'look', name: t('Lines', '台词'), value: fill(t('{n} to check', '{n} 处要看'), {n: other})});
    return rows;
}

const takeId = video => /^FreeVideo\/(.+)\/video\.mp4$/.exec(video || '')?.[1] || null;
const headers = {'Content-Type': 'application/json', 'X-FreeVideo-Library': '1'};

export function nextSteps(record, t = (en) => en) {
    const id = takeId(record?.video);
    const bar = document.createElement('div'); bar.className = 'fv-next';
    if (!id || record.preview) return bar;
    if (!styled) { const s = document.createElement('style'); s.textContent = css; document.head.append(s); styled = true; }
    ensureStyle();
    const button = (text, tip, run) => { const b = document.createElement('button'); b.type = 'button'; b.textContent = text; b.title = tip; b.onclick = run; return b; };
    // A small line icon before a button's words (the words stay the button's text, so code that renames it still works).
    const iconed = (b, name) => {
        const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg'); svg.setAttribute('viewBox', '0 0 16 16'); svg.setAttribute('aria-hidden', 'true');
        svg.innerHTML = ICONS[name]; b.prepend(svg); return b;
    };
    const say = document.createElement('div'); say.className = 'fv-next-say';
    const verdict = button(t('Checking…', '检查中…'), t('Faces, jumps, cuts and speech, checked on every take', '每条视频都会检查人脸、跳帧、剪切和台词'), () => {
        openReportCard(id, t);
        // A check run from the report card shows here too once it is closed.
        document.querySelector('dialog.fv-report-card[open]:last-of-type')?.addEventListener('close', () => { tries = 11; void read(); }, {once: true});
    });
    verdict.className = 'fv-next-verdict';
    // The check runs on its own after each take; it is read a few times until it is there.
    let tries = 0;
    const oldTake = () => {
        const made = Date.parse(record.created_at || '');
        if (Number.isFinite(made)) return Date.now() - made > 10 * 60 * 1000;
        const day = /^(\d{4}-\d{2}-\d{2})\//.exec(id)?.[1], now = new Date();
        return !!day && day !== `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}-${String(now.getDate()).padStart(2, '0')}`;
    };
    const read = async () => {
        if (!bar.isConnected && tries > 0) return;
        try {
            const response = await api.fetchApi('/freevideo/report-card?' + new URLSearchParams({id}), {cache: 'no-store'});
            const card = response.ok ? await response.json() : null;
            if (card && typeof card.passed === 'boolean') {
                showCard(card);
                return;
            }
        } catch { /* Read again below. */ }
        // A take made earlier (another day, or over ten minutes ago) that has no card was never checked: say so at once
        // rather than "Checking…" for a minute. A take just made is read again while its check runs.
        if (tries === 0 && oldTake()) { tries = 12; verdict.textContent = t('Check this take', '检查这条'); return; }
        if (++tries < 12) setTimeout(read, 5000); else verdict.textContent = t('Report card', '成绩单');
    };
    // A failed check: its main problem in one line, and one Fix that does the usual cure (cut an opening jump; move a
    // voice that is off the lips; for faces or anything else, another take of the same shot).
    const fix = button(t('Fix it', '修复'), '', () => {});
    fix.hidden = true; fix.classList.add('fv-next-fix');
    const checks = document.createElement('ul'); checks.className = 'fv-next-checks'; checks.setAttribute('aria-label', t('Checks', '检查'));
    const showCard = card => {
        checks.replaceChildren(...checkList(card, t).map(row => {
            const li = document.createElement('li'); li.dataset.state = row.state;
            const name = document.createElement('b'); name.textContent = row.name;
            li.append(name, document.createTextNode(' ' + row.value)); return li;
        }));
        const faces = (card.faces || []).filter(f => f.passed === false), flags = card.flags || [];
        const problems = faces.length + flags.length;
        verdict.dataset.state = card.passed ? 'pass' : 'look';
        verdict.textContent = card.passed ? t('✓ Checks passed', '✓ 检查通过')
            : t('⚠ {count} to look at', '⚠ {count} 处要看', {count: problems || 1}).replace('{count}', String(problems || 1));
        fix.hidden = card.passed;
        if (card.passed) { say.textContent = ''; return; }
        const jump = flags.find(f => f.check === 'pop');
        // A voice off the lips is moved in seconds; it is the Fix only when no face needs a whole new take anyway.
        const sync = !jump && !faces.length ? flags.find(f => f.check === 'lip_sync') : null;
        const main = jump || sync || faces[0] || flags[0];
        // A face in plain words: how alike it looks on a 0-100 scale, against the 72 a good take reaches.
        say.textContent = !jump && faces[0] && Number.isFinite(faces[0].median)
            ? t("{name}'s face looks less like the cast card than it should ({score} out of 100; good takes score 72 or more).",
                '{name} 的脸和角色卡不够像（{score}/100；好的版本在 72 以上）。', {name: faces[0].name, score: Math.round(100 * faces[0].median)})
                .replace('{name}', faces[0].name).replace('{score}', String(Math.round(100 * faces[0].median)))
            : main?.text || '';
        if (jump) {
            fix.textContent = t('Fix it: cut the opening jump', '修复：剪掉开头跳帧');
            fix.title = t('Cuts the first few frames where the picture jumps; the original is kept', '剪掉开头跳帧的几帧，原片会保留');
            fix.onclick = async () => {
                fix.disabled = true; say.textContent = t('Cutting the jump and checking again…', '正在剪掉跳帧并重新检查…');
                const response = await api.fetchApi('/freevideo/report-card/trim', {method: 'POST', headers, body: JSON.stringify({id})});
                const result = await response.json().catch(() => null);
                fix.disabled = false;
                if (response.ok && result) showCard(result); else say.textContent = result?.error || t('Could not cut it.', '没能剪掉。');
            };
        } else if (sync) {
            fix.textContent = t('Fix it: line up the voice', '修复：对齐口型');
            fix.title = t('Moves the sound so the voice meets the lips, in a few seconds with no new take; the original is kept', '移动声音让台词对上口型，几秒完成，无需重拍；原片会保留');
            fix.onclick = async () => {
                fix.disabled = true; say.textContent = t('Lining up the voice and checking again…', '正在对齐口型并重新检查…');
                const response = await api.fetchApi('/freevideo/report-card/sync', {method: 'POST', headers, body: JSON.stringify({id, move: true})});
                const result = await response.json().catch(() => null);
                fix.disabled = false;
                if (response.ok && result) showCard(result); else say.textContent = result?.error || t('Could not line it up.', '没能对齐。');
            };
        } else {
            fix.textContent = t('Fix it: make another take', '修复：再来一条');
            fix.title = t('The same shot with a new seed; faces and movement differ from take to take', '同样的镜头换个种子；每条的人脸和动作都会不同');
            fix.onclick = () => another.click();
        }
    };
    void read();
    const another = button(t('Another take', '再来一条'), t('The same shot again with a new seed: same pictures, cast and settings', '同样的图片、角色和设置，换个种子再来一条'), async () => {
        another.disabled = true;
        const response = await api.fetchApi('/freevideo/remake', {method: 'POST', headers, body: JSON.stringify({id, seed: 'new'})});
        const answer = await response.json().catch(() => ({}));
        say.textContent = response.ok ? t('Another take is queued.', '已加入新的一条。') : (answer.error || t('Could not queue it.', '没能加入。'));
        another.disabled = false;
    });
    // Best of 3: two more takes with new seeds, queued together; once they are made the checks rank all three.
    const best = button(t('Best of 3', '三选一'), t('Two more takes of this shot; the checks pick the best of the three', '再做两条同样的镜头，由检查选出三条中最好的'), async () => {
        best.disabled = true; say.textContent = t('Queuing two more takes…', '正在加入两条新版本…');
        const response = await api.fetchApi('/freevideo/best-of', {method: 'POST', headers, body: JSON.stringify({id, takes: 3})});
        const run = await response.json().catch(() => ({}));
        if (!response.ok) { say.textContent = run.error || t('Could not queue them.', '没能加入。'); best.disabled = false; return; }
        const watch = async () => {
            let state = null;
            try { const r = await api.fetchApi('/freevideo/best-of?' + new URLSearchParams({id: run.id}), {cache: 'no-store'}); state = r.ok ? await r.json() : null; } catch { /* Read again below. */ }
            if (state?.phase === 'complete') { best.disabled = false; say.textContent = ''; openRanking(state.made, t); return; }
            if (state?.phase === 'failed' || !state) { best.disabled = false; say.textContent = state?.error || t('The takes stopped.', '新版本中断了。'); return; }
            if (bar.isConnected) say.textContent = t('Best of 3: {done} of 3 takes made; the best is picked when all are done.', '三选一：已完成 {done}/3 条，全部完成后选出最好的。', {done: state.made.length})
                .replace('{done}', String(state.made.length));
            setTimeout(watch, 10000);
        };
        void watch();
    });
    const notes = button(t('Notes & retake', '备注与重做'), t('Note what is wrong at a moment, then make a retake that fixes it', '在某一刻写下问题，再按备注重做'), () => openReviewNotes(id, t));
    const finish = button(t('Finish & share', '成片与分享'), t('Brand end card, logo, look and music, and sizes for social posts', '品牌片尾、标志、调色、配乐，以及社交平台尺寸'), () => openFinish(id, t));
    const pin = button(t('Pin a graphic', '固定图形'), t('Pin a logo, picture or screen recording onto a surface in the shot', '把标志、图片或录屏固定到画面里的平面上'), () => openTrackedGraphic(id, t));
    // Effects: clean-up passes on the finished take; when one lands or is undone, the shown video loads again.
    const reloadVideo = () => {
        let node = bar.parentElement;
        while (node && !node.querySelector('video')) node = node.parentElement;
        const video = node?.querySelector('video');
        if (!video?.src) return;
        const url = new URL(video.src, location.href); url.searchParams.set('fx', String(Date.now()));
        video.src = url.toString();
        tries = 0; void read();
    };
    const effects = button(t('Effects', '效果'), t('Clean up the picture, remove people, day to night, relight or expand the frame; the original is kept', '清理画面、去掉行人、白天变夜晚、重新布光或扩展画面；原片会保留'),
        () => openEffects(id, t, {onChange: reloadVideo}));
    // The things to do next in three groups: another go at the shot, changes to this take, and finishing it.
    const actions = document.createElement('div'); actions.className = 'fv-next-actions';
    const group = (...buttons) => { const g = document.createElement('div'); g.className = 'fv-next-group'; g.append(...buttons); return g; };
    iconed(another, 'again'); iconed(best, 'best'); iconed(notes, 'notes'); iconed(effects, 'effects'); iconed(pin, 'pin'); iconed(finish, 'finish');
    finish.classList.add('fv-next-finish');
    actions.append(group(another, best), group(notes, effects, pin), group(finish));
    bar.append(verdict, checks, fix, actions, say);
    return bar;
}
