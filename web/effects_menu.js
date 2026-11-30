// Effects on a finished take (fork addition): clean-up passes (refine details, unblur, remove compression, restore)
// and scene changes (remove people, day to night, relight, expand frame) on LTX 2.5. The original is kept and Undo
// puts it back. effects.py does the work.
import { api } from '../../scripts/api.js';
import { ensureStyle } from './report_card.js';

const el = (tag, text, cls) => { const e = document.createElement(tag); if (text != null) e.textContent = text; if (cls) e.className = cls; return e; };
const headers = {'Content-Type': 'application/json', 'X-FreeVideo-Library': '1'};
const announce = () => setTimeout(() => globalThis.dispatchEvent(new Event('freevideo-activity')), 600);
const gb = bytes => (bytes / 1e9).toFixed(1) + ' GB';
const css = `
.fv-effects .fv-fx-list{display:flex;flex-direction:column;gap:8px;margin:12px 0}
.fv-effects .fv-fx-row{display:flex;gap:12px;align-items:center;justify-content:space-between;padding:10px 12px;border:1px solid var(--fv-line,#2a2a35);border-radius:12px;background:rgb(var(--fv-solid2,23 23 31))}
.fv-effects .fv-fx-row b{display:block;font-weight:600}
.fv-effects .fv-fx-row span{display:block;font-size:12.5px;color:var(--fv-fg2,#cdc8be)}
.fv-effects .fv-fx-row button{flex:none}
.fv-effects .fv-fx-say{min-height:20px;font-size:13px;color:var(--fv-fg2,#cdc8be)}
.fv-effects .fv-fx-say a{color:var(--fv-accent-ink,#f2b544)}
.fv-effects h3{margin:14px 0 0;font-size:13px;letter-spacing:.08em;text-transform:uppercase;color:var(--fv-fg3,#a8a398);font-weight:600}
.fv-effects .fv-fx-row{flex-wrap:wrap}
.fv-effects .fv-fx-opts{flex-basis:100%;display:flex;flex-wrap:wrap;gap:6px}
.fv-effects .fv-fx-opts:empty{display:none}
.fv-effects select,.fv-effects input[type=text]{border:1px solid var(--fv-line,#2a2a35);border-radius:10px;background:var(--fv-shell-bg,#08080b);color:inherit;font:inherit;font-size:13px;padding:5px 8px}
.fv-effects input[type=text]{flex:1;min-width:180px}`;
let styled = false;

async function getJson(path) {
    const response = await api.fetchApi(path, {cache: 'no-store'});
    const body = await response.json().catch(() => null);
    if (!response.ok) throw new Error(body?.error || 'The request failed.');
    return body;
}

async function postJson(path, body) {
    const response = await api.fetchApi(path, {method: 'POST', headers, body: JSON.stringify(body)});
    const answer = await response.json().catch(() => null);
    if (!response.ok) throw new Error(answer?.error || 'The request failed.');
    return answer;
}

// Reads a running effect or download until it ends; resolves with its final state.
function follow(run, onState) {
    return new Promise(resolve => {
        const read = async () => {
            let state = null;
            try { state = await getJson('/freevideo/effects?' + new URLSearchParams({run: run.id})); } catch { /* Read again below. */ }
            if (state) onState(state);
            if (state && (state.phase === 'complete' || state.phase === 'failed')) { resolve(state); return; }
            setTimeout(read, state ? 4000 : 8000);
        };
        void read();
    });
}

// Shows a link in an error that names a Hugging Face page, so the licence can be accepted in one click.
function sayError(say, text) {
    say.replaceChildren();
    const match = /(https:\/\/huggingface\.co\/\S+?)(?=[\s,]|$)/.exec(text || '');
    if (!match) { say.textContent = text; return; }
    const [before, after] = [text.slice(0, match.index), text.slice(match.index + match[1].length)];
    const link = el('a', match[1]); link.href = match[1]; link.target = '_blank'; link.rel = 'noopener';
    say.append(before, link, after);
}

