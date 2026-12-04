// Tracked graphics (plan 6.3): click the four corners of a flat surface on the first frame, choose a logo, picture or
// screen recording, and Eclipse pins it there through the take (freevideo_engine/tracked_graphics.py).
import { api } from '../../scripts/api.js';
import { ensureStyle } from './report_card.js';

const el = (tag, text, cls) => { const e = document.createElement(tag); if (text != null) e.textContent = text; if (cls) e.className = cls; return e; };
const ORDER = [['top left', '左上'], ['top right', '右上'], ['bottom right', '右下'], ['bottom left', '左下']];

export function openTrackedGraphic(id, t = (en) => en) {
    ensureStyle();
    const dialog = el('dialog', null, 'fv-report-card');
    const say = el('p', null, 'fv-rc-note');
    const stage = el('div'); stage.style.cssText = 'position:relative;display:inline-block;max-width:100%;cursor:crosshair';
    const video = el('video'); video.muted = true; video.preload = 'auto'; video.style.cssText = 'display:block;max-width:100%;max-height:60vh';
    video.src = api.apiURL('/view?' + new URLSearchParams({filename: 'video.mp4', subfolder: 'FreeVideo/' + id, type: 'output'}));
    const marks = el('canvas'); marks.style.cssText = 'position:absolute;inset:0;width:100%;height:100%;pointer-events:none';
    stage.append(video, marks);
    let corners = [];
    const prompt = () => {
        say.textContent = corners.length < 4 ? t('Click the ', '点击平面的') + t(...ORDER[corners.length]) + t(' corner of the surface.', '角。')
            : t('Surface set. Choose the graphic and press Pin it.', '已选好平面。选择图形后点"固定上去"。');
    };
    const draw = () => {
        marks.width = video.videoWidth; marks.height = video.videoHeight;
        const g = marks.getContext('2d'); g.clearRect(0, 0, marks.width, marks.height);
        g.strokeStyle = '#ff3fa4'; g.fillStyle = '#ff3fa4'; g.lineWidth = Math.max(2, marks.width / 300);
        g.beginPath(); corners.forEach(([x, y], i) => (i ? g.lineTo(x, y) : g.moveTo(x, y))); if (corners.length === 4) g.closePath(); g.stroke();
        for (const [x, y] of corners) { g.beginPath(); g.arc(x, y, g.lineWidth * 3, 0, 7); g.fill(); }
    };
    stage.addEventListener('click', event => {
        if (corners.length >= 4 || !video.videoWidth) return;
        const box = video.getBoundingClientRect();
        corners.push([(event.clientX - box.left) * video.videoWidth / box.width, (event.clientY - box.top) * video.videoHeight / box.height]);
        draw(); prompt();
    });
    video.addEventListener('loadeddata', () => { video.currentTime = 0; draw(); prompt(); });
    const again = el('button', t('Pick again', '重新选择')); again.onclick = () => { corners = []; draw(); prompt(); };
    // The graphic: a brand logo already in Eclipse, or a file from this computer (picture or screen recording).
    const pick = el('select');
    const own = el('input'); own.type = 'file'; own.accept = 'image/*,video/*'; own.hidden = true;
    // Each brand made in Eclipse offers its logo; with none, the choice is a file from this computer.
    const upload = el('option', t('A picture or screen recording from this computer…', '从电脑选图片或录屏…')); upload.value = '';
    const hint = el('option', t('Choose the graphic…', '选择图形…')); hint.value = '__none'; hint.disabled = true;
    pick.append(hint, upload); pick.value = '__none';
    api.fetchApi('/freevideo/brands').then(r => r.json()).then(list => {
        const logos = (Array.isArray(list) ? list : []).filter(brand => brand.logo).map(brand => { const o = el('option', `${brand.name} ${t('logo', '标志')}`); o.value = brand.logo; return o; });
        if (!logos.length) return;
        hint.after(...logos); if (pick.value === '__none') pick.value = logos[0].value; prompt();
    }).catch(() => {});
    pick.onchange = () => { if (!pick.value) own.click(); };
    own.onchange = async () => {
        if (!own.files[0]) return;
        say.textContent = t('Uploading…', '正在上传…');
        const form = new FormData(); form.append('image', own.files[0]); form.append('subfolder', 'freevideo/tracked'); form.append('type', 'input');
        const answer = await (await api.fetchApi('/upload/image', {method: 'POST', body: form})).json().catch(() => null);
        if (answer?.name) { const o = el('option', own.files[0].name); o.value = (answer.subfolder ? answer.subfolder + '/' : '') + answer.name; pick.prepend(o); pick.value = o.value; }
        prompt();
    };
    const go = el('button', t('Pin it', '固定上去'));
    go.onclick = async () => {
        if (corners.length < 4) { prompt(); return; }
        if (!pick.value || pick.value === '__none') { say.textContent = t('Choose the graphic to pin first.', '请先选择要固定的图形。'); pick.focus(); return; }
        go.disabled = true; say.textContent = t('Following the surface through the take…', '正在跟踪平面…');
        setTimeout(() => globalThis.dispatchEvent(new Event('freevideo-activity')), 600);
        const response = await api.fetchApi('/freevideo/tracked-graphic', {method: 'POST', headers: {'Content-Type': 'application/json', 'X-FreeVideo-Library': '1'},
            body: JSON.stringify({id, corners: corners.map(([x, y]) => [Math.round(x), Math.round(y)]), graphic: pick.value})});
        const result = await response.json().catch(() => ({}));
        say.textContent = response.ok ? t('Done: ', '完成：') + result.video : (result.error || t('Could not pin it.', '没能固定上去。'));
        say.className = response.ok ? 'fv-rc-pass' : 'fv-rc-fail';
        go.disabled = false;
    };
    const close = el('button', t('Close', '关闭')); close.onclick = () => dialog.close();
    dialog.addEventListener('close', () => { video.removeAttribute('src'); video.load(); dialog.remove(); });
    const actions = el('div', null, 'fv-rc-actions'); actions.append(pick, own, again, go, close);
    dialog.append(el('h2', t('Pin a graphic to a surface', '把图形固定到平面上')), stage, say, actions);
    document.body.append(dialog); dialog.showModal(); prompt();
}
