// Colour and picture fades of one part: sparse fields and the preview's drawing of them.
// The numbers and the order are freevideo_engine/editor_color.py's, so the preview shows what is exported:
// one line per channel (balance, exposure, highlights, shadows, contrast), midtones, saturation, vignette, then the fade.
export const COLOR_DEFAULTS = Object.freeze({exposure: 0, contrast: 0, midtones: 0, shadows: 0, highlights: 0, saturation: 1,
    temperature: 0, tint: 0, vignette: 0, blur: 0, sharpen: 0});
export const COLOR_RANGES = Object.freeze({exposure: [-2, 2], contrast: [-1, 1], midtones: [-1, 1], shadows: [-1, 1], highlights: [-1, 1],
    saturation: [0, 2], temperature: [-1, 1], tint: [-1, 1], vignette: [0, 1], blur: [0, 1], sharpen: [0, 1]});
export const FADE_FRAMES = 240;
import {lutFields, lutFit} from './editor_lut.js';
const LUMA = [.2126, .7152, .0722];
const VIGNETTE_START = .4, VIGNETTE_DEPTH = .75;
export const BLUR_SIZE = .01, SHARPEN_SIZE = .0015, SHARPEN_AMOUNT = 1.5;
export const blurSigma = (color, width) => (color.blur || 0) * BLUR_SIZE * width;
export const sharpenSigma = width => Math.max(.5, SHARPEN_SIZE * width);
const round4 = value => Math.round(value * 10000) / 10000;

export function colorFields(value) {
    value = value && typeof value === 'object' ? value : {};
    const result = {};
    for (const [key, fallback] of Object.entries(COLOR_DEFAULTS)) {
        const v = value[key], [low, high] = COLOR_RANGES[key];
        const item = typeof v !== 'number' || !Number.isFinite(v) ? fallback : Math.min(high, Math.max(low, v));
        if (item !== fallback) result[key] = round4(item);
    }
    return Object.assign(result, lutFields(value));
}
export function fadeFields(value) {
    value = value && typeof value === 'object' ? value : {};
    const result = {};
    for (const key of ['in', 'out']) if (Number.isInteger(value[key]) && value[key] > 0 && value[key] <= FADE_FRAMES) result[key] = value[key];
    if (Object.keys(result).length && value.to === 'white') result.to = 'white';
    return result;
}
// The record's clip fields: only picture parts carry them, and an empty one is left out.
export function colorClipFields(item, kind, check) {
    const result = {};
    for (const [name, read] of [['color', colorFields], ['picture_fade', fadeFields]]) {
        if (item[name] === undefined) continue;
        check(kind === 'video' && item[name] && typeof item[name] === 'object' && !Array.isArray(item[name]), 'invalid');
        const fields = read(item[name]);
        if (Object.keys(fields).length) result[name] = fields;
    }
    return result;
}
// A cut keeps the fade-in on the first half and the fade-out on the second.
export function splitColorFields(left, right) {
    // The transition is into the part's start, which the first half keeps.
    delete right.transition;
    if (left.picture_fade) {
        const {out, ...rest} = left.picture_fade; left.picture_fade = fadeFields(rest);
        if (!Object.keys(left.picture_fade).length) delete left.picture_fade;
    }
    if (right.picture_fade) {
        const {in: _in, ...rest} = right.picture_fade; right.picture_fade = fadeFields(rest);
        if (!Object.keys(right.picture_fade).length) delete right.picture_fade;
    }
}
export function colorEditor({copy, trackBy, check, finish}) {
    return function (record, ids, {color, picture_fade: fade} = {}) {
        const next = copy(record), clips = trackBy(next, 'v1').clips;
        for (const id of [ids].flat()) {
            const clip = clips.find(c => c.id === id);
            check(clip && clip.source, 'missing');
            for (const [name, value, read] of [['color', color, colorFields], ['picture_fade', fade, fadeFields]]) {
                if (value === undefined) continue;
                const fields = read(value);
                if (Object.keys(fields).length) clip[name] = fields; else delete clip[name];
            }
            if (clip.picture_fade) {
                const most = Math.max(1, clip.frames);
                for (const key of ['in', 'out']) if (clip.picture_fade[key] > most) clip.picture_fade[key] = most;
            }
        }
        return finish(next);
    };
}

