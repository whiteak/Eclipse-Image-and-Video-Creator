// The Effects tab: the transition into the selected part, a slow zoom or pan, blur and sharpen, and fades.
import {row, slider, number, button, segmented, disabledReason} from './editor_adjust.js';
import {FADE_FRAMES, colorFields, fadeFields} from './editor_color_fields.js';
import {TRANSITION_MOST, transitionFields} from './editor_transition_fields.js';
import {colorDraft} from './editor_preview_color.js';
import {setColor, setTransition, setMotion} from './editor_model.js';
import {DEFAULT_MOTION_AMOUNT, MOTION_AMOUNT, motionFields} from './editor_motion_fields.js';

const DEFAULT_SECONDS = 1;
export function createAdjustEffects({state, t}) {
    const draft = colorDraft(state), widgets = [];
    let context, container, clip, ids = [], kind, length, hint, blur, sharpen, fadeIn, fadeOut, fadeTo, all, allRow, move, amount;
    const keep = node => { widgets.push(node); return node; };
    const pictures = ctx => ctx.clips.filter(c => c.track.kind === 'video' && c.source);
    const before = part => state.record.tracks[0].clips.find(c => c.source && c.start + c.frames === part?.start);
    const apply = (label, edit, targets = ids) => {
        draft.clear();
        if (!targets.length || container?.disabled) return;
        state.apply(label, record => edit(record, targets));
    };
    const seconds = (key, label) => {
        const control = keep(number({min: 0, max: FADE_FRAMES / 24, step: .1, label, onChange: value => {
            const frames = Math.max(0, Math.min(FADE_FRAMES, Math.round(value * 24)));
            apply(t('Fade', '淡入淡出'), (r, targets) => setColor(r, targets, {picture_fade: {...fadeFields(clip?.picture_fade), [key]: frames, to: fadeTo.value}}));
        }}));
        control.dataset.unit = 's'; control.input.dataset.effectField = `fade_${key}`; return control;
    };
    const detailSlider = (key, label) => {
        const control = keep(slider({min: 0, max: 1, step: .01, value: 0, label, format: value => String(Math.round(value * 100)),
            onInput: value => { if (ids.length && !container.disabled) draft.set({ids, color: {...colorFields(clip?.color), [key]: value}}); },
            onChange: value => apply(label, (r, targets) => setColor(r, targets, {color: {...colorFields(clip?.color), [key]: value}}))}));
        control.input.dataset.effectField = key; return control;
    };
    function update(ctx = context) {
        if (!ctx || !container) return; context = ctx;
        const parts = pictures(ctx); clip = parts[0]; ids = [...new Set(parts.map(c => c.id))];
        const reason = disabledReason(ctx, {needs: 'video'}) || (state.record.tracks[0].locked ? t('Unlock the track before changing this part.', '先解锁轨道，再改这一段。') : '');
        if (container.disabled !== !!reason) container.disabled = !!reason;
        const transition = transitionFields(clip?.transition);
        kind.value = transition.kind || 'none';
        if (document.activeElement !== length.input) length.value = Number(((transition.frames || DEFAULT_SECONDS * 24) / 24).toFixed(2));
        length.disabled = !transition.kind || !!reason;
        const joined = parts.every(part => before(part));
        hint.textContent = joined ? '' : t('A transition needs a part ending right where this one starts.', '转场需要前面紧挨着的一段。');
        hint.hidden = joined || !transition.kind && ids.length > 1;
        const motion = motionFields(clip?.motion);
        move.value = motion.kind || 'none';
        if (document.activeElement !== amount.input) amount.value = motion.amount ?? DEFAULT_MOTION_AMOUNT;
        amount.disabled = !motion.kind || !!reason;
        const color = colorFields(draft.value?.ids.includes(clip?.id) ? draft.value.color : clip?.color);
        for (const [key, control] of [['blur', blur], ['sharpen', sharpen]]) if (document.activeElement !== control.input || !draft.value) control.value = color[key] || 0;
        const fade = fadeFields(clip?.picture_fade);
        if (document.activeElement !== fadeIn.input) fadeIn.value = Number(((fade.in || 0) / 24).toFixed(2));
        if (document.activeElement !== fadeOut.input) fadeOut.value = Number(((fade.out || 0) / 24).toFixed(2));
        fadeTo.value = fade.to || 'black';
        all.hidden = allRow.hidden = !transition.kind || state.record.tracks[0].clips.filter(c => c.source).length < 3;
    }
    return {
        render(host, ctx) {
            container = host; context = ctx; host.classList.add('fv-ed-adjust-color', 'fv-ed-adjust-effects');
            const heading = text => { const h = document.createElement('h4'); h.className = 'fv-ed-color-heading'; h.textContent = text; return h; };
            const names = {none: t('Cut', '直切'), dissolve: t('Dissolve', '叠化'), wipe: t('Wipe', '划像'), dip_black: t('Dip black', '黑场'), dip_white: t('Dip white', '白场')};
            kind = keep(segmented(Object.entries(names).map(([value, label]) => ({value, label})), {value: 'none', onChange: value => {
                const frames = Math.round((length.value || DEFAULT_SECONDS) * 24);
                apply(t('Transition', '转场'), (r, targets) => setTransition(r, targets, value === 'none' ? {} : {kind: value, frames: Math.max(2, Math.min(TRANSITION_MOST, frames))}));
            }}));
            kind.classList.add('fv-ed-color-looks', 'fv-ed-effects-kinds');
            kind.querySelectorAll('button').forEach((b, i) => { b.dataset.transition = Object.keys(names)[i]; });
            length = keep(number({min: .1, max: TRANSITION_MOST / 24, step: .1, label: t('Length', '时长'), onChange: value => {
                const current = transitionFields(clip?.transition); if (!current.kind) return;
                apply(t('Transition', '转场'), (r, targets) => setTransition(r, targets, {...current, frames: Math.max(2, Math.min(TRANSITION_MOST, Math.round(value * 24)))}));
            }}));
            length.dataset.unit = 's'; length.input.dataset.effectField = 'transition_length';
            all = keep(button(t('Use between every part', '用到每两段之间'), {onClick: () => {
                const current = transitionFields(clip?.transition); if (!current.kind) return;
                const every = state.record.tracks[0].clips.filter(c => c.source && before(c)).map(c => c.id);
                apply(t('Transition', '转场'), (r, targets) => setTransition(r, targets, current), every);
            }}));
            hint = document.createElement('p'); hint.className = 'fv-ed-color-summary'; hint.hidden = true;
            const moves = {none: t('Still', '静止'), zoom_in: t('Zoom in', '推近'), zoom_out: t('Zoom out', '拉远'), pan_left: t('Pan ←', '左移'),
                pan_right: t('Pan →', '右移'), pan_up: t('Pan ↑', '上移'), pan_down: t('Pan ↓', '下移')};
            move = keep(segmented(Object.entries(moves).map(([value, label]) => ({value, label})), {value: 'none', onChange: value =>
                apply(t('Slow move', '缓慢移动'), (r, targets) => setMotion(r, targets, value === 'none' ? {} : {kind: value, amount: amount.value || DEFAULT_MOTION_AMOUNT}))}));
            move.classList.add('fv-ed-color-looks'); move.querySelectorAll('button').forEach((b, i) => { b.dataset.motion = Object.keys(moves)[i]; });
            amount = keep(slider({min: MOTION_AMOUNT[0], max: MOTION_AMOUNT[1], step: .01, value: DEFAULT_MOTION_AMOUNT, label: t('How far', '幅度'),
                format: value => `${Math.round(value * 100)}%`, onChange: value => {
                    const current = motionFields(clip?.motion); if (!current.kind) return;
                    apply(t('Slow move', '缓慢移动'), (r, targets) => setMotion(r, targets, {...current, amount: value}));
                }}));
            amount.input.dataset.effectField = 'motion_amount';
            blur = detailSlider('blur', t('Blur', '模糊')); sharpen = detailSlider('sharpen', t('Sharpen', '锐化'));
            fadeIn = seconds('in', t('Fade in', '淡入')); fadeOut = seconds('out', t('Fade out', '淡出'));
            fadeTo = keep(segmented([{value: 'black', label: t('Black', '黑色')}, {value: 'white', label: t('White', '白色')}], {value: 'black',
                onChange: value => apply(t('Fade', '淡入淡出'), (r, targets) => setColor(r, targets, {picture_fade: {...fadeFields(clip?.picture_fade), to: value}}))}));
            host.append(heading(t('Into this part', '进入这一段')), kind, row(t('Length', '时长'), length), hint, allRow = row('', all),
                heading(t('Slow move', '缓慢移动')), move, row(t('How far', '幅度'), amount),
                heading(t('Picture', '画面')), row(t('Blur', '模糊'), blur), row(t('Sharpen', '锐化'), sharpen),
                heading(t('Fades', '淡入淡出')), row(t('Fade in', '淡入'), fadeIn), row(t('Fade out', '淡出'), fadeOut), row(t('Fade to', '淡到'), fadeTo));
        },
        update,
        deactivate: () => draft.clear(),
        dispose() { draft.clear(); for (const w of widgets) w.dispose?.(); },
    };
}
