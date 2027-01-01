// Ensemble shot (fork addition): two or more cast characters in one shot with their faces held, from an opening picture.
import { api } from '../../scripts/api.js';
import { agentGet } from './agent_session.js';
import { ensureStyle } from './report_card.js';
import { videoShape } from './picture_to_video.js';

// Where the page shows an input picture from, for a first frame that came without its address.
const inputURL = name => { const at = name.lastIndexOf('/'); return api.apiURL('/view?' + new URLSearchParams({type: 'input', subfolder: at < 0 ? '' : name.slice(0, at), filename: name.slice(at + 1)})); };
const el = (tag, text, cls) => { const e = document.createElement(tag); if (text != null) e.textContent = text; if (cls) e.className = cls; return e; };
const post = (path, body) => api.fetchApi(path, {method: 'POST', headers: {'Content-Type': 'application/json', 'X-FreeVideo-Library': '1'}, body: JSON.stringify(body)});

// preset {cards, prompt, opening, openingURL, seconds}: from Create, the characters its prompt names, the prompt, its first frame
// (an input name, and where to show it from) and the length.
export async function openEnsemble(t = (en) => en, preset = {}) {
    ensureStyle();
    const dialog = el('dialog', null, 'fv-report-card fv-ens');   // the Report Card dialog's look
    const body = el('div');
    const make = el('button', t('Make the shot', '生成'), 'fv-rc-primary');
    const close = el('button', t('Close', '关闭'));
    close.onclick = () => dialog.close();
    dialog.addEventListener('close', () => dialog.remove());
    dialog.append(el('h2', t('Ensemble shot', '多人镜头')),
        el('p', t('Two or more of your characters in one shot, starting on your opening picture. Their cast card photos keep their faces.', '多人同框：从开场图开始，用角色卡照片保持面孔。'), 'fv-rc-note'),
        body, el('div', null, 'fv-rc-actions'));
    dialog.lastElementChild.append(make, close);
    document.body.append(dialog);
    dialog.showModal();

    const cards = await agentGet(api, '/freevideo/agent/cast?kind=character&limit=200').then(r => r.json()).then(d => d.cards || []).catch(() => []);
    // Characters as toggle chips; with fewer than two cards, a way to the Cast shelf instead.
    const picks = el('div', null, 'fv-ens-picks');
    const boxes = cards.map(card => {
        const label = el('label', null, 'fv-ens-pick'); const box = el('input'); box.type = 'checkbox'; box.value = card.id; box.checked = (preset.cards || []).includes(card.id);
        label.append(box, el('span', card.name || t('Character', '角色'))); picks.append(label); return box;
    });
    // Four people is the limit (one opening picture + four faces fill the model's nine pictures with seconds; 11 Dec 2026).
    const limit = el('p', t('Four people is the limit. Three or fewer hold faces best.', '最多四人；三人或更少时面孔最稳定。'), 'fv-rc-note');
    const showLimit = () => { limit.hidden = boxes.filter(b => b.checked).length < 4; };
    for (const box of boxes) box.addEventListener('change', () => {
        if (box.checked && boxes.filter(b => b.checked).length > 4) box.checked = false;
        showLimit();
    });
    showLimit();
    if (cards.length < 2) {
        const need = el('p', cards.length ? t('An ensemble shot needs at least two character cards. Add another in Cast.', '多人镜头至少需要两张角色卡，请在角色页再添加一个。')
            : t('Make at least two character cards in Cast first.', '请先在角色页创建至少两张角色卡。'), 'fv-rc-note');
        // Until there are two cards the way on is Cast, so the gold moves there and Make the shot steps back.
        const go = el('button', t('Open Cast', '打开角色'), 'fv-rc-primary'); make.classList.remove('fv-rc-primary');
        go.type = 'button'; go.onclick = async () => { dialog.close(); (await import('./library.js')).openLibrary(t, {tab: 'cast'}); };
        picks.append(need, go);
    }
    // The opening picture: a Choose button and a small preview of the picture chosen (or dropped on the box).
    const file = el('input'); file.type = 'file'; file.accept = 'image/*';
    const chooseFile = el('label', t('Choose a picture', '选择图片'), 'fv-ens-file'); chooseFile.prepend(file);
    const thumb = el('img', null, 'fv-ens-thumb'); thumb.alt = ''; thumb.hidden = true;
    const fileName = el('span', preset.opening ? t('Using the first frame from Create. Choose a picture to use another.', '使用创作面板的首帧；也可另选图片。')
        : t('The first frame of the shot, with everyone in place. Or drop a picture here.', '镜头的第一帧，人物已就位。也可以把图片拖到这里。'), 'fv-rc-note');
    const opening = el('div', null, 'fv-ens-opening'); opening.append(thumb, chooseFile, fileName);
    if (preset.opening) { thumb.src = preset.openingURL || inputURL(preset.opening); thumb.hidden = false; }
    const showFile = () => {
        const chosen = file.files[0]; if (!chosen) return;
        if (thumb.src) URL.revokeObjectURL(thumb.src);
        thumb.src = URL.createObjectURL(chosen); thumb.hidden = false; fileName.textContent = chosen.name;
    };
    file.addEventListener('change', showFile);
    opening.addEventListener('dragover', event => { if (event.dataTransfer?.types?.includes('Files')) { event.preventDefault(); opening.dataset.over = ''; } });
    opening.addEventListener('dragleave', () => { delete opening.dataset.over; });
    opening.addEventListener('drop', event => {
        delete opening.dataset.over;
        const dropped = [...(event.dataTransfer?.files || [])].find(f => f.type.startsWith('image/')); if (!dropped) return;
        event.preventDefault(); const list = new DataTransfer(); list.items.add(dropped); file.files = list.files; showFile();
    });
    dialog.addEventListener('close', () => { if (thumb.src) URL.revokeObjectURL(thumb.src); });
    const prompt = el('textarea'); prompt.rows = 5; prompt.style.width = '100%';
    if (preset.prompt) prompt.value = String(preset.prompt).replace(/@(\S+)/g, '$1');   // names, not @ mentions
    prompt.placeholder = t('The setting, who stands where, the action second by second, and any spoken line.', '描述场景、站位、动作和台词。');
    const seconds = el('input'); seconds.type = 'number'; seconds.min = '5'; seconds.max = '15'; seconds.value = String(preset.seconds || 10);
    const camera = el('select');   // camera path presets (plan 6.1): a guide clip from the opening picture, as depth
    for (const [value, words] of [['', t('Still camera (none)', '不加运镜')], ['push_in', t('Push in', '推近')], ['pull_out', t('Pull out', '拉远')],
                                  ['pan_left', t('Pan left', '左摇')], ['pan_right', t('Pan right', '右摇')], ['crane_up', t('Crane up', '升')],
                                  ['crane_down', t('Crane down', '降')], ['orbit_left', t('Orbit left', '左环绕')], ['orbit_right', t('Orbit right', '右环绕')]]) {
        const o = el('option', words); o.value = value; camera.append(o);
    }
    const interaction = el('select');   // interaction templates (plan 6.2): timed beats between the first two characters
    for (const [value, words] of [['', t('None', '无')], ['handshake', t('Handshake', '握手')], ['hand_on_back', t('Hand on the back', '手扶后背')],
                                  ['pass_glass', t('Passing a glass', '递酒杯')], ['cheers', t('Toast (cheers)', '碰杯')], ['walk_together', t('Walking side by side', '并肩走')]]) {
        const o = el('option', words); o.value = value; interaction.append(o);
    }
    const quality = el('select');
    for (const [value, words] of [['fast', t("Fast: Eclipse's engine, a few minutes", '快速')], ['draft', t('ComfyUI draft: about 9 minutes for 10 s', '草稿')],
                                  ['full', t('ComfyUI full quality: about 45 minutes for 10 s', '高质量')]]) { const o = el('option', words); o.value = value; quality.append(o); }
    const takes = el('select');
    for (const n of [1, 2, 3, 4]) { const o = el('option', n === 1 ? t('1 take', '1 个版本') : t('{n} takes, keep the best', '{n} 个版本，保留最佳', { n })); o.value = String(n); takes.append(o); }
    takes.value = '2';
    // The same seed with the same words, people and picture gives the same takes, so two settings can be compared.
    const seed = el('input'); seed.type = 'number'; seed.min = '0'; seed.step = '1'; seed.placeholder = t('Random', '随机');
    // Short: no summary and less said about each person (a community method, to compare with the standard layout).
    const layout = el('select');
    for (const [value, words] of [['standard', t('Standard', '标准')], ['short', t('Short (test)', '精简（测试）')]]) { const o = el('option', words); o.value = value; layout.append(o); }
    const status = el('p', null, 'fv-rc-note');
    const field = (label, input, cls = '') => { const box = el('label', null, 'fv-ens-field' + (cls ? ' ' + cls : '')); box.append(el('span', label, 'fv-ens-label'), input); return box; };
    const section = (label, input) => { const box = el('div', null, 'fv-ens-field'); box.append(el('span', label, 'fv-ens-label'), input); return box; };
    const settings = el('div', null, 'fv-ens-grid');
    settings.append(field(t('Seconds', '秒数'), seconds), field(t('Takes', '版本'), takes), field(t('Camera move', '运镜'), camera),
                    field(t('Interaction', '互动'), interaction), field(t('Seed', '种子'), seed), field(t('Prompt style', '提示词样式'), layout),
                    field(t('Quality', '质量'), quality, 'fv-ens-wide'));
    body.append(section(t('Characters', '角色'), picks), limit, section(t('Opening picture', '开场图'), opening), field(t('What happens', '画面内容'), prompt), settings);
    body.append(status);

    make.onclick = async () => {
        const chosen = boxes.filter(b => b.checked).map(b => b.value);
        if (chosen.length < 2) { status.className = 'fv-rc-fail'; status.textContent = t('Pick at least two characters.', '至少选择两个角色。'); picks.querySelector('input')?.focus(); return; }
        if (!file.files[0] && !preset.opening) { status.className = 'fv-rc-fail'; status.textContent = t('Choose an opening picture.', '请选择开场图。'); return; }
        if (seed.value !== '' && !(Number.isSafeInteger(Number(seed.value)) && Number(seed.value) >= 0) || seed.validity?.badInput) { status.className = 'fv-rc-fail'; status.textContent = t('The seed is a whole number, or empty for a random one.', '种子应为整数，留空则随机。'); seed.focus(); return; }
        if (!prompt.value.trim()) { status.className = 'fv-rc-fail'; status.textContent = t('Write what happens in the shot.', '请填写提示词。'); prompt.focus(); return; }
        status.className = 'fv-rc-note';
        make.disabled = true;
        try {
            let opening = preset.opening;
            if (file.files[0]) {
                const form = new FormData(); form.append('image', file.files[0]); form.append('subfolder', 'freevideo/ensemble'); form.append('type', 'input');
                const uploaded = await (await api.fetchApi('/upload/image', {method: 'POST', body: form})).json();
                opening = (uploaded.subfolder ? uploaded.subfolder + '/' : '') + uploaded.name;
            }
            // The video takes the picture's shape. It was always 9:16, which cut a wide picture of two people down to its middle.
            await thumb.decode().catch(() => {});
            const shape = thumb.naturalWidth ? videoShape(thumb.naturalWidth / thumb.naturalHeight) : {};
            setTimeout(() => globalThis.dispatchEvent(new Event('freevideo-activity')), 600);   // shows in the top bar's Tasks
            const response = await post('/freevideo/ensemble', {cards: chosen, opening, ...shape, prompt: prompt.value, seconds: Number(seconds.value) || 10,
                                                                quality: quality.value === 'draft' ? 'draft' : 'full', engine: quality.value === 'fast' ? 'fast' : 'comfy', seed: seed.value === '' ? Math.floor(Math.random() * 1e9) : Number(seed.value), layout: layout.value, takes: Number(takes.value), ...(camera.value ? {camera: camera.value} : {}), ...(interaction.value ? {interaction: interaction.value} : {})});
            if (!response.ok) throw new Error(await response.text());
            const {id} = await response.json();
            for (;;) {
                await new Promise(r => setTimeout(r, 5000));
                const state = await (await api.fetchApi('/freevideo/ensemble?' + new URLSearchParams({id}))).json();
                if (state.phase === 'failed') throw new Error(state.error);
                status.textContent = (state.takes_planned > 1 ? t('Take {n} of {count}: ', '第 {n}/{count} 个：', { n: state.take_number, count: state.takes_planned }) : '') + ({queued: t('Waiting for the GPU…', '排队中…'), preparing: t('Preparing the ensemble model (first time only)…', '准备模型…'), rendering: t('Rendering…', '生成中…'), checking: t('Checking faces…', '检查中…')}[state.phase] || '');
                if (state.phase === 'complete') {
                    const report = state.report;
                    status.textContent = (state.results?.length > 1 ? t('Best of {n} takes: ', '{n} 个版本中最佳：', { n: state.results.length }) : '') + (state.take ? t('Saved in Creations. ', '已保存到作品。') : t('Saved to ', '已保存：') + state.video + ' · ') + report.faces.map(f => f.text).join(' · ')
                        + (state.camera_note ? ' · ' + t('Depth model not downloaded, so the camera move is flatter.', '未下载深度模型，运镜会更平。') : '');
                    status.className = report.passed ? 'fv-rc-pass' : 'fv-rc-fail';
                    break;
                }
            }
        } catch (error) { status.textContent = error.message; status.className = 'fv-rc-fail'; }
        finally { make.disabled = false; }
    };
}