export function balance(color) {
    const t = color.temperature || 0, m = color.tint || 0;
    return [1 + .12 * t + .06 * m, 1 - .1 * m, 1 - .12 * t + .06 * m];
}
export function lines(color) {
    const g = 2 ** (color.exposure || 0) * (1 + .5 * (color.highlights || 0));
    const s = .25 * (color.shadows || 0), c = 2 ** (color.contrast || 0);
    return {slopes: balance(color).map(b => g * b * (1 - s) * c), intercept: (s - .5) * c + .5};
}
export const exponent = color => 2 ** -(color.midtones || 0);
export function saturationMatrix(color) {
    const s = color.saturation ?? 1;
    return [0, 1, 2].map(i => [0, 1, 2].map(j => LUMA[j] * (1 - s) + (i === j ? s : 0)));
}
const smoothstep = (a, b, x) => { const t = Math.min(1, Math.max(0, (x - a) / (b - a))); return t * t * (3 - 2 * t); };
export const vignetteShade = (strength, distance) => VIGNETTE_DEPTH * strength * smoothstep(VIGNETTE_START, 1, distance);
export function fadeAmount(fade, frames, local) {
    let amount = 0;
    if (fade?.in && local < fade.in) amount = Math.max(amount, 1 - (local + 1) / (fade.in + 1));
    if (fade?.out && local >= frames - fade.out) amount = Math.max(amount, 1 - (frames - local) / (fade.out + 1));
    return amount;
}
// CSS for the vignette overlay: black whose opacity follows vignetteShade from the centre (0) to the corners (100%).
export function vignetteGradient(strength) {
    const stops = [];
    for (let i = 0; i <= 12; i++) {
        const d = VIGNETTE_START + (1 - VIGNETTE_START) * i / 12;
        stops.push(`rgba(0,0,0,${vignetteShade(strength, d).toFixed(4)}) ${(d * 100).toFixed(2)}%`);
    }
    return `radial-gradient(ellipse farthest-corner at 50% 50%, rgba(0,0,0,0) 0%, ${stops.join(', ')})`;
}

