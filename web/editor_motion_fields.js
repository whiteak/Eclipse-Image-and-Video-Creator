// A slow zoom or pan over one picture part, the rules of freevideo_engine/editor_motion.py: a scale about the frame's
// middle and a shift (fractions of the frame), linear over the part, drawn with CSS scale and translate.
export const MOTION_KINDS = Object.freeze(['zoom_in', 'zoom_out', 'pan_left', 'pan_right', 'pan_up', 'pan_down']);
export const MOTION_AMOUNT = Object.freeze([.05, .5]);
export const DEFAULT_MOTION_AMOUNT = .15;
export function motionFields(value) {
    if (!value || typeof value !== 'object' || !MOTION_KINDS.includes(value.kind)) return {};
    let amount = value.amount ?? DEFAULT_MOTION_AMOUNT;
    if (typeof amount !== 'number' || !Number.isFinite(amount)) amount = DEFAULT_MOTION_AMOUNT;
    return {kind: value.kind, amount: Math.round(Math.min(MOTION_AMOUNT[1], Math.max(MOTION_AMOUNT[0], amount)) * 10000) / 10000};
}
export function motionClipFields(item, kind, check) {
    if (item.motion === undefined) return {};
    check(kind === 'video' && item.motion && typeof item.motion === 'object' && !Array.isArray(item.motion), 'invalid');
    const value = motionFields(item.motion);
    return value.kind ? {motion: value} : {};
}
export function motionAt(motion, frames, local) {
    const t = Math.min(1, Math.max(0, (local + .5) / Math.max(1, frames))), a = motion.amount, kind = motion.kind;
    if (kind === 'zoom_in') return [1 + a * t, 0, 0];
    if (kind === 'zoom_out') return [1 + a * (1 - t), 0, 0];
    const s = 1 + a, m = (s - 1) / 2, travel = -m + 2 * m * t;
    return {pan_left: [s, travel, 0], pan_right: [s, -travel, 0], pan_up: [s, 0, travel], pan_down: [s, 0, -travel]}[kind];
}
// Puts the move on a picture element that fills the frame (or takes it off): CSS scale and translate, which add to
// the element's own transform (its crop, size and place) without touching it.
export function showMotion(element, motion, frames, local) {
    const fields = motionFields(motion);
    if (!fields.kind) { if (element.style.scale) { element.style.scale = ''; element.style.translate = ''; } return; }
    const [s, dx, dy] = motionAt(fields, frames, local);
    element.style.scale = String(s);
    element.style.translate = `${(dx * 100).toFixed(4)}% ${(dy * 100).toFixed(4)}%`;
}
export function motionEditor({copy, trackBy, check, finish}) {
    return function (record, ids, value) {
        const next = copy(record), clips = trackBy(next, 'v1').clips, fields = motionFields(value);
        for (const id of [ids].flat()) {
            const clip = clips.find(c => c.id === id);
            check(clip && clip.source, 'missing');
            if (fields.kind) clip.motion = {...fields}; else delete clip.motion;
        }
        return finish(next);
    };
}
