// Next steps under a finished take: what the automatic checks found, and the things people do next (another take,
// notes and a retake, the brand finish and social sizes, a pinned graphic), so none of it hides in a menu.
import { api } from '../../scripts/api.js';
import { openReportCard, openFinish, ensureStyle } from './report_card.js';
import { openReviewNotes } from './review_notes.js';
import { openTrackedGraphic } from './tracked_graphics.js';

const css = `
.fv-next{display:flex;flex-wrap:wrap;gap:6px;justify-content:center;align-items:center;margin:6px auto 0;max-width:100%}
.fv-next button{display:inline-flex;align-items:center;gap:6px;padding:5px 11px;border-radius:999px;border:1px solid var(--border-color,#4a4a4a);
  background:rgba(255,255,255,.04);color:inherit;font:12.5px/1.2 system-ui,sans-serif;cursor:pointer}
.fv-next button:hover{background:rgba(255,255,255,.1)}
.fv-next button:disabled{opacity:.55;cursor:default}
.fv-next .fv-next-verdict[data-state=pass]{border-color:#3d7a52;color:#8fe0a9}
.fv-next .fv-next-verdict[data-state=look]{border-color:#8a6a2a;color:#f0c76a}
.fv-next .fv-next-say{flex-basis:100%;text-align:center;font-size:12px;opacity:.8;min-height:0}`;
let styled = false;

const takeId = video => /^FreeVideo\/(.+)\/video\.mp4$/.exec(video || '')?.[1] || null;
const headers = {'Content-Type': 'application/json', 'X-FreeVideo-Library': '1'};

export function nextSteps(record, t = (en) => en) {
    const id = takeId(record?.video);
    const bar = document.createElement('div'); bar.className = 'fv-next';
    if (!id || record.preview) return bar;
    if (!styled) { const s = document.createElement('style'); s.textContent = css; document.head.append(s); styled = true; }
    ensureStyle();
    const button = (text, tip, run) => { const b = document.createElement('button'); b.type = 'button'; b.textContent = text; b.title = tip; b.onclick = run; return b; };
    const say = document.createElement('div'); say.className = 'fv-next-say';
    const verdict = button(t('Checking…', '检查中…'), t('Faces, jumps, cuts and speech, checked on every take', '每条视频都会检查人脸、跳帧、剪切和台词'), () => openReportCard(id, t));
    verdict.className = 'fv-next-verdict';
    // The check runs on its own after each take; it is read a few times until it is there.
    let tries = 0;
    const read = async () => {
        if (!bar.isConnected && tries > 0) return;
        try {
            const response = await api.fetchApi('/freevideo/report-card?' + new URLSearchParams({id}), {cache: 'no-store'});
            const card = response.ok ? await response.json() : null;
            if (card && typeof card.passed === 'boolean') {
                const problems = (card.faces || []).filter(f => f.passed === false).length + (card.flags || []).length;
                verdict.dataset.state = card.passed ? 'pass' : 'look';
                verdict.textContent = card.passed ? t('✓ Checks passed', '✓ 检查通过')
                    : t('⚠ {count} to look at', '⚠ {count} 处要看', {count: problems || 1}).replace('{count}', String(problems || 1));
                return;
            }
        } catch { /* Read again below. */ }
        if (++tries < 12) setTimeout(read, 5000); else verdict.textContent = t('Report card', '成绩单');
    };
    void read();
    const another = button(t('Another take', '再来一条'), t('The same shot again with a new seed: same pictures, cast and settings', '同样的图片、角色和设置，换个种子再来一条'), async () => {
        another.disabled = true;
        const response = await api.fetchApi('/freevideo/remake', {method: 'POST', headers, body: JSON.stringify({id, seed: 'new'})});
        const answer = await response.json().catch(() => ({}));
        say.textContent = response.ok ? t('Another take is queued.', '已加入新的一条。') : (answer.error || t('Could not queue it.', '没能加入。'));
        another.disabled = false;
    });
    const notes = button(t('Notes & retake', '备注与重做'), t('Note what is wrong at a moment, then make a retake that fixes it', '在某一刻写下问题，再按备注重做'), () => openReviewNotes(id, t));
    const finish = button(t('Finish & share', '成片与分享'), t('Brand end card, logo, look and music, and sizes for social posts', '品牌片尾、标志、调色、配乐，以及社交平台尺寸'), () => openFinish(id, t));
    const pin = button(t('Pin a graphic', '固定图形'), t('Pin a logo, picture or screen recording onto a surface in the shot', '把标志、图片或录屏固定到画面里的平面上'), () => openTrackedGraphic(id, t));
    bar.append(verdict, another, notes, finish, pin, say);
    return bar;
}
