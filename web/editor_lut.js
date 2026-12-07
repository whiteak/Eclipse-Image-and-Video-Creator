// LUTs on the page (freevideo_engine/editor_lut.py keeps the files and the export applies them exactly). The preview
// cannot run a 3D LUT through its SVG filter, so it draws a close fit of it instead: one curve per channel, then a
// colour matrix, which the filter can do. The fit is worked out once per LUT and strength.
export const LUT_ID = /^[0-9a-f]{16}$/;
export function lutFields(value) {
    if (!value || typeof value !== 'object' || typeof value.lut !== 'string' || !LUT_ID.test(value.lut)) return {};
    const result = {lut: value.lut}, amount = value.lut_amount ?? 1;
    if (typeof amount === 'number' && Number.isFinite(amount) && amount !== 1) result.lut_amount = Math.round(Math.min(1, Math.max(0, amount)) * 10000) / 10000;
    return result;
}
export function parseCube(text) {
    let size = null, low = [0, 0, 0], high = [1, 1, 1]; const rows = [];
    for (const raw of String(text).split(/\r?\n/)) {
        const line = raw.split('#')[0].trim(); if (!line) continue;
        const parts = line.split(/\s+/), word = parts[0].toUpperCase();
        if (word === 'LUT_3D_SIZE') size = Number(parts[1]);
        else if (word === 'LUT_1D_SIZE') throw new Error('Only 3D LUTs');
        else if (word === 'DOMAIN_MIN') low = parts.slice(1, 4).map(Number);
        else if (word === 'DOMAIN_MAX') high = parts.slice(1, 4).map(Number);
        else if (word === 'TITLE' || word === 'LUT_3D_INPUT_RANGE') continue;
        else { if (parts.length !== 3) throw new Error('Invalid LUT line'); rows.push(parts.map(Number)); }
    }
    if (!Number.isInteger(size) || size < 2 || size > 65 || rows.length !== size ** 3) throw new Error('Invalid LUT size');
    const data = new Float32Array(rows.flat());
    if (!data.every(Number.isFinite)) throw new Error('Invalid LUT values');
    return {size, data, low, high};
}
// The LUT's output for one colour (0..1), trilinear as in the export.
export function sampleLUT({size, data, low, high}, rgb) {
    const s = rgb.map((v, c) => Math.min(1, Math.max(0, (v - low[c]) / (high[c] - low[c]))) * (size - 1));
    const base = s.map(v => Math.min(Math.floor(v), size - 2)), f = s.map((v, c) => v - base[c]), out = [0, 0, 0];
    for (let db = 0; db < 2; db++) for (let dg = 0; dg < 2; dg++) for (let dr = 0; dr < 2; dr++) {
        const w = (db ? f[2] : 1 - f[2]) * (dg ? f[1] : 1 - f[1]) * (dr ? f[0] : 1 - f[0]);
        const i = (((base[2] + db) * size + base[1] + dg) * size + base[0] + dr) * 3;
        for (let c = 0; c < 3; c++) out[c] += data[i + c] * w;
    }
    return out.map(v => Math.min(1, Math.max(0, v)));
}
const KNOTS = 11;
function solve(a, b) {
    // Gaussian elimination with partial pivoting on a small square system (a is n x n, b is n).
    const n = b.length, m = a.map((row, i) => [...row, b[i]]);
    for (let k = 0; k < n; k++) {
        let p = k; for (let i = k + 1; i < n; i++) if (Math.abs(m[i][k]) > Math.abs(m[p][k])) p = i;
        [m[k], m[p]] = [m[p], m[k]]; const d = m[k][k] || 1e-12;
        for (let i = k + 1; i < n; i++) { const r = m[i][k] / d; if (r) for (let j = k; j <= n; j++) m[i][j] -= r * m[k][j]; }
    }
    const x = new Array(n).fill(0);
    for (let i = n - 1; i >= 0; i--) { let s = m[i][n]; for (let j = i + 1; j < n; j++) s -= m[i][j] * x[j]; x[i] = s / (m[i][i] || 1e-12); }
    return x;
}
const hat = v => { const s = Math.min(1, Math.max(0, v)) * (KNOTS - 1), k = Math.min(Math.floor(s), KNOTS - 2), f = s - k; return [k, f]; };
// Curves (KNOTS points per channel, 0..1) then a 3 x 4 matrix (with offset), fitted to the LUT mixed in by `amount`.
export function fitLUT(lut, amount = 1, grid = 11) {
    const points = [];
    for (let b = 0; b < grid; b++) for (let g = 0; g < grid; g++) for (let r = 0; r < grid; r++) {
        const x = [r, g, b].map(v => v / (grid - 1)), y = sampleLUT(lut, x);
        points.push([x, y.map((v, c) => x[c] + (v - x[c]) * amount)]);
    }
    let curves = [0, 1, 2].map(() => Array.from({length: KNOTS}, (_, k) => k / (KNOTS - 1)));
    let matrix = [[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 0]];
    const curved = x => x.map((v, c) => { const [k, f] = hat(v); return curves[c][k] * (1 - f) + curves[c][k + 1] * f; });
    for (let round = 0; round < 6; round++) {
        // The matrix for these curves: one least-squares line per output channel.
        const ata = Array.from({length: 4}, () => new Array(4).fill(0)), atb = [0, 1, 2].map(() => new Array(4).fill(0));
        for (const [x, y] of points) {
            const u = [...curved(x), 1];
            for (let i = 0; i < 4; i++) { for (let j = 0; j < 4; j++) ata[i][j] += u[i] * u[j]; for (let c = 0; c < 3; c++) atb[c][i] += u[i] * y[c]; }
        }
        for (let i = 0; i < 4; i++) ata[i][i] += 1e-6;
        matrix = [0, 1, 2].map(c => solve(ata, atb[c]));
        // The curves for this matrix: every output channel at once, the knots as unknowns.
        const n = 3 * KNOTS + 3, A = Array.from({length: n}, () => new Array(n).fill(0)), B = new Array(n).fill(0);
        for (const [x, y] of points) for (let c = 0; c < 3; c++) {
            const row = new Map();
            for (let j = 0; j < 3; j++) { const [k, f] = hat(x[j]), w = matrix[c][j]; row.set(j * KNOTS + k, (row.get(j * KNOTS + k) || 0) + w * (1 - f)); row.set(j * KNOTS + k + 1, (row.get(j * KNOTS + k + 1) || 0) + w * f); }
            row.set(3 * KNOTS + c, 1);
            for (const [i, wi] of row) { B[i] += wi * y[c]; for (const [j, wj] of row) A[i][j] += wi * wj; }
        }
        for (let i = 0; i < n; i++) A[i][i] += 1e-4;
        const v = solve(A, B);
        curves = [0, 1, 2].map(c => v.slice(c * KNOTS, (c + 1) * KNOTS));
        matrix = matrix.map((row, c) => [row[0], row[1], row[2], v[3 * KNOTS + c]]);
    }
    // The filter keeps every step within 0..1, so each curve is stretched to fill exactly that and the matrix takes
    // the difference: the same colours, with nothing lost between the two steps.
    curves.forEach((curve, j) => {
        const low = Math.min(...curve), span = Math.max(...curve) - low || 1;
        curves[j] = curve.map(v => (v - low) / span);
        matrix = matrix.map(row => { const next = row.slice(); next[3] += row[j] * low; next[j] = row[j] * span; return next; });
    });
    return {curves, matrix};
}
export function applyFit(fit, rgb) {
    const curved = rgb.map((v, c) => { const [k, f] = hat(v); return fit.curves[c][k] * (1 - f) + fit.curves[c][k + 1] * f; });
    return fit.matrix.map(row => Math.min(1, Math.max(0, row[0] * curved[0] + row[1] * curved[1] + row[2] * curved[2] + row[3])));
}
// Loaded LUTs and their fits, shared by every preview on the page. `configureLuts` says how to fetch a file's text.
const parsed = new Map(), fits = new Map(), waiting = new Map();
let fetchText = null;
export function configureLuts(fetcher) { fetchText = fetcher; }
// The fit for this LUT and strength, or null while it loads (then `ready` runs once it can be drawn).
export function lutFit(id, amount = 1, ready = null) {
    const key = `${id}/${amount}`;
    if (fits.has(key)) return fits.get(key);
    if (parsed.has(id)) { const lut = parsed.get(id); const fit = lut ? fitLUT(lut, amount) : null; fits.set(key, fit); return fit; }
    if (ready) { if (!waiting.has(id)) waiting.set(id, new Set()); waiting.get(id).add(ready); }
    if (!waiting.get(id)?.started && fetchText) {
        const list = waiting.get(id) || new Set(); list.started = true; waiting.set(id, list);
        Promise.resolve(fetchText(id)).then(text => parsed.set(id, parseCube(text))).catch(() => parsed.set(id, null))
            .finally(() => { const queued = waiting.get(id); waiting.delete(id); for (const run of queued || []) run(); });
    }
    return null;
}
