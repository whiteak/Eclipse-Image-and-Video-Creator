// Match colour: moves the selected part's sliders so its picture's overall brightness, contrast, colour cast and
// saturation come close to another part's (after that part's own colour). The result is ordinary slider values,
// shown on the sliders and changed like any other.
import {gradePixels} from './editor_scopes.js';
import {colorFields} from './editor_color_fields.js';

const LUMA = [.2126, .7152, .0722];
// [mean red, mean green, mean blue, spread of brightness, mean saturation], 0..1, from RGBA pixels.
export function pictureStats(data) {
    let n = 0; const sum = [0, 0, 0]; let yy = 0, y2 = 0, chroma = 0;
    for (let i = 0; i < data.length; i += 4) {
        const r = data[i] / 255, g = data[i + 1] / 255, b = data[i + 2] / 255, y = LUMA[0] * r + LUMA[1] * g + LUMA[2] * b;
        sum[0] += r; sum[1] += g; sum[2] += b; yy += y; y2 += y * y; chroma += Math.max(r, g, b) - Math.min(r, g, b); n++;
    }
    const mean = yy / n;
    return [sum[0] / n, sum[1] / n, sum[2] / n, Math.sqrt(Math.max(0, y2 / n - mean * mean)), chroma / n];
}
const KEYS = ['exposure', 'contrast', 'temperature', 'tint', 'saturation'];
const LIMITS = {exposure: [-2, 2], contrast: [-1, 1], temperature: [-1, 1], tint: [-1, 1], saturation: [0, 2]};
const WEIGHTS = [1, 1, 1, 1.5, 1];
// Nelder-Mead over the five sliders, from the part's present values; small pictures (64 x 36) keep it quick.
export function matchColor(target, wanted, start = {}) {
    const base = colorFields(start), clamp = (k, v) => Math.min(LIMITS[k][1], Math.max(LIMITS[k][0], v));
    const fields = x => ({...base, ...Object.fromEntries(KEYS.map((k, i) => [k, clamp(k, x[i])]))});
    const cost = x => {
        const graded = gradePixels(new Uint8ClampedArray(target), fields(x)), got = pictureStats(graded);
        // A little pull towards no change keeps the answer plain when the pictures already agree.
        return got.reduce((sum, v, i) => sum + WEIGHTS[i] * (v - wanted[i]) ** 2, 0) + 1e-5 * x.reduce((s, v, i) => s + (v - (i === 4 ? 1 : 0)) ** 2, 0);
    };
    let simplex = [KEYS.map(k => base[k] ?? (k === 'saturation' ? 1 : 0))];
    for (let i = 0; i < KEYS.length; i++) { const p = simplex[0].slice(); p[i] += i === 0 ? .3 : .2; simplex.push(p); }
    let scores = simplex.map(cost);
    for (let step = 0; step < 220; step++) {
        const order = scores.map((s, i) => i).sort((a, b) => scores[a] - scores[b]);
        simplex = order.map(i => simplex[i]); scores = order.map(i => scores[i]);
        if (scores.at(-1) - scores[0] < 1e-9) break;
        const centre = simplex[0].map((_, j) => simplex.slice(0, -1).reduce((s, p) => s + p[j], 0) / (simplex.length - 1));
        const toward = (a, k) => centre.map((c, j) => c + k * (simplex.at(-1)[j] - c) * a);
        const reflected = toward(1, -1), r = cost(reflected);
        if (r < scores[0]) { const expanded = toward(1, -2), e = cost(expanded); [simplex[simplex.length - 1], scores[scores.length - 1]] = e < r ? [expanded, e] : [reflected, r]; }
        else if (r < scores.at(-2)) { simplex[simplex.length - 1] = reflected; scores[scores.length - 1] = r; }
        else {
            const contracted = toward(1, .5), c = cost(contracted);
            if (c < scores.at(-1)) { simplex[simplex.length - 1] = contracted; scores[scores.length - 1] = c; }
            else { simplex = simplex.map(p => p.map((v, j) => simplex[0][j] + (v - simplex[0][j]) / 2)); scores = simplex.map(cost); }
        }
    }
    const best = simplex[scores.indexOf(Math.min(...scores))];
    return colorFields(Object.fromEntries(Object.entries(fields(best)).map(([k, v]) => [k, Math.round(v * 100) / 100])));
}
// One frame of a source, `seconds` in, drawn small: RGBA pixels, or null if the browser cannot read it.
export function grabFrame(url, seconds, width = 64, height = 36) {
    return new Promise(resolve => {
        const video = document.createElement('video'); let done = false;
        const finish = value => { if (done) return; done = true; clearTimeout(timer); video.removeAttribute('src'); video.load(); resolve(value); };
        const timer = setTimeout(() => finish(null), 8000);
        video.muted = true; video.preload = 'auto'; video.crossOrigin = 'anonymous';
        video.onerror = () => finish(null);
        video.onloadedmetadata = () => { video.currentTime = Math.min(seconds, Math.max(0, (video.duration || seconds) - .05)); };
        video.onseeked = () => {
            try {
                const canvas = document.createElement('canvas'); canvas.width = width; canvas.height = height;
                const ctx = canvas.getContext('2d', {willReadFrequently: true}); ctx.drawImage(video, 0, 0, width, height);
                finish(ctx.getImageData(0, 0, width, height).data);
            } catch { finish(null); }
        };
        video.src = url;
    });
}
