// The phone review page (/freevideo/review): the films made here, each shot with the take that is in the film, what the
// checks said about it, and two buttons, keep it or film it again. It stands alone: no part of the main page loads
// with it, and inside the main page this file does nothing.
import { agentGet, agentPost } from './agent_session.js';

const api = {fetchApi: (path, options) => fetch(path, options)};
const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
const button = (label, cls, run) => { const b = el('button', cls, label); b.type = 'button'; b.onclick = run; return b; };
const KEPT = 'eclipse.review.kept';
const kept = () => { try { return JSON.parse(localStorage.getItem(KEPT) || '{}'); } catch { return {}; } };
const keep = key => { const all = kept(); all[key] = 1; try { localStorage.setItem(KEPT, JSON.stringify(all)); } catch { /* shown for this visit only */ } };

/** What the checks said about one take, in a few plain lines: [{text, bad}]. */
export function takeLines(take) {
    const qa = take?.qa;
    if (!qa) return [{text: 'Not checked yet.', bad: false}];
    const rows = (qa.problems || []).map(text => ({text: String(text), bad: true}));
    for (const text of qa.notes || []) rows.push({text: String(text), bad: false});
    if (!rows.length) rows.push({text: qa.ok === false ? 'The check failed without a reason.' : 'All checks passed.', bad: qa.ok === false});
    return rows;
}

/** The take a shot shows for review: the one in the film, else the newest finished one. */
export function shownTake(shot) {
    const usable = (shot?.takes || []).filter(take => take.state === 'succeeded' && !take.stale && take.library_id && !take.cleared);
    return usable.find(take => take.take === shot.chosen) || usable.at(-1) || null;
}

const videoURL = library => '/view?' + new URLSearchParams({filename: 'video.mp4', subfolder: 'FreeVideo/' + library, type: 'output'});

