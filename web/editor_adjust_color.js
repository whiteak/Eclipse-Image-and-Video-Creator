// The Colour tab: brightness, colour, one-tap starting points and fades of the selected picture parts.
// Nothing is coloured until a person moves a control here; the starting points only move the sliders.
import {row, slider, number, button, segmented, disabledReason} from './editor_adjust.js';
import {COLOR_DEFAULTS, COLOR_RANGES, FADE_FRAMES, colorFields, fadeFields} from './editor_color_fields.js';
import {colorDraft} from './editor_preview_color.js';
import {setColor} from './editor_model.js';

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

export function createAdjustColor({state, t}) {
    const draft = colorDraft(state), widgets = [], sliders = {};
    let context, container, clip, ids = [], looks, fadeIn, fadeOut, fadeTo, reset, copyAll, summary;
    const keep = node => { widgets.push(node); return node; };
    const pictures = ctx => ctx.clips.filter(c => c.track.kind === 'video' && c.source);
    const locked = () => state.record.tracks[0].locked;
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
        const own = colorFields(clip?.color);
        const look = Object.entries(COLOR_LOOKS).find(([, fields]) => JSON.stringify(colorFields(fields)) === JSON.stringify(own))?.[0] ?? null;
        looks.value = look;
        const fade = fadeFields(clip?.picture_fade);
        if (document.activeElement !== fadeIn.input) fadeIn.value = Number(((fade.in || 0) / 24).toFixed(2));
        if (document.activeElement !== fadeOut.input) fadeOut.value = Number(((fade.out || 0) / 24).toFixed(2));
        fadeTo.value = fade.to || 'black';
        reset.hidden = !Object.keys(own).length;
        const total = state.record.tracks[0].clips.filter(c => c.source).length;
        copyAll.hidden = !Object.keys(own).length || total < 2;
        summary.textContent = ids.length > 1 ? t('Changes go to all {count} selected parts.', '修改会用到所选的 {count} 段。', {count: ids.length}) : '';
        summary.hidden = ids.length < 2;
    }
    const seconds = (key, label) => {
        const control = keep(number({min: 0, max: FADE_FRAMES / 24, step: .1, label,
            onChange: value => {
                const frames = Math.max(0, Math.min(FADE_FRAMES, Math.round(value * 24)));
                save(t('Fade', '淡入淡出'), {picture_fade: {...fadeFields(clip?.picture_fade), [key]: frames, to: fadeTo.value}});
            }}));
        control.dataset.unit = 's'; control.input.dataset.colorField = `fade_${key}`; return control;
    };
    return {
        render(host, ctx) {
            container = host; context = ctx; host.classList.add('fv-ed-adjust-color');
            summary = document.createElement('p'); summary.className = 'fv-ed-color-summary'; summary.hidden = true;
            const lookNames = {natural: t('Natural', '原色'), bright: t('Bright', '明亮'), punchy: t('Punchy', '鲜明'), soft: t('Soft', '柔和'),
                warm: t('Warm', '暖色'), cool: t('Cool', '冷色'), mono: t('B&W', '黑白'), moody: t('Moody', '暗调')};
            looks = keep(segmented(Object.keys(COLOR_LOOKS).map(value => ({value, label: lookNames[value]})), {value: null,
                onChange: value => save(t('Colour', '调色'), {color: COLOR_LOOKS[value]})}));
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
            fadeIn = seconds('in', t('Fade in', '淡入')); fadeOut = seconds('out', t('Fade out', '淡出'));
            fadeTo = keep(segmented([{value: 'black', label: t('Black', '黑色')}, {value: 'white', label: t('White', '白色')}], {value: 'black',
                onChange: value => save(t('Fade', '淡入淡出'), {picture_fade: {...fadeFields(clip?.picture_fade), to: value}})}));
            reset = keep(button(t('Reset colour', '恢复原色'), {onClick: () => save(t('Colour', '调色'), {color: {}})}));
            copyAll = keep(button(t('Use on every part', '用到所有片段'), {onClick: () =>
                save(t('Colour', '调色'), {color: colorFields(clip?.color)}, state.record.tracks[0].clips.filter(c => c.source).map(c => c.id))}));
            copyAll.title = t('Give every picture part on the timeline this colour', '把这个颜色用到时间线上的每一段画面');
            const heading = text => { const h = document.createElement('h4'); h.className = 'fv-ed-color-heading'; h.textContent = text; return h; };
            host.append(summary, heading(t('Start from', '从这里开始')), looks, heading(t('Light', '光线')), ...rows.slice(0, 5),
                heading(t('Colour', '颜色')), ...rows.slice(5), row('', reset, copyAll),
                heading(t('Fades', '淡入淡出')), row(t('Fade in', '淡入'), fadeIn), row(t('Fade out', '淡出'), fadeOut), row(t('Fade to', '淡到'), fadeTo));
        },
        update,
        deactivate: () => draft.clear(),
        dispose() { draft.clear(); for (const w of widgets) { if (w.input) w.input.ondblclick = null; w.dispose?.(); } },
    };
}
