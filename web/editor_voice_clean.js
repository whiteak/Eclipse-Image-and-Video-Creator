// "Clean up voice" on the Audio tab: clearer voice and less background noise for one sound part.
// The server cleans the whole file once into a new sound file, which the part then plays in place of the original;
// preview and export hear the same thing, and "Original sound" puts the first file back.
import {row, slider} from './editor_adjust.js';
import * as sound from './editor_audio_model.js';
import {sourceKey} from './editor_store.js';
import {tip} from './editor_tips.js';

const el = (tag, cls, text) => { const node = document.createElement(tag); if (cls) node.className = cls; if (text != null) node.textContent = text; return node; };
const percent = value => `${Math.round(value)}%`;

export function createVoiceClean(parent, {state, store, t, error = () => {}, notify = () => {}}) {
    const box = el('div', 'fv-ed-voice-clean');
    const heading = el('h4', 'fv-ed-color-heading', t('Clean up voice', '人声处理'));
    const clarity = slider({min: 0, max: 100, step: 5, value: 0, label: t('Clearer voice', '人声更清晰'), format: percent, onInput: () => sync()});
    const denoise = slider({min: 0, max: 100, step: 5, value: 0, label: t('Less noise', '降低噪声'), format: percent, onInput: () => sync()});
    clarity.input.classList.add('fv-ed-voice-clarity'); denoise.input.classList.add('fv-ed-voice-denoise');
    const apply = el('button', 'fv-ed-adjust-button fv-ed-voice-apply', t('Apply', '应用')); apply.type = 'button';
    const original = el('button', 'fv-ed-adjust-button fv-ed-voice-original', t('Original sound', '原始声音')); original.type = 'button';
    const buttons = el('div', 'fv-ed-voice-buttons'); buttons.append(apply, original);
    const note = el('p', 'fv-ed-audio-note fv-ed-voice-note');
    box.append(heading, row(t('Clearer voice', '人声更清晰'), clarity), row(t('Less noise', '降低噪声'), denoise), buttons, note);
    parent.append(box);
    let clip = null, reason = '', working = false, shownFor = null;
    function sync() {
        const wanted = [sound.cleanStep(clarity.value / 100), sound.cleanStep(denoise.value / 100)];
        const now = clip?.cleaned ? [clip.cleaned.clarity, clip.cleaned.denoise] : [0, 0];
        const same = wanted[0] === now[0] && wanted[1] === now[1];
        apply.disabled = !clip || !!reason || working || same || (!wanted[0] && !wanted[1]);
        apply.textContent = working ? t('Cleaning…', '处理中…') : t('Apply', '应用');
        original.hidden = !clip?.cleaned; original.disabled = !!reason || working;
        tip(apply, {name: t('Apply', '应用'), use: t('Make a cleaned copy of this sound and play it instead', '生成处理过的声音并替换播放'),
            why: !apply.disabled || working ? '' : reason || (!wanted[0] && !wanted[1] ? t('Move a slider first', '先拖动滑块') : t('Already cleaned like this', '已经这样处理过了'))});
    }
    // One sound part at a time: the sliders show what it was cleaned with.
    function render(clips, why = '') {
        clip = clips.length === 1 ? clips[0] : null; reason = why;
        box.hidden = !clip;
        if (clip && shownFor !== JSON.stringify([clip.id, clip.cleaned ?? null])) {
            shownFor = JSON.stringify([clip.id, clip.cleaned ?? null]);
            clarity.value = Math.round((clip.cleaned?.clarity ?? 0) * 100); denoise.value = Math.round((clip.cleaned?.denoise ?? 0) * 100);
        }
        clarity.disabled = denoise.disabled = !!reason || working;
        note.textContent = clip?.cleaned ? t('Cleaned. Change the sliders and press Apply to try again, or go back to the original.', '已处理。拖动滑块后按“应用”重新处理，或恢复原始声音。')
            : t('Takes a few seconds. Your original sound is kept.', '需要几秒钟。原始声音会保留。');
        sync();
    }
    apply.onclick = async () => {
        if (!clip || apply.disabled) return;
        const id = clip.id, base = clip.cleaned?.source ?? clip.source;
        const strengths = {clarity: sound.cleanStep(clarity.value / 100), denoise: sound.cleanStep(denoise.value / 100)};
        working = true; render(clip ? [clip] : [], reason);
        try {
            const made = await store.cleanVoice(base, strengths.clarity, strengths.denoise);
            await store.getSources([sourceKey(made)]);
            state.apply(t('Clean up voice', '人声处理'), record => sound.cleanVoice(record, id, made, strengths));
            notify(t('Voice cleaned', '人声已处理'));
        } catch (value) { error(value, 'audio'); }
        finally { working = false; shownFor = null; sync(); }
    };
    original.onclick = () => {
        if (!clip?.cleaned) return;
        const id = clip.id;
        try { state.apply(t('Original sound', '原始声音'), record => sound.originalVoice(record, id)); } catch (value) { error(value, 'audio'); }
    };
    return {element: box, render, dispose() { apply.onclick = original.onclick = null; clarity.dispose(); denoise.dispose(); box.remove(); }};
}