export function openEffects(id, t = (en) => en, {onChange} = {}) {
    ensureStyle();
    if (!styled) { const s = el('style', css); document.head.append(s); styled = true; }
    const dialog = el('dialog', null, 'fv-report-card fv-effects');
    const list = el('div', null, 'fv-fx-list');
    const say = el('p', null, 'fv-fx-say');
    const undo = el('button', t('Undo effect', '撤销效果'));
    const close = el('button', t('Close', '关闭'));
    undo.hidden = true;
    close.onclick = () => dialog.close();
    dialog.addEventListener('close', () => dialog.remove());
    const intro = el('p', t('The shot and the movement stay where they are; only what the effect changes moves. '
        + 'The original is kept, so Undo puts it back. A take is done a few seconds at a time, about a minute or two for each piece.',
    '镜头和动作保持不变，只改变效果相关的部分。原片会保留，可以撤销。视频会分段处理，每段约一两分钟。'), 'fv-rc-note');
    const actions = el('div', null, 'fv-rc-actions'); actions.append(undo, close);
    dialog.append(el('h2', t('Effects', '效果')), intro, list, say, actions);
    document.body.append(dialog);
    dialog.showModal();
    let busy = false;
    const lock = value => { busy = value; for (const b of dialog.querySelectorAll('button')) if (b !== close) b.disabled = value; };

    const render = page => {
        list.replaceChildren();
        if (!page.base) {
            say.textContent = t('LTX 2.5 is not fully installed on this computer, so effects cannot run yet (missing: {parts}).',
                '这台电脑上的 LTX 2.5 没装完整，暂时不能用效果（缺少：{parts}）。').replace('{parts}', page.missing.join(', '));
        }
        undo.hidden = !page.applied;
        if (page.applied) say.textContent = t('This take has {name} on it.', '这条视频已加上：{name}。').replace('{name}', page.applied.label);
        const select = (values, label) => {
            const box = el('select'); box.setAttribute('aria-label', label);
            for (const value of values) { const o = el('option', value); o.value = value; box.append(o); }
            return box;
        };
        let group = null;
        for (const fx of page.effects) {
            if (fx.group !== group) {
                group = fx.group;
                list.append(el('h3', group === 'scene' ? t('Change the scene', '改变场景') : t('Clean up', '清理画面')));
            }
            const row = el('div', null, 'fv-fx-row');
            const text = el('div'); text.append(el('b', t(fx.label, fx.zh)), el('span', fx.tip));
            const go = el('button', fx.installed ? t('Apply', '应用') : t('Download ({size})', '下载（{size}）').replace('{size}', gb(fx.bytes)));
            if (fx.installed) go.className = 'fv-rc-primary';
            go.disabled = busy || (fx.installed && !page.base);
            // Scene changes take their choices here: relight's light and direction, expand's shape, and a description.
            const opts = el('div', null, 'fv-fx-opts'), read = {};
            if (fx.installed && fx.prep === 'relight') {
                const light = select(page.lights, t('Kind of light', '光线类型')), from = select(page.directions, t('Light comes from', '光线方向'));
                opts.append(light, el('span', t('from', '来自')), from);
                read.light = () => light.value; read.direction = () => from.value;
            }
            if (fx.installed && fx.prep === 'expand') {
                const shape = select(page.shapes, t('New shape', '新画幅'));
                opts.append(shape); read.shape = () => shape.value;
            }
            if (fx.installed && fx.group === 'scene' && fx.prep !== 'relight') {
                const say = el('input'); say.type = 'text'; say.maxLength = 400;
                say.placeholder = fx.prep === 'expand' ? t('What is past the edges (optional)', '画面外有什么（可选）') : t('Describe the place (optional)', '描述场景（可选）');
                opts.append(say); read.text = () => say.value.trim();
            }
            go.onclick = () => {
                if (!fx.installed) return download(fx);
                const options = Object.fromEntries(Object.entries(read).map(([key, value]) => [key, value()]));
                return apply(fx, options);
            };
            row.append(text, go, opts); list.append(row);
        }
    };
    const load = async () => {
        try { render(await getJson('/freevideo/effects?' + new URLSearchParams({take: id}))); }
        catch (error) { say.textContent = error.message; }
    };

    const download = async fx => {
        lock(true); say.textContent = t('Downloading {name} ({size})…', '正在下载 {name}（{size}）…').replace('{name}', fx.label).replace('{size}', gb(fx.bytes));
        try {
            const run = await postJson('/freevideo/effects/download', {effect: fx.id}); announce();
            const end = await follow(run, () => {});
            lock(false);
            if (end.phase === 'failed') { sayError(say, end.error); return; }
            say.textContent = t('{name} is ready.', '{name} 已就绪。').replace('{name}', fx.label);
            await load();
        } catch (error) { lock(false); sayError(say, error.message); }
    };

    const apply = async (fx, options = {}) => {
        lock(true); say.textContent = t('Starting {name}…', '正在开始 {name}…').replace('{name}', fx.label);
        try {
            const run = await postJson('/freevideo/effects', {id, effect: fx.id, options}); announce();
            const end = await follow(run, state => {
                if (!dialog.open) return;
                say.textContent = state.phase === 'joining' ? t('Putting the pieces together…', '正在拼接…')
                    : state.phase === 'rendering' ? t('{name}: piece {done} of {all} done.', '{name}：已完成 {done}/{all} 段。')
                        .replace('{name}', fx.label).replace('{done}', String(state.done || 0)).replace('{all}', String(state.pieces || '?'))
                        : t('Waiting for the graphics card…', '等待显卡…');
            });
            lock(false);
            if (end.phase === 'failed') { sayError(say, end.error); return; }
            const faces = (end.report?.faces || []).filter(face => Number.isFinite(face.median));
            const likeness = faces.map(face => `${face.name} ${Math.round(100 * face.median)}`).join(', ');
            say.textContent = t('Done. ', '完成。') + (likeness ? t('Face likeness now: {faces}. ', '人脸相似度：{faces}。').replace('{faces}', likeness) : '')
                + t('Undo puts the original back.', '撤销可恢复原片。');
            onChange?.();
            await load();
        } catch (error) { lock(false); sayError(say, error.message); }
    };

    undo.onclick = async () => {
        lock(true);
        try { await postJson('/freevideo/effects/undo', {id}); say.textContent = t('The original is back.', '已恢复原片。'); onChange?.(); }
        catch (error) { say.textContent = error.message; }
        lock(false); await load();
    };
    void load();
    return dialog;
}
