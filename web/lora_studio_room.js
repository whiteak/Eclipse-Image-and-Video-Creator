// LoRA Studio inside Eclipse: its page in a full-window room over the view, so making and training a character's
// LoRA happens without leaving Eclipse (it used to open only in a new browser tab). The page itself is served by
// freevideo_engine/lora_studio; ?embedded=1 tells it to leave out its own "Open Eclipse" link.
const el = (tag, className, text) => { const node = document.createElement(tag); if (className) node.className = className; if (text != null) node.textContent = text; return node; };
let open = null;

export function studioPath(query = {}) {
    const search = new URLSearchParams({...query, embedded: '1'});
    return '/freevideo/lora-studio/?' + search;
}

/** Opens LoRA Studio over the view (query: {card, new} or {dataset}); resolves when it is closed. */
export function openLoraStudio(t = (en) => en, query = {}) {
    if (open) { open.frame.src = studioPath(query); return open.closed; }
    if (!document.querySelector('link[data-fv-lora-room]')) {
        const css = document.createElement('link'); css.rel = 'stylesheet'; css.dataset.fvLoraRoom = '1';
        css.href = new URL('./lora_studio_room.css', import.meta.url).href; document.head.append(css);
    }
    const dialog = el('dialog', 'fv-lora-room');
    dialog.setAttribute('aria-label', t('LoRA Studio', 'LoRA 工作室'));
    const header = el('header', 'fv-lora-room-bar');
    const back = el('button', 'fv-quiet fv-lora-room-back', t('← Back', '← 返回')); back.type = 'button';
    back.title = t('Back to Eclipse (training carries on)', '返回 Eclipse（训练会继续）');
    const title = el('strong', null, t('LoRA Studio', 'LoRA 工作室'));
    const note = el('span', 'fv-lora-room-note', t('Make a trained look for a character, prop or scene', '为人物、道具或场景训练专属外观'));
    const tab = el('a', 'fv-quiet fv-lora-room-tab', t('Open in its own tab', '在新标签页打开'));
    tab.target = '_blank'; tab.rel = 'noopener';
    header.append(back, title, note, tab);
    const frame = el('iframe', 'fv-lora-room-frame');
    frame.title = t('LoRA Studio', 'LoRA 工作室');
    frame.src = studioPath(query);
    tab.onclick = () => { tab.href = String(frame.contentWindow?.location?.href || '/freevideo/lora-studio/').replace(/([?&])embedded=1&?/, '$1').replace(/[?&]$/, ''); };
    dialog.append(header, frame);
    document.body.append(dialog);
    let done;
    const closed = new Promise(resolve => { done = resolve; });
    back.onclick = () => dialog.close();
    dialog.addEventListener('close', () => { dialog.remove(); open = null; window.dispatchEvent(new CustomEvent('freevideo-cast-changed')); done(); });
    dialog.showModal();
    open = {dialog, frame, closed};
    return closed;
}