export function mountReview(root) {
    const style = el('style');
    style.textContent = `
        body { margin: 0; background: #10151e; color: #e7edf7; font: 16px/1.5 system-ui, 'Segoe UI', sans-serif; }
        .rv { max-width: 640px; margin: 0 auto; padding: 14px 14px 60px; }
        .rv h1 { font-size: 20px; margin: 6px 0 12px; } .rv h2 { font-size: 17px; margin: 0 0 6px; }
        .rv button { font: inherit; padding: 12px 14px; border-radius: 10px; border: 1px solid #3a475a; background: #1f2937; color: inherit; min-height: 46px; }
        .rv button.go { background: #d9b45a; color: #17130a; border-color: #d9b45a; font-weight: 600; }
        .rv button:disabled { opacity: .55; }
        .rv-film { display: block; width: 100%; text-align: left; margin: 0 0 8px; }
        .rv-film small, .rv-note { color: #a5b3c6; font-size: 14px; display: block; }
        .rv-shot { border: 1px solid #2a3443; border-radius: 12px; background: #1a222e; padding: 12px; margin: 0 0 14px; }
        .rv-shot[data-state="kept"] { border-color: #3f7d57; } .rv-shot[data-state="again"] { border-color: #b58a2e; }
        .rv-shot video { width: 100%; max-height: 70vh; border-radius: 8px; background: #000; }
        .rv-lines { margin: 8px 0; padding: 0 0 0 18px; font-size: 14px; } .rv-lines .bad { color: #ff9d8a; }
        .rv-row { display: flex; gap: 8px; flex-wrap: wrap; } .rv-row > * { flex: 1 1 140px; }
        .rv input { font: inherit; width: 100%; box-sizing: border-box; padding: 12px; border-radius: 10px; border: 1px solid #3a475a; background: #0f141c; color: inherit; margin: 8px 0; }
        .rv-say { min-height: 22px; font-size: 14px; color: #a5b3c6; } .rv-say.bad { color: #ff9d8a; }
        .rv-bar { position: sticky; bottom: 0; background: #10151e; padding: 10px 0; }`;
    document.head.append(style);
    const page = el('main', 'rv');
    root.replaceChildren(page);

    async function films() {
        page.replaceChildren(el('h1', null, 'Review films'), el('p', 'rv-note', 'Loading…'));
        const response = await agentGet(api, '/freevideo/agent/v1/drama?limit=30').catch(() => null);
        const rows = response?.ok ? (await response.json().catch(() => ({}))).productions || [] : null;
        page.replaceChildren(el('h1', null, 'Review films'));
        if (!rows) { page.append(el('p', 'rv-say bad', 'Could not reach Eclipse. Check that it is running, then pull down to reload.')); return; }
        if (!rows.length) { page.append(el('p', 'rv-note', 'No films yet.')); return; }
        for (const row of rows) {
            const words = {finished: 'Finished', failed: 'Stopped', cancelled: 'Stopped'}[row.status] || (row.paused ? 'Paused' : 'Filming');
            const item = button('', 'rv-film', () => film(row.id));
            item.append(el('strong', null, row.title || 'Film'), el('small', null, `${words} · ${row.shots} shots${row.error_en ? ' · ' + row.error_en : ''}`));
            page.append(item);
        }
    }

    async function film(identity) {
        page.replaceChildren(el('p', 'rv-note', 'Loading…'));
        const response = await agentGet(api, `/freevideo/agent/v1/drama/${encodeURIComponent(identity)}`).catch(() => null);
        const view = response?.ok ? await response.json().catch(() => null) : null;
        const back = button('← All films', '', films);
        if (!view) { page.replaceChildren(back, el('p', 'rv-say bad', 'Could not read the film. Try again.')); return; }
        const say = el('p', 'rv-say'); say.setAttribute('role', 'status');
        const tell = (text, bad = false) => { say.textContent = text; say.className = bad ? 'rv-say bad' : 'rv-say'; };
        const send = async (path, body) => {
            const answer = await agentPost(api, `/freevideo/agent/drama/${encodeURIComponent(identity)}${path}`, body).catch(() => null);
            if (answer?.ok) return true;
            const reason = answer ? (await answer.json().catch(() => ({}))).error?.message : '';
            tell(reason || 'That did not go through. Try again.', true);
            return false;
        };
        const output = (view.outputs || []).at(-1);
        page.replaceChildren(back, el('h1', null, view.title || 'Film'));
        if (output?.library_id) {
            const whole = el('video'); whole.src = videoURL(output.library_id); whole.controls = true; whole.playsInline = true; whole.preload = 'metadata';
            whole.style.cssText = 'width:100%;max-height:70vh;border-radius:8px;background:#000';
            page.append(el('p', 'rv-note', output.report?.summary || 'The whole film:'), whole);
        } else page.append(el('p', 'rv-note', view.error_en || (view.status === 'finished' ? '' : 'Still filming. Shots appear here as they finish.')));
        const already = kept();
        let asked = 0;
        for (const shot of view.shots || []) {
            const take = shownTake(shot);
            const card = el('section', 'rv-shot');
            card.append(el('h2', null, `Shot ${shot.index}: ${shot.id}`));
            if (!take) { card.append(el('p', 'rv-note', shot.state === 'failed' ? 'No usable take.' : 'Not filmed yet.')); page.append(card); continue; }
            const key = `${identity}:${shot.id}:${take.job}`;
            const video = el('video'); video.src = videoURL(take.library_id); video.controls = true; video.playsInline = true; video.preload = 'metadata';
            const lines = el('ul', 'rv-lines');
            for (const row of takeLines(take)) lines.append(el('li', row.bad ? 'bad' : '', row.text));
            const usable = (shot.takes || []).filter(item => item.state === 'succeeded' && !item.stale && item.library_id && !item.cleared).length;
            const note = el('input'); note.type = 'text'; note.maxLength = 400; note.placeholder = 'What to change (optional)'; note.setAttribute('aria-label', 'What to change');
            const good = button(already[key] ? 'Kept ✓' : 'Keep it', 'go', () => { keep(key); card.dataset.state = 'kept'; good.textContent = 'Kept ✓'; });
            const again = button('Film it again', '', async () => {
                again.disabled = good.disabled = true;
                if (await send(`/shots/${encodeURIComponent(shot.id)}/reshoot`, note.value.trim() ? {note: note.value.trim()} : {})) {
                    card.dataset.state = 'again'; again.textContent = 'Asked for a new take'; asked++;
                    tell(`${asked} shot${asked === 1 ? '' : 's'} will be filmed again. Reload later to see the new takes, then press Join the film again.`);
                } else again.disabled = good.disabled = false;
            });
            if (already[key]) card.dataset.state = 'kept';
            const row = el('div', 'rv-row'); row.append(good, again);
            card.append(video, el('span', 'rv-note', `Take ${take.take} of ${usable}${take.take === shot.chosen ? ', in the film' : ''}`), lines, note, row);
            page.append(card);
        }
        const bar = el('div', 'rv-bar');
        const join = button('Join the film again', '', async () => {
            join.disabled = true;
            if (await send('/finish', {})) tell('Joining the film again. Reload in a minute to watch the new cut.');
            else join.disabled = false;
        });
        const tools = el('div', 'rv-row'); tools.append(button('Reload', '', () => film(identity)), join);
        bar.append(say, tools);
        page.append(bar);
    }
    void films();
}

if (typeof document !== 'undefined' && document.querySelector('#eclipse-review')) mountReview(document.querySelector('#eclipse-review'));
