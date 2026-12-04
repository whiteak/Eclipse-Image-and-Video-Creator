// Review notes (plan 5.5): notes pinned to a time on a take, each with an optional fix, and a retake made from them.
import { api } from '../../scripts/api.js';
import { ensureStyle } from './report_card.js';

const el = (tag, text, cls) => { const e = document.createElement(tag); if (text != null) e.textContent = text; if (cls) e.className = cls; return e; };
const headers = {'Content-Type': 'application/json', 'X-FreeVideo-Library': '1'};
const clock = s => `${Math.floor(s / 60)}:${(s % 60).toFixed(1).padStart(4, '0')}`;
// The library viewer's video, when it is open, gives the time a new note is pinned to.
const playing = () => document.querySelector('.fv-library-viewer:not([hidden]) video');

export function openReviewNotes(id, t = (en) => en) {
    ensureStyle();
    const dialog = el('dialog', null, 'fv-report-card fv-rnotes');
    const list = el('div'), said = el('p', null, 'fv-rc-note');
    let notes = [], retakes = [];
    const time = el('input'); time.type = 'number'; time.min = '0'; time.step = '0.1'; time.style.width = '6em';
    time.setAttribute('aria-label', t('Time in seconds', '时间（秒）'));
    const text = el('input'); text.placeholder = t('What is wrong here', '这里有什么问题'); text.style.flex = '1';
    const fix = el('input'); fix.placeholder = t('Fix for the retake, e.g. keep her dress black (optional)', '重做时的修改，例如：裙子保持黑色（可选）'); fix.style.width = '100%';
    const now = () => { const video = playing(); time.value = video ? video.currentTime.toFixed(1) : time.value || '0'; };
    const draw = () => {
        list.replaceChildren(...notes.map((note, index) => {
            const row = el('div', null, 'fv-rc-take'), words = el('div');
            const jump = el('button', clock(note.t)); jump.title = t('Go to this moment', '跳到这一刻');
            jump.onclick = () => { const video = playing(); if (video) video.currentTime = note.t; };
            words.append(el('div', note.text || '—'));
            if (note.fix) words.append(el('div', t('Fix: ', '修改：') + note.fix, 'fv-rc-note'));
            const remove = el('button', t('Remove', '删除')); remove.onclick = () => { notes.splice(index, 1); void store(); };
            row.append(jump, words, remove); return row;
        }));
        if (!notes.length) list.append(el('p', t('No notes yet. Pause on a moment and add one.', '还没有备注。暂停在某一刻再添加。'), 'fv-rc-note'));
        // One gold button: Add note until there is a note, then Retake with these notes.
        add.classList.toggle('fv-rc-primary', !notes.length); retake.classList.toggle('fv-rc-primary', notes.length > 0); retake.disabled = !notes.length;
        if (retakes.length) list.append(el('p', t('Retakes made from these notes: ', '根据备注做过的重做：') + retakes.map(r => `${r.at} (seed ${r.seed})`).join(', '), 'fv-rc-note'));
    };
    async function store() {
        const response = await api.fetchApi('/freevideo/notes', {method: 'POST', headers, body: JSON.stringify({id, notes})});
        const data = await response.json().catch(() => ({}));
        if (response.ok) { ({notes, retakes} = data); said.textContent = ''; } else said.textContent = data.error || t('Could not save the notes.', '没能保存备注。');
        draw();
    }
    const add = el('button', t('Add note', '添加备注'));
    add.onclick = () => {
        if (!text.value.trim() && !fix.value.trim()) return;
        notes.push({t: Number(time.value) || 0, text: text.value.trim(), fix: fix.value.trim()});
        text.value = fix.value = ''; void store();
    };
    const retake = el('button', t('Retake with these notes', '按备注重做'));
    retake.title = t('A new take with the same pictures and cast; each fix is added to the prompt', '同样的图片和角色再来一条，每条修改会加进提示词');
    retake.onclick = async () => {
        retake.disabled = true;
        const response = await api.fetchApi('/freevideo/notes/retake', {method: 'POST', headers, body: JSON.stringify({id})});
        const data = await response.json().catch(() => ({}));
        said.textContent = response.ok ? t('Retake queued (seed {seed}).', '已加入重做（种子 {seed}）。', {seed: data.seed}) : data.error || t('Could not queue the retake.', '没能加入重做。');
        retake.disabled = false;
        if (response.ok) { const fresh = await (await api.fetchApi('/freevideo/notes?' + new URLSearchParams({id}))).json(); ({notes, retakes} = fresh); draw(); }
    };
    const close = el('button', t('Close', '关闭')); close.onclick = () => dialog.close();
    dialog.addEventListener('close', () => dialog.remove());
    const entry = el('div'); entry.style.cssText = 'display:flex;gap:8px;align-items:center;margin:8px 0';
    const at = el('span', t('At', '时间'), 'fv-rc-note'); at.setAttribute('aria-hidden', 'true');
    const unit = el('span', t('s', '秒'), 'fv-rc-note'); unit.setAttribute('aria-hidden', 'true');
    const pin = el('button', t('Now', '当前')); pin.title = t('Use the paused moment of the open video', '用正在打开的视频暂停的时刻'); pin.onclick = now;
    entry.append(at, time, unit, pin, text);
    const actions = el('div', null, 'fv-rc-actions'); actions.append(add, retake, close);
    dialog.append(el('h2', t('Review notes', '审片备注')), list, entry, fix, said, actions);
    document.body.append(dialog); dialog.showModal(); now();
    api.fetchApi('/freevideo/notes?' + new URLSearchParams({id})).then(r => r.json()).then(data => { notes = data.notes || []; retakes = data.retakes || []; draw(); })
        .catch(() => { said.textContent = t('Could not read the notes.', '没能读取备注。'); });
    draw();
}
