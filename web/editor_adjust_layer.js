// The Layer tab: where the picture on the layer track sits (a corner, the middle or the whole frame), its size,
// how solid it is and its fades. Its own sound is never used.
import {row, slider, number, segmented} from './editor_adjust.js';
import {LAYER_FADE_MOST, LAYER_SIZE, cornerPlace, isLayer, layerFields, setLayer} from './editor_layer_model.js';
import {layerDraft} from './editor_preview_layer.js';
import {sourceKey} from './editor_store.js';

const CORNERS = ['top left', 'top right', 'middle', 'bottom left', 'bottom right'];
export function createAdjustLayer({state, sources, t}) {
    const draft = layerDraft(state), widgets = [];
    let container, clip, ids = [], place, size, across, down, opacity, fadeIn, fadeOut;
    const keep = node => { widgets.push(node); return node; };
    const dims = c => { const m = c && sources.get(sourceKey(c.source)); return [m?.width || 16, m?.height || 9]; };
    const apply = (label, values) => {
        draft.clear();
        if (!ids.length || container?.disabled) return;
        state.apply(label, record => setLayer(record, ids, values));
    };
    // A corner keeps the layer's size; its place is worked out from the picture's own shape.
    const cornerOf = (corner, layer) => cornerPlace(corner, layer.size, ...dims(clip), state.record.width, state.record.height);
    const shownPlace = layer => {
        if (layer.fill) return 'fill';
        return CORNERS.find(corner => { const p = cornerOf(corner, layer); return Math.abs(p.x - layer.x) < .002 && Math.abs(p.y - layer.y) < .002; }) || 'free';
    };
    // A layer sitting in a corner stays in that corner while its size changes.
    const sized = (key, value) => {
        const layer = layerFields(clip), corner = key === 'size' ? shownPlace(layer) : 'free';
        return CORNERS.includes(corner) ? {size: value, ...cornerOf(corner, {...layer, size: value})} : {[key]: value};
    };
    const live = (key, scale = 1) => value => { if (ids.length && !container.disabled) draft.set({ids, layer: sized(key, value / scale)}); };
    function update(ctx) {
        if (!ctx || !container) return;
        const parts = ctx.clips.filter(isLayer); clip = parts[0]; ids = [...new Set(parts.map(c => c.id))];
        const layer = layerFields(clip);
        place.value = shownPlace(layer);
        for (const [control, value] of [[size, layer.size * 100], [across, layer.x * 100], [down, layer.y * 100], [opacity, layer.opacity * 100]])
            if (document.activeElement !== control.input) control.value = Math.round(value);
        for (const control of [size, across, down]) control.disabled = layer.fill;
        if (document.activeElement !== fadeIn.input) fadeIn.value = Number((layer.fade_in / 24).toFixed(2));
        if (document.activeElement !== fadeOut.input) fadeOut.value = Number((layer.fade_out / 24).toFixed(2));
    }
    return {
        render(host, ctx) {
            container = host; host.classList.add('fv-ed-adjust-color', 'fv-ed-adjust-layer');
            const heading = text => { const h = document.createElement('h4'); h.className = 'fv-ed-color-heading'; h.textContent = text; return h; };
            const names = {'top left': t('Top left', '左上'), 'top right': t('Top right', '右上'), middle: t('Middle', '中间'),
                'bottom left': t('Bottom left', '左下'), 'bottom right': t('Bottom right', '右下'), fill: t('Fill frame', '铺满')};
            place = keep(segmented(Object.entries(names).map(([value, label]) => ({value, label})), {value: 'free', onChange: value => {
                const layer = layerFields(clip);
                apply(t('Place', '位置'), value === 'fill' ? {fill: true} : {fill: false, ...cornerOf(value, layer)});
            }}));
            place.classList.add('fv-ed-color-looks', 'fv-ed-effects-kinds');
            place.querySelectorAll('button').forEach((b, i) => { b.dataset.place = Object.keys(names)[i]; });
            const percent = (key, label, low, high) => {
                const control = keep(slider({min: low, max: high, step: 1, value: 0, label, format: value => `${Math.round(value)}%`,
                    onInput: live(key, 100), onChange: value => apply(label, sized(key, value / 100))}));
                control.input.dataset.layerField = key; return control;
            };
            size = percent('size', t('Size', '大小'), LAYER_SIZE[0] * 100, LAYER_SIZE[1] * 100);
            across = percent('x', t('Across', '左右'), 0, 100); down = percent('y', t('Up and down', '上下'), 0, 100);
            opacity = percent('opacity', t('Solid', '不透明度'), 0, 100);
            const seconds = (key, label) => {
                const control = keep(number({min: 0, max: LAYER_FADE_MOST / 24, step: .1, label, onChange: value =>
                    apply(label, {[key]: Math.max(0, Math.min(LAYER_FADE_MOST, Math.round(value * 24)))})}));
                control.dataset.unit = 's'; control.input.dataset.layerField = key; return control;
            };
            fadeIn = seconds('fade_in', t('Fade in', '淡入')); fadeOut = seconds('fade_out', t('Fade out', '淡出'));
            const note = document.createElement('p'); note.className = 'fv-ed-color-summary';
            note.textContent = t('It plays over the picture without its own sound. Drag its ends on the timeline to change how long it shows.', '它叠在画面上播放，不带自己的声音。在时间线上拖动两端可改变显示多久。');
            host.append(heading(t('Place', '位置')), place, row(t('Size', '大小'), size), row(t('Across', '左右'), across), row(t('Up and down', '上下'), down),
                heading(t('Look', '外观')), row(t('Solid', '不透明度'), opacity), row(t('Fade in', '淡入'), fadeIn), row(t('Fade out', '淡出'), fadeOut), note);
            update(ctx);
        },
        update,
        deactivate: () => draft.clear(),
        dispose() { draft.clear(); for (const w of widgets) w.dispose?.(); },
    };
}
