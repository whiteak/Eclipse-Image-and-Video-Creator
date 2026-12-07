// The preview of transitions on the picture track: the other side of a dissolve or wipe plays in a picture of its own
// over the shown part (with its own colour), and a dip is an overlay of black or white. Same rules as the export.
import {transitionWindows, transitionAt, needsOther, otherFrame, dipAmount, wipeMask} from './editor_transition_fields.js';
import {createColorFilter, colorFields} from './editor_color_fields.js';
import {showMotion} from './editor_motion_fields.js';
import {sourceKey, mediaURL} from './editor_store.js';

export function createPreviewTransition(frame, {sources, api}) {
    const layer = document.createElement('div'), video = document.createElement('video'), dip = document.createElement('div');
    layer.className = 'fv-ed-transition'; dip.className = 'fv-ed-transition-dip';
    for (const node of [layer, dip]) { node.setAttribute('aria-hidden', 'true'); node.hidden = true; node.style.cssText = 'position:absolute;inset:0;pointer-events:none'; }
    video.muted = true; video.playsInline = true; video.preload = 'auto'; video.setAttribute('aria-hidden', 'true');
    video.style.cssText = 'position:absolute;inset:0;width:100%;height:100%;object-fit:contain';
    layer.append(video);
    const filter = createColorFilter(layer);
    // Over the shown picture and under its vignette and fade; the dip goes over those, under the text.
    const vignette = frame.querySelector(':scope > .fv-ed-color-vignette'), fade = frame.querySelector(':scope > .fv-ed-color-fade');
    if (vignette) vignette.before(layer); else frame.append(layer);
    if (fade) fade.after(dip); else frame.append(dip);
    let windows = [], clips = null, url = '', pending = null;
    // A seek asked for before the new source has loaded is made again once it has.
    video.addEventListener('loadedmetadata', () => { if (pending !== null) video.currentTime = pending; });
    const hide = () => {
        if (!layer.hidden) { layer.hidden = true; video.pause(); }
        dip.hidden = true;
    };
    function update({record, position, playing, rate = 1, preview = false}) {
        const track = record.tracks[0];
        if (track.clips !== clips) { clips = track.clips; windows = transitionWindows(clips); }
        const {window, progress} = windows.length && !preview ? transitionAt(windows, position) : {window: null};
        if (!window) { hide(); return; }
        if (!needsOther(window)) {
            if (!layer.hidden) { layer.hidden = true; video.pause(); }
            dip.hidden = false; dip.style.background = window.kind === 'dip_white' ? '#fff' : '#000'; dip.style.opacity = String(dipAmount(progress));
            return;
        }
        dip.hidden = true;
        const {clip: other, frame: wanted} = otherFrame(window, position), metadata = sources.get(sourceKey(other.source));
        if (!metadata?.video || metadata.missing) { hide(); return; }
        const next = mediaURL(api, metadata.video);
        if (next !== url) { url = next; video.src = next; }
        const target = (wanted + .5) / 24; pending = target;
        if (playing && rate === 1) {
            if (video.paused) { video.currentTime = target; video.play().catch(() => {}); }
            else if (Math.abs(video.currentTime - target) > 3 / 24) video.currentTime = target;
        } else {
            if (!video.paused) video.pause();
            if (Math.abs(video.currentTime - target) > 1 / 48) video.currentTime = target;
        }
        const otherIsAfter = position < window.cut, color = colorFields(other.color);
        showMotion(video, other.motion, other.frames, wanted - other.in);
        if (Object.keys(color).length) { filter.set(color, frame.clientWidth); video.style.filter = filter.url; } else video.style.filter = '';
        layer.style.opacity = window.kind === 'dissolve' ? String(otherIsAfter ? progress : 1 - progress) : '1';
        const mask = window.kind === 'wipe' ? wipeMask(progress, otherIsAfter) : '';
        layer.style.maskImage = layer.style.webkitMaskImage = mask;
        layer.hidden = false;
    }
    return {update, dispose() { video.pause(); video.removeAttribute('src'); video.load(); filter.dispose(); layer.remove(); dip.remove(); }};
}
