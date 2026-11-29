// A picture into a video in one click (Images' Make a video, or anywhere else that has a picture): Create opens with the
// picture as the first frame, the video shaped like the picture (the nearest of Create's shapes, at the usual size, so
// little is cropped away), and a prompt whose [bracketed] part says what to write: what happens in the shot.
import {allFrameShapes, frameSize} from './frame_sizes.js';

const PIXELS = 832 * 1472 / 1024 ** 2;   // the size of Create's portrait recipes
const plain = (en) => en;

export const MOTION_PROMPT = [
    '[What happens: the person turns slowly and smiles at the camera], natural movement, steady camera.',
    '[发生了什么：人物慢慢转身，对着镜头微笑]，动作自然，镜头平稳。',
];

// Create's settings for a picture of this width / height ratio.
export function videoShape(ratio) {
    const r = Number.isFinite(ratio) && ratio > 0 ? ratio : 9 / 16;
    const [, , nearest] = allFrameShapes(plain).reduce((best, shape) => Math.abs(Math.log(shape[2] / r)) < Math.abs(Math.log(best[2] / r)) ? shape : best);
    return frameSize(PIXELS, nearest);
}

export function pictureExample({url, file, ratio}) {
    return {assets: [{url, file, role: 'first'}], prompt: MOTION_PROMPT, settings: videoShape(ratio)};
}

const visible = node => node && (node.checkVisibility ? node.checkVisibility() : node.offsetParent !== null);
const studioOpen = () => document.querySelector('dialog.fv-studio:not(.fv-editor):not(.fv-autopilot)[open]');

async function until(test, ms) {
    for (const end = Date.now() + ms; Date.now() < end; await new Promise(r => setTimeout(r, 100))) { const hit = test(); if (hit) return hit; }
    return null;
}

// Switches to Create with the shared top bar (so the view in front closes the usual way), then fills it in.
export async function startVideoFrom(picture) {
    if (!studioOpen()) {
        const tab = [...document.querySelectorAll('.fv-view-switch [data-view="studio"]')].find(visible);
        tab?.click();
        if (!await until(studioOpen, 10000)) return {ok: false, reason: 'no_workspace'};
    }
    const {tryIt} = await import('./feature_tour.js');
    const result = await tryIt(pictureExample(picture));
    if (result?.ok) {
        const box = studioOpen()?.querySelector('[data-fv-guide="describe"]');
        const start = box ? box.value.indexOf('[') : -1, end = start < 0 ? -1 : box.value.indexOf(']', start);
        if (end > start) { box.focus(); box.setSelectionRange(start, end + 1); }
    }
    return result;
}
