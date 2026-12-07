// The Colour tab: brightness, colour and one-tap starting points of the selected picture parts.
// Nothing is coloured until a person moves a control here; the starting points only move the sliders.
import {row, slider, button, segmented, disabledReason} from './editor_adjust.js';
import {COLOR_DEFAULTS, COLOR_RANGES, colorFields} from './editor_color_fields.js';
import {colorDraft} from './editor_preview_color.js';
import {setColor} from './editor_model.js';
import {SCOPE_MODES, gradePixels, drawScope} from './editor_scopes.js';
import {grabFrame, matchColor, pictureStats} from './editor_color_match.js';
import {sourceKey, mediaURL} from './editor_store.js';

// Starting points: each is just slider positions, shown on the sliders once picked.
export const COLOR_LOOKS = Object.freeze({
    natural: {},
    bright: {exposure: .3, shadows: .15, contrast: -.1},
    punchy: {contrast: .35, saturation: 1.2, midtones: -.05},
    soft: {contrast: -.25, shadows: .2, saturation: .9},
    warm: {temperature: .45, tint: .05, saturation: 1.05},
    cool: {temperature: -.45, saturation: .95},
    mono: {saturation: 0, contrast: .2},
    moody: {exposure: -.2, contrast: .3, saturation: .8, vignette: .45},
});
const SLIDERS = [
    ['exposure', 'Exposure', '曝光', .01],
    ['contrast', 'Contrast', '对比度', .01],
    ['highlights', 'Highlights', '高光', .01],
    ['shadows', 'Shadows', '阴影', .01],
    ['midtones', 'Midtones', '中间调', .01],
    ['saturation', 'Saturation', '饱和度', .01],
    ['temperature', 'Temperature', '色温', .01],
    ['tint', 'Tint', '色调', .01],
    ['vignette', 'Vignette', '暗角', .01],
];
const shown = (key, value) => key === 'exposure' ? `${value > 0 ? '+' : ''}${value.toFixed(2)}` : key === 'saturation' ? `${Math.round(value * 100)}%`
    : `${value > 0 ? '+' : ''}${Math.round(value * 100)}`;

