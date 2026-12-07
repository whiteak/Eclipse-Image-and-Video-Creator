// The mixer: each sound track's level and its place between the left and right speakers, in one small window.
// The preview and the export mix with the same numbers (editor_audio_model.js mixGains / editor_audio.py mix_gains).
import {MIX_RANGES, setTrackMix} from './editor_audio_model.js';
import {row, slider, button} from './editor_adjust.js';

const el = (tag, cls, text) => { const node = document.createElement(tag); if (cls) node.className = cls; if (text != null) node.textContent = text; return node; };
export const levelText = value => value ? `${value > 0 ? '+' : ''}${value.toFixed(1)} dB` : '0 dB';
export const panText = value => Math.abs(value) < .005 ? 'C' : `${value < 0 ? 'L' : 'R'} ${Math.round(Math.abs(value) * 100)}`;

export function createMixer({state, t, anchor, onError = () => {}}) {
    const panel = el('div', 'fv-ed-mixer'); panel.hidden = true; panel.setAttribute('role', 'dialog'); panel.setAttribute('aria-label', t('Mixer', '混音台'));
    const names = {a1: t('Main sound', '主声音'), a2: t('Second sound', '第二声音'), a3: t('Recording', '录音'),
        a4: t('Dialogue', '人声'), a5: t('Music', '音乐'), a6: t('Ambience', '环境声')};
    let widgets = [];
    const save = (id, values) => { try { state.apply(t('Mixer', '混音台'), record => setTrackMix(record, id, values)); } catch (error) { onError(error); } };
    function build() {
        widgets.forEach(w => w.dispose?.()); widgets = [];
        const title = el('div', 'fv-ed-mixer-title', t('Mixer', '混音台'));
        const close = button(t('Close', '关闭'), {onClick: () => open(false)}); close.classList.add('fv-ed-mixer-close'); widgets.push(close);
        const head = el('div', 'fv-ed-mixer-head'); head.append(title, close);
        const rows = state.record.tracks.filter(track => track.kind === 'audio').map(track => {
            const box = el('div', 'fv-ed-mixer-track'); box.dataset.track = track.id;
            const label = el('div', 'fv-ed-mixer-name', names[track.id] || track.id.toUpperCase());
            const level = slider({min: MIX_RANGES.gain_db[0], max: MIX_RANGES.gain_db[1], step: .5, value: track.gain_db || 0, format: levelText,
                label: `${label.textContent} ${t('level', '音量')}`, onChange: value => save(track.id, {gain_db: value})});
            const pan = slider({min: -1, max: 1, step: .05, value: track.pan || 0, format: panText,
                label: `${label.textContent} ${t('left or right', '左右')}`, onChange: value => save(track.id, {pan: value})});
            level.input.dataset.mix = 'gain_db'; pan.input.dataset.mix = 'pan';
            // A double-click puts a slider back in the middle.
            level.input.ondblclick = () => save(track.id, {gain_db: 0}); pan.input.ondblclick = () => save(track.id, {pan: 0});
            widgets.push(level, pan);
            box.append(label, row(t('Level', '音量'), level), row(t('Left / right', '左右'), pan));
            if (track.muted) box.dataset.muted = 'true';
            return box;
        });
        const note = el('p', 'fv-ed-mixer-note', t('Loudness for YouTube or TV is set when you export.', '导出时可以设置适合 YouTube 或电视的响度。'));
        panel.replaceChildren(head, ...rows, note);
    }
    function open(value) {
        panel.hidden = !value; anchor?.setAttribute('aria-expanded', String(value));
        if (value) { build(); panel.querySelector('input')?.focus(); }
    }
    const unsubscribe = state.subscribe(event => {
        if (event.type !== 'record' || panel.hidden) return;
        // Rebuild for a changed track list or an undo; a slider being moved keeps its place.
        if (!panel.contains(document.activeElement) || document.activeElement.type !== 'range') build();
    });
    const outside = event => { if (!panel.hidden && !panel.contains(event.target) && !anchor?.contains(event.target)) open(false); };
    document.addEventListener('pointerdown', outside, true);
    return {element: panel, open, toggle: () => open(panel.hidden), get opened() { return !panel.hidden; },
        dismiss(event) { if (panel.hidden) return false; event.preventDefault(); event.stopPropagation(); open(false); anchor?.focus(); return true; },
        dispose() { unsubscribe(); document.removeEventListener('pointerdown', outside, true); widgets.forEach(w => w.dispose?.()); panel.remove(); }};
}