const SVG = 'http://www.w3.org/2000/svg';
let serial = 0;
// One hidden SVG filter per preview: set(color) rewrites its numbers, and `url` goes in the picture's CSS filter.
export function createColorFilter(host) {
    const id = `fv-ed-color-${++serial}`;
    const svg = document.createElementNS(SVG, 'svg');
    svg.setAttribute('width', '0'); svg.setAttribute('height', '0'); svg.setAttribute('aria-hidden', 'true');
    svg.style.position = 'absolute'; svg.style.width = svg.style.height = '0'; svg.style.pointerEvents = 'none';
    const filter = document.createElementNS(SVG, 'filter'); filter.id = id;
    // sRGB: the numbers apply to the picture's own values, as the export's do (the default would be linear light).
    filter.setAttribute('color-interpolation-filters', 'sRGB');
    filter.setAttribute('x', '0'); filter.setAttribute('y', '0'); filter.setAttribute('width', '1'); filter.setAttribute('height', '1');
    // Step 0: blur, then an unsharp mask (the sharpened picture minus a little of its own blur).
    const blur = document.createElementNS(SVG, 'feGaussianBlur'), soft = document.createElementNS(SVG, 'feGaussianBlur');
    const sharpen = document.createElementNS(SVG, 'feComposite');
    // Near the frame's edge a blur takes in transparent pixels; making it opaque again divides them back out, so the
    // edge keeps its own colour as the export's does, instead of darkening.
    const opaque = result => {
        const node = document.createElementNS(SVG, 'feComponentTransfer'), alpha = document.createElementNS(SVG, 'feFuncA');
        alpha.setAttribute('type', 'linear'); alpha.setAttribute('slope', '0'); alpha.setAttribute('intercept', '1');
        node.append(alpha); node.setAttribute('result', result); return node;
    };
    blur.setAttribute('in', 'SourceGraphic'); blur.setAttribute('result', 'blur0');
    soft.setAttribute('in', 'blurred'); soft.setAttribute('result', 'soft0');
    const blurred = opaque('blurred'), softened = opaque('soft');
    for (const node of [blur, soft]) { node.setAttribute('edgeMode', 'duplicate'); node.setAttribute('stdDeviation', '0'); }
    sharpen.setAttribute('in', 'blurred'); sharpen.setAttribute('in2', 'soft'); sharpen.setAttribute('operator', 'arithmetic');
    sharpen.setAttribute('k1', '0'); sharpen.setAttribute('k4', '0'); sharpen.setAttribute('result', 'detail');
    const transfer = document.createElementNS(SVG, 'feComponentTransfer'), curve = document.createElementNS(SVG, 'feComponentTransfer');
    const funcs = ['R', 'G', 'B'].map(c => { const f = document.createElementNS(SVG, `feFunc${c}`); f.setAttribute('type', 'linear'); transfer.append(f); return f; });
    const gammas = ['R', 'G', 'B'].map(c => { const f = document.createElementNS(SVG, `feFunc${c}`); f.setAttribute('type', 'gamma'); f.setAttribute('amplitude', '1'); f.setAttribute('offset', '0'); curve.append(f); return f; });
    const matrix = document.createElementNS(SVG, 'feColorMatrix'); matrix.setAttribute('type', 'matrix');
    // An imported LUT, before the sliders: its fitted curves and matrix (editor_lut.js); flat while there is none.
    const lutCurve = document.createElementNS(SVG, 'feComponentTransfer'), lutMatrix = document.createElementNS(SVG, 'feColorMatrix');
    const lutFuncs = ['R', 'G', 'B'].map(c => { const f = document.createElementNS(SVG, `feFunc${c}`); f.setAttribute('type', 'table'); f.setAttribute('tableValues', '0 1'); lutCurve.append(f); return f; });
    lutMatrix.setAttribute('type', 'matrix'); lutMatrix.setAttribute('values', '1 0 0 0 0 0 1 0 0 0 0 0 1 0 0 0 0 0 1 0');
    lutCurve.setAttribute('in', 'detail');
    filter.append(blur, blurred, soft, softened, sharpen, lutCurve, lutMatrix, transfer, curve, matrix); svg.append(filter); host.append(svg);
    let signature = null, last = null;
    return {
        url: `url(#${id})`,
        // width: the shown frame's width in CSS pixels, which sizes the blur as the export's frame width does.
        set(color, width = 0) {
            const key = JSON.stringify([color || {}, Math.round(width)]);
            if (key === signature) return; signature = key; last = [color, width];
            const fit = color?.lut ? lutFit(color.lut, Math.round((color.lut_amount ?? 1) * 20) / 20, () => { signature = null; if (last) this.set(...last); }) : null;
            lutFuncs.forEach((f, i) => f.setAttribute('tableValues', fit ? fit.curves[i].map(v => v.toFixed(5)).join(' ') : '0 1'));
            lutMatrix.setAttribute('values', fit ? [...fit.matrix.flatMap(row => [row[0], row[1], row[2], 0, row[3]]), 0, 0, 0, 1, 0].map(v => +v.toFixed(5)).join(' ') : '1 0 0 0 0 0 1 0 0 0 0 0 1 0 0 0 0 0 1 0');
            const {slopes, intercept} = lines(color || {}), p = exponent(color || {});
            funcs.forEach((f, i) => { f.setAttribute('slope', String(slopes[i])); f.setAttribute('intercept', String(intercept)); });
            gammas.forEach(f => f.setAttribute('exponent', String(p)));
            blur.setAttribute('stdDeviation', String(blurSigma(color || {}, width)));
            const a = (color?.sharpen || 0) * SHARPEN_AMOUNT;
            soft.setAttribute('stdDeviation', String(a ? sharpenSigma(width) : 0));
            sharpen.setAttribute('k2', String(1 + a)); sharpen.setAttribute('k3', String(-a));
            const m = saturationMatrix(color || {});
            matrix.setAttribute('values', [...m.flatMap(row => [...row, 0, 0]), 0, 0, 0, 1, 0].join(' '));
        },
        dispose() { svg.remove(); },
    };
}
