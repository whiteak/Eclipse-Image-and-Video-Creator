// Scopes for the Colour tab: a waveform, an RGB parade and a vectorscope of the frame under the playhead, with the
// part's colour worked out on the pixels the way the export does it (freevideo_engine/editor_color.py steps 1-3).
import {lines, exponent, saturationMatrix, colorFields} from './editor_color_fields.js';
import {lutFit, applyFit} from './editor_lut.js';

export const SCOPE_MODES = Object.freeze(['waveform', 'parade', 'vector']);
// The part's tone lines, midtone curve and saturation on RGBA pixels (a Uint8ClampedArray, which rounds), in place;
// blur, vignette and fades are left out.
export function gradePixels(data, color) {
    const fields = colorFields(color);
    if (!Object.keys(fields).some(k => !['blur', 'sharpen', 'vignette'].includes(k))) return data;
    // An imported LUT first, as its preview fit (the export applies the LUT itself).
    const fit = fields.lut ? lutFit(fields.lut, Math.round((fields.lut_amount ?? 1) * 20) / 20) : null;
    if (fit) for (let i = 0; i < data.length; i += 4) {
        const out = applyFit(fit, [data[i] / 255, data[i + 1] / 255, data[i + 2] / 255]);
        data[i] = out[0] * 255; data[i + 1] = out[1] * 255; data[i + 2] = out[2] * 255;
    }
    const {slopes, intercept} = lines(fields), p = exponent(fields), m = saturationMatrix(fields), tables = [0, 1, 2].map(c => {
        const table = new Float32Array(256);
        for (let v = 0; v < 256; v++) table[v] = Math.min(1, Math.max(0, Math.min(1, Math.max(0, v / 255 * slopes[c] + intercept)) ** p));
        return table;
    });
    const plain = (fields.saturation ?? 1) === 1;
    for (let i = 0; i < data.length; i += 4) {
        const r = tables[0][data[i]], g = tables[1][data[i + 1]], b = tables[2][data[i + 2]];
        if (plain) { data[i] = r * 255; data[i + 1] = g * 255; data[i + 2] = b * 255; continue; }
        for (let c = 0; c < 3; c++) data[i + c] = Math.min(1, Math.max(0, m[c][0] * r + m[c][1] * g + m[c][2] * b)) * 255;
    }
    return data;
}
const LUMA = [.2126, .7152, .0722];
// Counts of where the pixels land on a width x height scope.
export function scopeCounts(data, w, h, mode, width = 256, height = 128) {
    const counts = new Uint32Array(width * height);
    const put = (x, y) => { counts[Math.min(height - 1, Math.max(0, y)) * width + Math.min(width - 1, Math.max(0, x))]++; };
    for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) {
        const i = (y * w + x) * 4, r = data[i], g = data[i + 1], b = data[i + 2];
        if (mode === 'vector') {
            // Rec. 709 colour difference: blue to the right, red upwards, as on a usual vectorscope.
            const yy = LUMA[0] * r + LUMA[1] * g + LUMA[2] * b, cb = (b - yy) / 1.8556, cr = (r - yy) / 1.5748;
            put(Math.round(width / 2 + cb / 255 * height * .9), Math.round(height / 2 - cr / 255 * height * .9));
        } else if (mode === 'parade') {
            const third = Math.floor(width / 3), column = Math.floor(x / w * third);
            [r, g, b].forEach((v, c) => put(c * third + column, Math.round((1 - v / 255) * (height - 1))));
        } else put(Math.floor(x / w * width), Math.round((1 - (LUMA[0] * r + LUMA[1] * g + LUMA[2] * b) / 255) * (height - 1)));
    }
    return counts;
}
const TINTS = {waveform: [[150, 255, 150]], parade: [[255, 90, 90], [90, 255, 110], [110, 150, 255]], vector: [[200, 230, 255]]};
export function drawScope(canvas, data, w, h, mode) {
    const width = canvas.width, height = canvas.height, ctx = canvas.getContext('2d');
    const counts = scopeCounts(data, w, h, mode, width, height), image = ctx.createImageData(width, height);
    const scale = 255 / Math.log1p(Math.max(4, w * h / width * .6)), third = Math.floor(width / 3);
    for (let i = 0; i < counts.length; i++) {
        const tint = TINTS[mode][mode === 'parade' ? Math.min(2, Math.floor((i % width) / third)) : 0];
        // Any pixel at all shows clearly; busier places grow brighter on a log scale.
        const level = counts[i] ? .35 + .65 * Math.min(255, Math.log1p(counts[i]) * scale) / 255 : 0, o = i * 4;
        image.data[o] = tint[0] * level; image.data[o + 1] = tint[1] * level; image.data[o + 2] = tint[2] * level; image.data[o + 3] = 255;
    }
    ctx.putImageData(image, 0, 0);
    ctx.strokeStyle = 'rgba(255,255,255,.18)'; ctx.lineWidth = 1; ctx.beginPath();
    if (mode === 'vector') {
        ctx.arc(width / 2, height / 2, height * .45, 0, Math.PI * 2);
        // The line skin tones sit near, whatever the skin colour.
        const a = 123 * Math.PI / 180; ctx.moveTo(width / 2, height / 2); ctx.lineTo(width / 2 + Math.cos(a) * height * .45, height / 2 - Math.sin(a) * height * .45);
    } else for (const level of [0, .25, .5, .75, 1]) { const y = Math.round((1 - level) * (height - 1)) + .5; ctx.moveTo(0, y); ctx.lineTo(width, y); }
    ctx.stroke();
}
