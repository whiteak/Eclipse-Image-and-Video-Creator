// Ensemble shot (fork addition): two or more cast characters in one shot with their faces held, from an opening picture.
import { api } from '../../scripts/api.js';
import { agentGet } from './agent_session.js';
import { ensureStyle } from './report_card.js';

const el = (tag, text, cls) => { const e = document.createElement(tag); if (text != null) e.textContent = text; if (cls) e.className = cls; return e; };
const post = (path, body) => api.fetchApi(path, {method: 'POST', headers: {'Content-Type': 'application/json', 'X-FreeVideo-Library': '1'}, body: JSON.stringify(body)});

// preset {cards, prompt, opening}: from Create, the characters its prompt names, the prompt, and its first frame (an input name).
export async function openEnsemble(t = (en) => en, preset = {}) {
    ensureStyle();
    const dialog = el('dialog', null, 'fv-report-card');   // the Report Card dialog's look
    const body = el('div');
    const make = el('button', t('Make the shot', '生成'));
    const close = el('button', t('Close', '关闭'));
    close.onclick = () => dialog.close();
    dialog.addEventListener('close', () => dialog.remove());
    dialog.append(el('h2', t('Ensemble shot', '多人镜头')),
        el('p', t('Two or more cast characters in one shot. Their face photos, second photo and outfit still are used as references, and the opening picture is the first frame. No LoRAs.', '多人同框：使用角色卡照片作参考，开场图作首帧。'), 'fv-rc-note'),
        body, el('div', null, 'fv-rc-actions'));
    dialog.lastElementChild.append(make, close);
    document.body.append(dialog);
    dialog.showModal();

    const cards = await agentGet(api, '/freevideo/agent/cast?kind=character&limit=200').then(r => r.json()).then(d => d.cards || []).catch(() => []);
    const picks = el('div');
    const boxes = cards.map(card => { const label = el('label'); const box = el('input'); box.type = 'checkbox'; box.value = card.id; box.checked = (preset.cards || []).includes(card.id); label.append(box, ' ' + card.name); picks.append(el('div')); picks.lastChild.append(label); return box; });
    if (!cards.length) picks.append(el('p', t('Make character cards in the Cast tab first.', '请先在角色页创建角色卡。'), 'fv-rc-fail'));
    const file = el('input'); file.type = 'file'; file.accept = 'image/*';
    // Create's first frame is used as the opening picture unless another is chosen here.
    const opening = el('div'); opening.append(file);
    if (preset.opening) opening.prepend(el('div', t('Using the first frame from Create. Choose a file to use another.', '使用创作面板的首帧；也可另选文件。'), 'fv-rc-note'));
    const prompt = el('textarea'); prompt.rows = 7; prompt.style.width = '100%';
    if (preset.prompt) prompt.value = String(preset.prompt).replace(/@(\S+)/g, '$1');   // names, not @ mentions
    prompt.placeholder = t('What happens: the setting, who stands where, the action second by second, and any spoken line.', '描述场景、站位、动作和台词。');
    const seconds = el('input'); seconds.type = 'number'; seconds.min = '5'; seconds.max = '15'; seconds.value = '10';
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
    const status = el('p', null, 'fv-rc-note');
    for (const [label, input] of [[t('Characters', '角色'), picks], [t('Opening picture (frame one)', '开场图'), opening], [t('Prompt', '提示词'), prompt],
                                  [t('Seconds', '秒数'), seconds], [t('Camera move', '运镜'), camera], [t('Interaction', '互动'), interaction], [t('Quality', '质量'), quality], [t('Takes', '版本'), takes]]) {
        body.append(el('div', label, 'fv-rc-verdict'), input);
    }
    body.append(status);

    make.onclick = async () => {
        const chosen = boxes.filter(b => b.checked).map(b => b.value);
        if (chosen.length < 2) { status.textContent = t('Pick at least two characters.', '至少选择两个角色。'); return; }
        if (!file.files[0] && !preset.opening) { status.textContent = t('Choose an opening picture.', '请选择开场图。'); return; }
        if (!prompt.value.trim()) { status.textContent = t('Write what happens in the shot.', '请填写提示词。'); return; }
        make.disabled = true;
        try {
            let opening = preset.opening;
            if (file.files[0]) {
                const form = new FormData(); form.append('image', file.files[0]); form.append('subfolder', 'freevideo/ensemble'); form.append('type', 'input');
                const uploaded = await (await api.fetchApi('/upload/image', {method: 'POST', body: form})).json();
                opening = (uploaded.subfolder ? uploaded.subfolder + '/' : '') + uploaded.name;
            }
            setTimeout(() => globalThis.dispatchEvent(new Event('freevideo-activity')), 600);   // shows in the top bar's Tasks
            const response = await post('/freevideo/ensemble', {cards: chosen, opening, prompt: prompt.value, seconds: Number(seconds.value) || 10,
                                                                quality: quality.value === 'draft' ? 'draft' : 'full', engine: quality.value === 'fast' ? 'fast' : 'comfy', seed: Math.floor(Math.random() * 1e9), takes: Number(takes.value), ...(camera.value ? {camera: camera.value} : {}), ...(interaction.value ? {interaction: interaction.value} : {})});
            if (!response.ok) throw new Error(await response.text());
            const {id} = await response.json();
            for (;;) {
                await new Promise(r => setTimeout(r, 5000));
                const state = await (await api.fetchApi('/freevideo/ensemble?' + new URLSearchParams({id}))).json();
                if (state.phase === 'failed') throw new Error(state.error);
                status.textContent = (state.takes_planned > 1 ? t('Take {n} of {count}: ', '第 {n}/{count} 个：', { n: state.take_number, count: state.takes_planned }) : '') + ({queued: t('Waiting for the GPU…', '排队中…'), preparing: t('Preparing the ensemble model (first time only)…', '准备模型…'), rendering: t('Rendering…', '生成中…'), checking: t('Checking faces…', '检查中…')}[state.phase] || '');
                if (state.phase === 'complete') {
                    const report = state.report;
                    status.textContent = (state.results?.length > 1 ? t('Best of {n} takes: ', '{n} 个版本中最佳：', { n: state.results.length }) : '') + (state.take ? t('Saved in Creations. ', '已保存到作品。') : t('Saved to ', '已保存：') + state.video + ' · ') + report.faces.map(f => f.text).join(' · ');
                    status.className = report.passed ? 'fv-rc-pass' : 'fv-rc-fail';
                    break;
                }
            }
        } catch (error) { status.textContent = error.message; status.className = 'fv-rc-fail'; }
        finally { make.disabled = false; }
    };
}
