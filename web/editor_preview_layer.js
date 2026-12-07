// The preview of the layer track: the layer part playing over the picture (and under the text), placed, sized and
// faded by the rules the export uses (editor_layer_model.js, freevideo_engine/editor_layer.py). Its sound stays off.
import {activeLayer, layerFields, layerBox, layerStrength} from './editor_layer_model.js';
import {layerKey, mediaURL} from './editor_store.js';

const drafts = new WeakMap();
// What a dragged Layer control would make of the selected layer parts, shown before it is let go (editor_adjust_layer.js).
export function layerDraft(state) {
    if (drafts.has(state)) return drafts.get(state);
    let value = null; const listeners = new Set(), emit = () => { for (const listener of listeners) listener(); };
    const draft = {
        get value() { return value; },
        set(next) { value = next; emit(); },
        clear() { if (value) { value = null; emit(); } },
        of: clip => value?.ids.includes(clip.id) ? {...layerFields(clip), ...value.layer} : layerFields(clip),
        subscribe(listener) { listeners.add(listener); return () => listeners.delete(listener); },
    };
    drafts.set(state, draft); return draft;
}

export function createPreviewLayer(frame, {sources, api, state}) {
    const box = document.createElement('div'), video = document.createElement('video');
    box.className = 'fv-ed-layer-preview'; box.hidden = true; box.setAttribute('aria-hidden', 'true');
    box.style.cssText = 'position:absolute;pointer-events:none;overflow:hidden';
    video.muted = true; video.playsInline = true; video.preload = 'auto'; video.setAttribute('aria-hidden', 'true');
    video.style.cssText = 'position:absolute;inset:0;width:100%;height:100%;object-fit:cover';
    // A still picture (a logo) shows in an <img>, its see-through parts kept.
    const still = document.createElement('img'); still.alt = ''; still.decoding = 'async'; still.hidden = true;
    still.style.cssText = 'position:absolute;inset:0;width:100%;height:100%;object-fit:fill';
    box.append(video, still); frame.append(box);
    let url = '', pending = null, last = null;
    const draft = state ? layerDraft(state) : null, unsubscribe = draft?.subscribe(() => { if (last) update(last); });
    video.addEventListener('loadedmetadata', () => { if (pending !== null) video.currentTime = pending; });
    const hide = () => { if (!box.hidden) { box.hidden = true; video.pause(); } };
    function update(args) {
        last = args; const {record, position, playing, rate = 1, preview = false} = args;
        const clip = preview ? null : activeLayer(record, position);
        const metadata = clip && sources.get(layerKey(clip));
        if (!clip || !(metadata?.video || metadata?.picture) || metadata.missing) { hide(); return; }
        const picture = !!metadata.picture;
        video.hidden = picture; still.hidden = !picture;
        if (picture) {
            if (!video.paused) video.pause();
            if (still.getAttribute('src') !== metadata.picture) still.src = metadata.picture;
            place(clip, metadata, record, position); return;
        }
        const next = mediaURL(api, metadata.video);
        if (next !== url) { url = next; video.src = next; }
        const wanted = clip.in + position - clip.start, target = (wanted + .5) / 24; pending = target;
        if (playing && rate === 1) {
            if (video.paused) { video.currentTime = target; video.play().catch(() => {}); }
            else if (Math.abs(video.currentTime - target) > 3 / 24) video.currentTime = target;
        } else {
            if (!video.paused) video.pause();
            if (Math.abs(video.currentTime - target) > 1 / 48) video.currentTime = target;
        }
        place(clip, metadata, record, position);
    }
    function place(clip, metadata, record, position) {
        const layer = draft ? draft.of(clip) : layerFields(clip), [left, top, w, h] = layerBox(layer, metadata.width || 16, metadata.height || 9, record.width, record.height);
        Object.assign(box.style, {left: `${left / record.width * 100}%`, top: `${top / record.height * 100}%`,
            width: `${w / record.width * 100}%`, height: `${h / record.height * 100}%`, opacity: String(layerStrength(layer, clip, position))});
        box.hidden = false;
    }
    return {update, element: box, dispose() { unsubscribe?.(); video.pause(); video.removeAttribute('src'); video.load(); box.remove(); }};
}
