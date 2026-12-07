// The preview's drawing of a part's colour and fade: an SVG filter on the visible picture (and its blurred fill),
// a vignette overlay, then a fade overlay, all under the text. A slider being dragged shows through a draft that is
// never saved; letting go saves it as one edit.
import {createColorFilter, colorFields, fadeFields, fadeAmount, vignetteGradient} from './editor_color_fields.js';
import {showMotion} from './editor_motion_fields.js';

const drafts = new WeakMap();
export function colorDraft(state) {
    if (drafts.has(state)) return drafts.get(state);
    let value = null; const listeners = new Set();
    const emit = () => { for (const listener of listeners) listener(); };
    const draft = {
        get value() { return value; },
        // {ids, color?, picture_fade?}: what the dragged control would make of these parts.
        set(next) { value = next; emit(); },
        clear() { if (value) { value = null; emit(); } },
        of(clip) {
            if (!clip) return {color: {}, fade: {}};
            const own = value && value.ids.includes(clip.id) ? value : null;
            return {color: colorFields(own?.color ?? clip.color), fade: fadeFields(own?.picture_fade ?? clip.picture_fade)};
        },
        subscribe(listener) { listeners.add(listener); return () => listeners.delete(listener); },
    };
    drafts.set(state, draft); return draft;
}

export function createPreviewColor(frame, {state}) {
    const filter = createColorFilter(frame), draft = colorDraft(state);
    const vignette = document.createElement('div'), fade = document.createElement('div');
    for (const [node, name] of [[vignette, 'vignette'], [fade, 'fade']]) {
        node.className = `fv-ed-color-${name}`; node.setAttribute('aria-hidden', 'true'); node.hidden = true;
        node.style.cssText = 'position:absolute;inset:0;pointer-events:none';
    }
    // Right after the pictures, so the text (drawn later, above) is never coloured or faded, as in the export.
    const pictures = frame.querySelectorAll(':scope > video');
    (pictures[pictures.length - 1] || frame.firstChild)?.after?.(vignette, fade) ?? frame.append(vignette, fade);
    let last = null, vignetteKey = null;
    function update(view = last) {
        last = view;
        const clip = view?.clip && !view.preview ? view.clip : null;
        // The slow zoom or pan of the part on its picture (a still part, or none, takes it off).
        if (view?.video) showMotion(view.video, clip?.motion, clip?.frames || 1, (view.position ?? clip?.start ?? 0) - (clip?.start ?? 0));
        const {color, fade: fading} = draft.of(clip);
        const coloured = Object.keys(color).length > 0;
        if (coloured) filter.set(color, frame.clientWidth);
        const value = coloured ? filter.url : 'none';
        if (frame.style.getPropertyValue('--fv-ed-color-filter') !== value) frame.style.setProperty('--fv-ed-color-filter', value);
        const strength = clip ? color.vignette || 0 : 0;
        if (strength !== vignetteKey) { vignetteKey = strength; vignette.style.background = strength ? vignetteGradient(strength) : ''; }
        vignette.hidden = !strength;
        const amount = clip && (fading.in || fading.out) ? fadeAmount(fading, clip.frames, Math.max(0, Math.min(clip.frames - 1, (view.position ?? clip.start) - clip.start))) : 0;
        fade.hidden = !amount;
        if (amount) { fade.style.background = fading.to === 'white' ? '#fff' : '#000'; fade.style.opacity = String(amount); }
    }
    const unsubscribe = draft.subscribe(() => update());
    return {update, dispose() { unsubscribe(); filter.dispose(); vignette.remove(); fade.remove(); frame.style.removeProperty('--fv-ed-color-filter'); }};
}
