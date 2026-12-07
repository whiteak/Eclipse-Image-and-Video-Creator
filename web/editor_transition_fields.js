// Transitions into a picture part from the part that ends where it starts; the rules of
// freevideo_engine/editor_transition.py, so the preview shows what is exported.
export const TRANSITION_KINDS = Object.freeze(['dissolve', 'dip_black', 'dip_white', 'wipe']);
export const TRANSITION_MOST = 96;
export const WIPE_SOFT = .08;

export function transitionFields(value) {
    if (!value || typeof value !== 'object' || !TRANSITION_KINDS.includes(value.kind)) return {};
    if (!Number.isInteger(value.frames) || value.frames < 2 || value.frames > TRANSITION_MOST) return {};
    return {kind: value.kind, frames: value.frames};
}
export function transitionClipFields(item, kind, check) {
    if (item.transition === undefined) return {};
    check(kind === 'video' && item.transition && typeof item.transition === 'object' && !Array.isArray(item.transition), 'invalid');
    const value = transitionFields(item.transition);
    return Object.keys(value).length ? {transition: value} : {};
}
const speedChanged = clip => (clip.speed ?? 1) !== 1 || !!clip.reverse;
export function transitionWindows(clips) {
    const ordered = [...clips].sort((a, b) => a.start - b.start), result = [];
    for (let i = 1; i < ordered.length; i++) {
        const before = ordered[i - 1], after = ordered[i], value = transitionFields(after.transition);
        if (!value.kind || before.start + before.frames !== after.start || !before.source || !after.source) continue;
        if (['dissolve', 'wipe'].includes(value.kind) && (speedChanged(before) || speedChanged(after))) continue;
        const first = Math.min(Math.floor(value.frames / 2), before.frames), second = Math.min(value.frames - Math.floor(value.frames / 2), after.frames);
        if (first + second < 2) continue;
        result.push({cut: after.start, start: after.start - first, end: after.start + second, kind: value.kind, before, after});
    }
    return result;
}
export function transitionAt(found, number) {
    for (const window of found) if (window.start <= number && number < window.end)
        return {window, progress: (number - window.start + .5) / (window.end - window.start)};
    return {window: null, progress: 0};
}
export const needsOther = window => ['dissolve', 'wipe'].includes(window.kind);
export function otherFrame(window, number) {
    if (number < window.cut) return {clip: window.after, frame: Math.max(0, window.after.in - (window.cut - number))};
    const other = window.before;
    return {clip: other, frame: Math.min(other.length - 1, other.in + other.frames + (number - window.cut))};
}
export const dipAmount = progress => progress < .5 ? 2 * progress : 2 * (1 - progress);
export const wipeEdge = progress => progress * (1 + 2 * WIPE_SOFT) - WIPE_SOFT;
// The mask of the other side's picture: the part after the cut shows left of the moving soft edge.
export function wipeMask(progress, otherIsAfter) {
    const edge = wipeEdge(progress), a = ((edge - WIPE_SOFT) * 100).toFixed(3), b = ((edge + WIPE_SOFT) * 100).toFixed(3);
    return otherIsAfter ? `linear-gradient(to right, #000 ${a}%, transparent ${b}%)` : `linear-gradient(to right, transparent ${a}%, #000 ${b}%)`;
}
// The record edit: set (or with {} clear) the transition into each given part.
export function transitionEditor({copy, trackBy, check, finish}) {
    return function (record, ids, value) {
        const next = copy(record), clips = trackBy(next, 'v1').clips, fields = transitionFields(value);
        for (const id of [ids].flat()) {
            const clip = clips.find(c => c.id === id);
            check(clip && clip.source, 'missing');
            if (fields.kind) clip.transition = {...fields}; else delete clip.transition;
        }
        return finish(next);
    };
}