const SCOPE_KEY = 'fv-editor-scope';
export function createAdjustColor({state, t, player = null, sources = null, api = {}, luts = null}) {
    const draft = colorDraft(state), widgets = [], sliders = {};
    let context, container, clip, ids = [], looks, reset, copyAll, summary, scopeMode, scopeCanvas, scopeTimer = null, scopeSeen = '', matchTo, matchButton, matchRow;
    let lutPick, lutStrength, lutRow, lutStrengthRow, lutNote, lutItems = [], lutFile;
    let scope = 'off'; try { scope = SCOPE_MODES.includes(localStorage.getItem(SCOPE_KEY)) ? localStorage.getItem(SCOPE_KEY) : 'off'; } catch {}
    const scopeGrab = document.createElement('canvas'); scopeGrab.width = 256; scopeGrab.height = 144;
    // The scope follows the frame under the playhead, with that part's colour as the sliders have it now.
    function drawScopeNow() {
        if (scope === 'off' || !scopeCanvas?.isConnected || !scopeCanvas.offsetParent) return;
        const video = player?.element?.querySelector('video.fv-ed-visible');
        const at = state.playhead ?? 0, shown = state.record.tracks[0].clips.find(c => c.start <= at && c.start + c.frames > at);
        const color = shown ? draft.of(shown).color : {};
        const seen = JSON.stringify([scope, at, video?.currentTime, video?.currentSrc, color]);
        if (seen === scopeSeen) return; scopeSeen = seen;
        const ctx = scopeGrab.getContext('2d', {willReadFrequently: true});
        if (!video || video.readyState < 2) { scopeCanvas.getContext('2d').clearRect(0, 0, scopeCanvas.width, scopeCanvas.height); return; }
        try {
            ctx.drawImage(video, 0, 0, scopeGrab.width, scopeGrab.height);
            const data = gradePixels(ctx.getImageData(0, 0, scopeGrab.width, scopeGrab.height).data, color);
            drawScope(scopeCanvas, data, scopeGrab.width, scopeGrab.height, scope);
        } catch { /* a picture the browser will not let the page read */ }
    }
    const partsShown = () => state.record.tracks[0].clips.filter(c => c.source);
    const middleOf = c => (c.in + c.frames / 2 + .5) / 24;
    const urlOf = c => { const m = sources?.get(sourceKey(c.source)); return m?.video && !m.missing ? mediaURL(api, m.video) : null; };
    async function match() {
        const reference = partsShown().find(c => c.id === matchTo.value), target = clip;
        if (!reference || !target || container.disabled) return;
        const a = urlOf(target), b = urlOf(reference);
        matchButton.disabled = true; matchButton.textContent = t('Matching…', '匹配中…');
        try {
            const [mine, theirs] = await Promise.all([a && grabFrame(a, middleOf(target)), b && grabFrame(b, middleOf(reference))]);
            if (!mine || !theirs || clip?.id !== target.id) return;
            const fields = matchColor(mine, pictureStats(gradePixels(theirs, colorFields(reference.color))), colorFields(target.color));
            save(t('Match colour', '匹配颜色'), {color: fields});
        } finally { matchButton.disabled = false; matchButton.textContent = t('Match', '匹配'); }
    }
    const keep = node => { widgets.push(node); return node; };
    const pictures = ctx => ctx.clips.filter(c => c.track.kind === 'video' && c.source);
    const locked = () => state.record.tracks[0].locked;
    // Blur and sharpen live on the Effects tab: the colour controls here leave them as they are.
    const detail = () => { const own = colorFields(clip?.color); return Object.fromEntries(['blur', 'sharpen'].filter(k => own[k]).map(k => [k, own[k]])); };
    // A starting point keeps the part's LUT too; Reset colour takes it away.
    const kept = () => { const own = colorFields(clip?.color); return {...detail(), ...Object.fromEntries(['lut', 'lut_amount'].filter(k => own[k] !== undefined).map(k => [k, own[k]]))}; };
    const withoutLut = color => { const {lut, lut_amount, ...rest} = colorFields(color); return rest; };
    const showLuts = () => {
        if (!lutPick) return;
        const own = colorFields(clip?.color), items = [...lutItems];
        if (own.lut && !items.some(item => item.id === own.lut)) items.push({id: own.lut, name: t('LUT file missing', 'LUT 文件不见了')});
        const signature = JSON.stringify(items);
        if (lutPick.dataset.items !== signature) {
            lutPick.replaceChildren(...[{id: '', name: t('None', '无')}, ...items].map(item => { const o = document.createElement('option'); o.value = item.id; o.textContent = item.name; return o; }));
            lutPick.dataset.items = signature;
        }
        lutPick.value = own.lut || '';
        lutStrengthRow.hidden = lutNote.hidden = !own.lut;
        if (document.activeElement !== lutStrength.input) lutStrength.value = own.lut_amount ?? 1;
    };
    const loadLuts = () => luts?.list().then(items => { lutItems = Array.isArray(items) ? items : []; showLuts(); }).catch(() => {});
    const save = (label, fields, targets = ids) => {
        draft.clear();
        if (!targets.length || container?.disabled) return;
        state.apply(label, record => setColor(record, targets, fields));
    };
    const currentColor = () => colorFields(draft.value?.ids.includes(clip?.id) ? draft.value.color ?? clip?.color : clip?.color);
    function update(ctx = context) {
        if (!ctx || !container) return; context = ctx;
        const parts = pictures(ctx); clip = parts[0]; ids = [...new Set(parts.map(c => c.id))];
        const reason = disabledReason(ctx, {needs: 'video'}) || (locked() ? t('Unlock the track before changing this part.', '先解锁轨道，再改这一段。') : '');
        if (container.disabled !== !!reason) container.disabled = !!reason;
        const color = {...COLOR_DEFAULTS, ...currentColor()};
        for (const [key, control] of Object.entries(sliders)) if (document.activeElement !== control.input || !draft.value) control.value = color[key];
        const own = colorFields(clip?.color); delete own.blur; delete own.sharpen; delete own.lut; delete own.lut_amount;
        const look = Object.entries(COLOR_LOOKS).find(([, fields]) => JSON.stringify(colorFields(fields)) === JSON.stringify(own))?.[0] ?? null;
        looks.value = look;
        reset.hidden = !Object.keys(own).length;
        const total = state.record.tracks[0].clips.filter(c => c.source).length;
        copyAll.hidden = !Object.keys(own).length || total < 2;
        summary.textContent = ids.length > 1 ? t('Changes go to all {count} selected parts.', '修改会用到所选的 {count} 段。', {count: ids.length}) : '';
        summary.hidden = ids.length < 2;
        // Match colour: the other picture parts, the one before this part first.
        const others = partsShown().filter(c => !ids.includes(c.id));
        matchRow.hidden = !others.length || ids.length !== 1;
        const options = others.map(c => [c.id, `${t('Part', '第')} ${partsShown().indexOf(c) + 1}${(c.text || '').trim() ? ' · ' + Array.from(c.text.trim()).slice(0, 18).join('') : ''}`]);
        const keepValue = matchTo.value, signature = JSON.stringify(options);
        if (matchTo.dataset.options !== signature) {
            matchTo.replaceChildren(...options.map(([value, label]) => { const o = document.createElement('option'); o.value = value; o.textContent = label; return o; }));
            matchTo.dataset.options = signature;
        }
        const before = others.filter(c => c.start < (clip?.start ?? 0)).at(-1);
        matchTo.value = options.some(([v]) => v === keepValue) && matchTo.dataset.part === clip?.id ? keepValue : before?.id ?? others[0]?.id ?? '';
        matchTo.dataset.part = clip?.id ?? '';
        scopeSeen = ''; drawScopeNow(); showLuts();
    }
    return {
        render(host, ctx) {
            container = host; context = ctx; host.classList.add('fv-ed-adjust-color');
            summary = document.createElement('p'); summary.className = 'fv-ed-color-summary'; summary.hidden = true;
            const lookNames = {natural: t('Natural', '原色'), bright: t('Bright', '明亮'), punchy: t('Punchy', '鲜明'), soft: t('Soft', '柔和'),
                warm: t('Warm', '暖色'), cool: t('Cool', '冷色'), mono: t('B&W', '黑白'), moody: t('Moody', '暗调')};
            looks = keep(segmented(Object.keys(COLOR_LOOKS).map(value => ({value, label: lookNames[value]})), {value: null,
                onChange: value => save(t('Colour', '调色'), {color: {...COLOR_LOOKS[value], ...kept()}})}));
            looks.classList.add('fv-ed-color-looks');
            looks.querySelectorAll('button').forEach((b, i) => { b.dataset.look = Object.keys(COLOR_LOOKS)[i]; b.title = t('A starting point: it only moves the sliders below', '一个起点：只是把下面的滑块移到位置'); });
            const rows = SLIDERS.map(([key, en, zh, step]) => {
                const [min, max] = COLOR_RANGES[key];
                const control = keep(slider({min, max, step, value: COLOR_DEFAULTS[key], format: value => shown(key, value), label: t(en, zh),
                    onInput: value => { if (!ids.length || container.disabled) return; draft.set({ids, color: {...currentColorOf(), [key]: value}}); },
                    onChange: value => save(t(en, zh), {color: {...colorFields(clip?.color), [key]: value}})}));
                control.input.dataset.colorField = key;
                // A double-click puts one slider back where it started.
                control.input.ondblclick = () => save(t(en, zh), {color: {...colorFields(clip?.color), [key]: COLOR_DEFAULTS[key]}});
                sliders[key] = control; return row(t(en, zh), control);
            });
            const currentColorOf = () => colorFields(clip?.color);
            reset = keep(button(t('Reset colour', '恢复原色'), {onClick: () => save(t('Colour', '调色'), {color: detail()})}));
            copyAll = keep(button(t('Use on every part', '用到所有片段'), {onClick: () =>
                save(t('Colour', '调色'), {color: colorFields(clip?.color)}, state.record.tracks[0].clips.filter(c => c.source).map(c => c.id))}));
            copyAll.title = t('Give every picture part on the timeline this colour', '把这个颜色用到时间线上的每一段画面');
            const heading = text => { const h = document.createElement('h4'); h.className = 'fv-ed-color-heading'; h.textContent = text; return h; };
            scopeMode = keep(segmented([{value: 'off', label: t('Off', '关')}, {value: 'waveform', label: t('Waveform', '波形')},
                {value: 'parade', label: t('Parade', 'RGB')}, {value: 'vector', label: t('Vector', '矢量')}], {value: scope, onChange: value => {
                scope = value; try { localStorage.setItem(SCOPE_KEY, value); } catch {}
                scopeCanvas.hidden = value === 'off'; scopeSeen = ''; drawScopeNow();
            }}));
            scopeMode.classList.add('fv-ed-color-looks', 'fv-ed-scope-modes');
            scopeCanvas = document.createElement('canvas'); scopeCanvas.className = 'fv-ed-scope'; scopeCanvas.width = 256; scopeCanvas.height = 128;
            scopeCanvas.hidden = scope === 'off'; scopeCanvas.setAttribute('role', 'img');
            scopeCanvas.setAttribute('aria-label', t('Scope of the frame under the playhead', '播放头处画面的示波器'));
            scopeTimer = setInterval(drawScopeNow, 150);
            matchTo = document.createElement('select'); matchTo.className = 'fv-ed-color-match'; matchTo.setAttribute('aria-label', t('Part to match', '要匹配的片段'));
            matchButton = keep(button(t('Match', '匹配'), {onClick: () => { match().catch(() => {}); }}));
            matchButton.title = t('Move the sliders so this part looks like the chosen one', '移动滑块，让这一段看起来像所选的那段');
            matchRow = document.createElement('div'); matchRow.className = 'fv-ed-color-match-row';
            const matchHeading = heading(t('Match colour to', '匹配颜色到')); matchRow.append(matchHeading, matchTo, matchButton);
            host.append(heading(t('Scopes', '示波器')), scopeMode, scopeCanvas);
            // LUT: a .cube file imported once, then picked for any part; the sliders work on top of it.
            lutPick = document.createElement('select'); lutPick.className = 'fv-ed-color-match fv-ed-color-lut'; lutPick.setAttribute('aria-label', t('LUT', 'LUT'));
            lutPick.onchange = () => save(t('LUT', 'LUT'), {color: lutPick.value ? {...withoutLut(clip?.color), lut: lutPick.value} : withoutLut(clip?.color)});
            lutFile = document.createElement('input'); lutFile.type = 'file'; lutFile.accept = '.cube'; lutFile.hidden = true;
            const lutImport = keep(button(t('Import', '导入'), {onClick: () => lutFile.click()}));
            lutImport.title = t('Add a .cube LUT file from this computer', '从电脑加入 .cube LUT 文件');
            lutFile.onchange = async () => {
                const file = lutFile.files?.[0]; lutFile.value = ''; if (!file || !luts) return;
                lutImport.disabled = true; lutImport.textContent = t('Adding…', '加入中…');
                try {
                    const added = await luts.add(file.name.replace(/\.cube$/i, ''), await file.text());
                    await loadLuts();
                    if (added?.id && ids.length) save(t('LUT', 'LUT'), {color: {...withoutLut(clip?.color), lut: added.id}});
                } catch { lutNote.hidden = false; lutNote.textContent = t('That file is not a 3D .cube LUT.', '这不是 3D .cube LUT 文件。'); }
                finally { lutImport.disabled = false; lutImport.textContent = t('Import', '导入'); }
            };
            lutStrength = keep(slider({min: 0, max: 1, step: .01, value: 1, label: t('Strength', '强度'), format: value => `${Math.round(value * 100)}%`,
                onInput: value => { if (ids.length && !container.disabled && clip?.color?.lut) draft.set({ids, color: {...colorFields(clip.color), lut_amount: value}}); },
                onChange: value => save(t('LUT', 'LUT'), {color: {...colorFields(clip?.color), lut_amount: value}})}));
            lutRow = document.createElement('div'); lutRow.className = 'fv-ed-color-match-row';
            lutRow.append(heading(t('LUT', 'LUT')), lutPick, lutImport, lutFile);
            lutStrengthRow = row(t('Strength', '强度'), lutStrength);
            lutNote = document.createElement('p'); lutNote.className = 'fv-ed-color-summary';
            lutNote.textContent = t('The preview shows a close match of the LUT; the export uses it exactly.', '预览显示的是接近的效果，导出时会精确使用 LUT。');
            lutRow.hidden = !luts; lutStrengthRow.hidden = lutNote.hidden = true;
            loadLuts();
            host.append(summary, heading(t('Start from', '从这里开始')), looks, matchRow, heading(t('Light', '光线')), ...rows.slice(0, 5),
                heading(t('Colour', '颜色')), ...rows.slice(5), row('', reset, copyAll), lutRow, lutStrengthRow, lutNote);
        },
        update,
        deactivate: () => draft.clear(),
        dispose() { clearInterval(scopeTimer); draft.clear(); for (const w of widgets) { if (w.input) w.input.ondblclick = null; w.dispose?.(); } },
    };
}
