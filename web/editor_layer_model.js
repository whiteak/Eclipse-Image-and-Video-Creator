// The layer track (v2): a picture over the main picture (a logo, a picture in picture or a cutaway), the rules of
// freevideo_engine/editor_layer.py. Kept apart from the media tracks the way text is; its sound is never used.
import * as model from './editor_model.js';
export const LAYER_DEFAULTS = Object.freeze({x: .5, y: .5, size: .35, opacity: 1, fade_in: 0, fade_out: 0, fill: false});
export const LAYER_SIZE = Object.freeze([.05, 1]);
export const LAYER_FADE_MOST = 120;
export const TRACK_ORDER = Object.freeze(['v1', 'a1', 'a2', 'a3', 'a4', 'a5', 'a6', 'v2', 't1', 's1']);
export const isLayer = clip => !!clip && clip.layer !== undefined;
export const isLayerTrack = track => track?.kind === 'layer';
export const hasLayerData = record => Array.isArray(record?.tracks) && record.tracks.some(isLayerTrack);
const check = (ok, code = 'invalid') => { if (!ok) throw new model.EditError(code); };
const object = v => !!v && typeof v === 'object' && !Array.isArray(v);
const whole = (v, low = 0) => Number.isSafeInteger(v) && v >= low && v <= 1e7;
const number = (v, low, high) => typeof v === 'number' && Number.isFinite(v) && v >= low && v <= high;
const freeze = value => { if (value && typeof value === 'object') { Object.values(value).forEach(freeze); Object.freeze(value); } return value; };
const SOURCE_KINDS = ['work', 'generated', 'import'];
// A still picture (a logo) names its kept file in `picture` instead of a source and can be stretched up to four hours.
export const STILL_LENGTH = 24 * 60 * 60 * 4;
export const PICTURE_ID = /^[0-9a-f]{16}$/;
export const isStill = clip => typeof clip?.picture === 'string';
export function cleanLayer(raw = {}) {
    check(object(raw)); const result = {};
    for (const [key, value] of Object.entries(raw)) {
        check(Object.hasOwn(LAYER_DEFAULTS, key));
        if (key === 'fill') check(typeof value === 'boolean');
        else if (key === 'fade_in' || key === 'fade_out') check(Number.isSafeInteger(value) && value >= 0 && value <= LAYER_FADE_MOST);
        else if (key === 'size') check(number(value, ...LAYER_SIZE));
        else check(number(value, 0, 1));
        if (value !== LAYER_DEFAULTS[key]) result[key] = value;
    }
    return result;
}
export const layerFields = clip => ({...LAYER_DEFAULTS, ...clip?.layer});
export function readLayerProject(raw, parseMedia) {
    check(raw.tracks.filter(isLayerTrack).length === 1, 'track');
    const result = structuredClone(parseMedia({...raw, tracks: raw.tracks.filter(t => !isLayerTrack(t))}));
    const ids = new Set(result.tracks.flatMap(t => t.clips.map(c => c.id))), track = raw.tracks.find(isLayerTrack);
    check(track.id === 'v2' && Array.isArray(track.clips) && track.clips.length <= 500, 'track');
    check(Object.keys(track).every(k => ['id', 'kind', 'clips', 'hidden'].includes(k)) && [undefined, true, false].includes(track.hidden), 'track');
    const row = {id: 'v2', kind: 'layer', clips: []}; if (track.hidden) row.hidden = true;
    let end = 0;
    for (const c of track.clips) {
        check(object(c) && typeof c.id === 'string' && /^c[1-9]\d{0,8}$/.test(c.id) && !ids.has(c.id) && Number(c.id.slice(1)) <= raw.serial, 'id'); ids.add(c.id);
        check(whole(c.start) && whole(c.frames, 1) && whole(c.in) && whole(c.length, 1) && c.in + c.frames <= c.length, 'range');
        check(c.start >= end, 'overlap'); end = c.start + c.frames;
        check(Object.keys(c).every(k => ['id', 'start', 'frames', 'in', 'length', 'source', 'picture', 'layer', 'text', 'link', 'part', 'pending', 'reason', 'job', 'extend', 'versions'].includes(k)));
        check(['link', 'part', 'pending', 'reason', 'job'].every(k => c[k] == null) && (c.extend ?? false) === false
            && (c.versions === undefined || (Array.isArray(c.versions) && !c.versions.length)) && (c.text ?? '') === '');
        const still = c.picture != null;
        if (still) check(typeof c.picture === 'string' && PICTURE_ID.test(c.picture) && c.source == null && c.in === 0 && c.length === STILL_LENGTH, 'invalid');
        else check(object(c.source) && SOURCE_KINDS.includes(c.source.kind) && typeof c.source.id === 'string' && c.source.id.length > 0, 'invalid');
        row.clips.push({id: c.id, start: c.start, frames: c.frames, in: c.in, length: c.length, source: still ? null : {kind: c.source.kind, id: c.source.id},
            link: null, text: '', part: null, pending: null, reason: null, job: null, extend: false, versions: [], layer: cleanLayer(c.layer),
            ...(still ? {picture: c.picture} : {})});
    }
    if (row.clips.length) result.tracks.push(row);
    result.tracks.sort((a, b) => TRACK_ORDER.indexOf(a.id) - TRACK_ORDER.indexOf(b.id));
    return freeze(result);
}
// Where a new layer sits: a picture in picture in the bottom right corner, a third of the frame's width.
export function cornerPlace(corner, size, sourceWidth, sourceHeight, width, height, margin = .04) {
    const h = size * width * sourceHeight / Math.max(1, sourceWidth) / height, w = size;
    const mx = margin, my = margin * width / height;
    const x = corner.includes('left') ? mx + w / 2 : corner.includes('right') ? 1 - mx - w / 2 : .5;
    const y = corner.includes('top') ? my + h / 2 : corner.includes('bottom') ? 1 - my - h / 2 : .5;
    const round = v => Math.round(Math.min(1, Math.max(0, v)) * 10000) / 10000;
    return {x: round(x), y: round(y)};
}
export function addLayer(record, {source, picture, at = 0, frames, length = frames, width, height}) {
    if (picture) { check(PICTURE_ID.test(picture), 'invalid'); length = STILL_LENGTH; }
    check((picture || object(source)) && whole(at) && whole(frames, 1) && whole(length, 1), 'range');
    const next = model.serialize(record); let row = next.tracks.find(isLayerTrack);
    if (!row) { row = {id: 'v2', kind: 'layer', clips: []}; next.tracks.push(row); }
    // Starts at `at` and runs to the next layer part, at most the whole source.
    const after = row.clips.filter(c => c.start + c.frames > at).sort((a, b) => a.start - b.start)[0];
    check(!after || after.start > at, 'overlap');
    const shown = Math.min(frames, length, after ? after.start - at : Infinity);
    // A logo starts smaller, in the top right corner.
    const size = picture ? .2 : LAYER_DEFAULTS.size, corner = picture ? 'top right' : 'bottom right';
    const place = width && height ? {...cornerPlace(corner, size, width, height, record.width, record.height), ...(picture ? {size} : {})} : {};
    const id = `c${++next.serial}`;
    row.clips.push({id, start: at, frames: shown, in: 0, length, ...(picture ? {source: null, picture} : {source: {kind: source.kind, id: source.id}}), layer: cleanLayer(place)});
    row.clips.sort((a, b) => a.start - b.start);
    return {record: model.parse(next), id};
}
export function changeLayer(record, id, changes) {
    const next = model.serialize(record), c = model.find(next, id); check(isLayer(c), 'missing');
    check(Object.keys(changes).every(k => ['start', 'frames', 'in', 'layer'].includes(k)), 'invalid');
    Object.assign(c, changes);
    next.tracks.forEach(t => t.clips.sort((a, b) => a.start - b.start)); return model.parse(next);
}
export const setLayer = (record, ids, values) => ids.reduce((r, id) => changeLayer(r, id, {layer: cleanLayer({...model.find(r, id).layer, ...values})}), record);
export function trimLayer(record, id, edge, frame) {
    const clip = model.find(record, id), end = clip.start + clip.frames, minimum = Math.min(12, clip.frames);
    if (edge === 'start' && isStill(clip)) {
        const start = Math.max(0, Math.min(end - minimum, frame));
        return changeLayer(record, id, {start, frames: end - start});
    }
    if (edge === 'start') {
        const start = Math.max(clip.start - clip.in, 0, Math.min(end - minimum, frame));
        return changeLayer(record, id, {start, in: clip.in + start - clip.start, frames: end - start});
    }
    const stop = Math.max(clip.start + minimum, Math.min(clip.start + clip.length - clip.in, frame));
    return changeLayer(record, id, {frames: stop - clip.start});
}
export function layerBox(layer, sourceWidth, sourceHeight, width, height) {
    if (layer.fill) return [0, 0, width, height];
    const w = layer.size * width, h = w * sourceHeight / Math.max(1, sourceWidth);
    return [layer.x * width - w / 2, layer.y * height - h / 2, w, h];
}
export function layerStrength(layer, clip, frame) {
    const local = frame - clip.start; let amount = layer.opacity;
    if (layer.fade_in) amount *= Math.min(1, (local + .5) / layer.fade_in);
    if (layer.fade_out) amount *= Math.min(1, (clip.frames - local - .5) / layer.fade_out);
    return Math.max(0, Math.min(1, amount));
}
export function activeLayer(record, frame) {
    const track = record.tracks.find(isLayerTrack);
    if (!track || track.hidden) return null;
    return track.clips.find(c => c.start <= frame && c.start + c.frames > frame) ?? null;
}
