// Side menu and Home (new Eclipse look). A column of places at the left of every view (Home, Video, Pictures, Films,
// Cast, Edit, Autopilot, Settings) and a Home page that asks what to make, shows the cast and the latest creations.
// The menu lives inside the view dialog in front (a modal makes everything else inert) and moves with the view. Views
// are still switched by pressing their tab, which stays in the page but is not shown while the menu is.
// The Nodes view keeps ComfyUI's own layout: no menu there, its tabs show as before.
import {welcomeTiles} from './welcome.js';
import {agentGet} from './agent_session.js';
import {savedPrompt} from './result_reuse.js';
import {readablePrompt} from './prompt_text.js';
import {learnCastNames} from './cast_names.js';

const root = document.documentElement;
const shell = () => globalThis.FreeVideoShell;
const el = (tag, className, text) => { const node = document.createElement(tag); if (className) node.className = className; if (text != null) node.textContent = text; return node; };
const ICONS = {
    home: '<path d="M4 11l8-6 8 6v8a1 1 0 0 1-1 1h-4v-6h-6v6H5a1 1 0 0 1-1-1z"/>',
    video: '<rect x="3.5" y="5.5" width="17" height="13" rx="3"/><path d="M10.5 9.5v5l4.2-2.5z"/>',
    picture: '<rect x="3.5" y="4.5" width="17" height="15" rx="3"/><path d="M3.8 15.5l4.2-4 3.4 3 2.6-2.3 6.2 5.3"/><circle cx="15.5" cy="9" r="1.5"/>',
    film: '<rect x="3.5" y="4.5" width="17" height="15" rx="2"/><path d="M7.5 4.5v15M16.5 4.5v15M3.5 9.5h4M3.5 14.5h4M16.5 9.5h4M16.5 14.5h4"/>',
    cast: '<circle cx="9" cy="9" r="3.5"/><path d="M3 19c.8-3.2 3.2-5 6-5s5.2 1.8 6 5"/><circle cx="17" cy="8" r="2.5"/><path d="M16 13.2c2.4.2 4.2 1.8 5 4.3"/>',
    sound: '<path d="M4 10v4M8 6v12M12 3v18M16 7v10M20 10v4"/>',
    lora: '<path d="M12 3l2.6 5.3 5.9.9-4.3 4.1 1 5.8L12 16.4 6.8 19.1l1-5.8L3.5 9.2l5.9-.9z"/>',
    library: '<rect x="4" y="4" width="7" height="7" rx="1.5"/><rect x="13" y="4" width="7" height="7" rx="1.5"/><rect x="4" y="13" width="7" height="7" rx="1.5"/><rect x="13" y="13" width="7" height="7" rx="1.5"/>',
    edit: '<path d="M4 7h16M4 12h10M4 17h13"/><circle cx="18" cy="12" r="2"/>',
    autopilot: '<path d="M12 3l1.8 4.7 4.7 1.8-4.7 1.8L12 16l-1.8-4.7-4.7-1.8 4.7-1.8z"/>',
    settings: '<circle cx="12" cy="12" r="3"/><path d="M12 3v3M12 18v3M3 12h3M18 12h3M5.6 5.6l2.1 2.1M16.3 16.3l2.1 2.1M5.6 18.4l2.1-2.1M16.3 7.7l2.1-2.1"/>',
};
const until = async (test, ms) => {
    for (const end = Date.now() + ms; ; await new Promise(resolve => setTimeout(resolve, 80))) {
        const hit = test(); if (hit || Date.now() > end) return hit || null;
    }
};
const svg = name => { const node = document.createElementNS('http://www.w3.org/2000/svg', 'svg'); node.setAttribute('viewBox', '0 0 24 24'); node.setAttribute('aria-hidden', 'true'); node.innerHTML = ICONS[name]; return node; };
// Which menu entry a view lights.
const VIEW_ITEM = {studio: 'video', image: 'picture', editor: 'edit', autopilot: 'autopilot'};

export function greeting(t, hour = new Date().getHours()) {
    return hour < 5 ? t('Working late', '夜深了') : hour < 12 ? t('Good morning', '早上好') : hour < 18 ? t('Good afternoon', '下午好') : t('Good evening', '晚上好');
}

// The menu entries, in order; `can` leaves out what this installation cannot do.
export function railItems(t, can = {}) {
    return [
        {id: 'home', name: t('Home', '首页')},
        {id: 'video', name: t('Video', '视频'), view: 'studio'},
        {id: 'picture', name: t('Pictures', '图片'), view: 'image'},
        can.video !== false && {id: 'film', name: t('Films', '影片')},
        {id: 'cast', name: t('Cast', '角色')},
        // Training a character's (or prop's, or scene's) trained look, right under the cast it is for.
        can.video !== false && {id: 'lora', name: t('LoRA Studio', 'LoRA 工作室')},
        // Sound effects, music and the sound library in one room.
        {id: 'sound', name: t('Sound Studio', '声音工作室')},
        {id: 'edit', name: t('Edit', '剪辑'), view: 'editor'},
        {id: 'library', name: t('Creations', '作品')},
        can.autopilot && {id: 'autopilot', name: t('Autopilot', '全自动'), view: 'autopilot'},
        {gap: true},
        {id: 'settings', name: t('Settings', '设置')},
    ].filter(Boolean);
}

// api: ComfyUI's api. actions: {video, film, cast, autopilot, tour, settings, open(row)} from Create.
// One menu per page: a second call (Create opened again) hands it that Create's actions and returns the same menu.
// Returns {home(show = true), sync(), setActions(actions), dispose()}.
let installed = null;
export function installRail(options) {
    if (installed) { installed.setActions(options.actions || {}); return installed; }
    installed = makeRail(options);
    return installed;
}
function makeRail({api, t, can = {}, actions = {}}) {
    if (!document.querySelector('link[data-fv-rail]')) {
        const css = el('link'); css.rel = 'stylesheet'; css.dataset.fvRail = ''; css.href = new URL('./rail.css', import.meta.url).href; document.head.append(css);
    }
    const narrow = matchMedia('(max-width: 640px)');
    const nav = el('nav', 'fv-rail'); nav.setAttribute('aria-label', 'Eclipse');
    const mark = el('button', 'fv-rail-mark'); mark.type = 'button'; mark.setAttribute('aria-label', t('Home', '首页'));
    nav.append(mark);
    const buttons = new Map();
    for (const item of railItems(t, can)) {
        if (item.gap) { nav.append(el('span', 'fv-rail-gap')); continue; }
        const b = el('button', 'fv-rail-item'); b.type = 'button'; b.dataset.item = item.id;
        b.append(svg(item.id), el('span', null, item.name));
        b.onclick = () => pick(item);
        buttons.set(item.id, b); nav.append(b);
    }
    mark.onclick = () => { autoShown = true; showHome(true); };
    // The command palette (palette.js) asks for Home, Films or Cast by name; the rail does it as its own buttons do.
    addEventListener('eclipse-rail', event => { autoShown = true; const id = event.detail?.id; if (id === 'home') showHome(true); else if (id) void run(id); });

    // ---------- Home ----------
    const home = el('section', 'fv-home'); home.hidden = true; home.setAttribute('aria-label', t('Home', '首页')); home.tabIndex = -1;
    const inner = el('div', 'fv-home-in');
    const head = el('header', 'fv-home-head');
    const words = el('div');
    const hello = el('p', 'fv-home-hello');
    words.append(hello, el('h1', null, t('What would you like to make?', '想做点什么？')));
    const status = el('button', 'fv-home-status'); status.type = 'button'; status.hidden = true; status.setAttribute('role', 'status');
    head.append(words, status);

    // The box: say what to make, pick a video or a picture, and Make it starts it in that view.
    const MODE_KEY = 'eclipse.home.mode';
    const modes = [can.video !== false && {id: 'video', name: t('Video', '视频')}, {id: 'picture', name: t('Picture', '图片')}, can.video !== false && {id: 'film', name: t('Film', '影片')}].filter(Boolean);
    let mode = (() => { try { return localStorage.getItem(MODE_KEY); } catch { return null; } })();
    if (!modes.some(row => row.id === mode)) mode = modes[0].id;
    const make = el('form', 'fv-home-make'); make.setAttribute('aria-label', t('Describe what to make', '描述要做的内容'));
    const ask = el('textarea', 'fv-home-ask'); ask.rows = 3; ask.maxLength = 2000;
    ask.setAttribute('aria-label', t('What should it show?', '画面里有什么？'));
    const placeholders = {
        video: t('Describe a video… e.g. A lighthouse at dusk, waves breaking on the rocks, the camera slowly pushes in', '描述一段视频…… 例如：黄昏的灯塔，海浪拍打礁石，镜头缓缓推近'),
        picture: t('Describe a picture… e.g. A cosy reading corner by a rainy window, warm lamp light, photo', '描述一张图片…… 例如：雨天窗边的阅读角，暖色台灯，照片质感'),
        film: t('Tell your story… e.g. Two old friends meet by chance at a train station and decide to take the next train together', '讲讲你的故事…… 例如：两个老朋友在火车站偶遇，决定一起坐下一班车'),
    };
    const makeBar = el('div', 'fv-home-makebar');
    const modeGroup = el('div', 'fv-home-modes'); modeGroup.setAttribute('role', 'radiogroup'); modeGroup.setAttribute('aria-label', t('Make a', '要做'));
    const modeButtons = modes.map(row => {
        const b = el('button'); b.type = 'button'; b.dataset.mode = row.id; b.setAttribute('role', 'radio');
        b.append(svg(row.id), el('span', null, row.name));
        b.onclick = () => setMode(row.id, true);
        modeGroup.append(b); return b;
    });
    modeGroup.addEventListener('keydown', event => {
        if (!['ArrowLeft', 'ArrowRight'].includes(event.key) || modes.length < 2) return;
        event.preventDefault();
        const at = modes.findIndex(row => row.id === mode), next = modes[(at + (event.key === 'ArrowRight' ? 1 : modes.length - 1)) % modes.length];
        setMode(next.id, true); modeButtons.find(b => b.dataset.mode === next.id)?.focus();
    });
    const keyHint = el('small', 'fv-home-keyhint', t('Enter to make · Shift+Enter for a new line', 'Enter 开始 · Shift+Enter 换行'));
    const makeGo = el('button', 'fv-home-go'); makeGo.type = 'submit';
    const makeLabel = el('span');
    makeGo.append(makeLabel, el('span', 'fv-home-go-arrow', '→'));
    makeBar.append(modeGroup, el('span', 'fv-home-grow'), keyHint, makeGo);
    make.append(ask, makeBar);
    function setMode(id, remember = false) {
        mode = id;
        for (const b of modeButtons) b.setAttribute('aria-checked', String(b.dataset.mode === id));
        for (const b of modeButtons) b.tabIndex = b.dataset.mode === id ? 0 : -1;
        ask.placeholder = placeholders[id];
        makeLabel.textContent = id === 'picture' ? t('Make the picture', '生成图片') : id === 'film' ? t('Write the film', '写成影片') : t('Make the video', '生成视频');
        if (remember) { try { localStorage.setItem(MODE_KEY, id); } catch { /* Not kept: the default next time. */ } }
    }
    setMode(mode);
    const syncGo = () => { make.dataset.empty = String(!ask.value.trim()); };
    ask.addEventListener('input', syncGo); syncGo();
    ask.addEventListener('keydown', event => {
        if (event.key !== 'Enter' || event.shiftKey || event.isComposing) return;
        event.preventDefault(); make.requestSubmit();
    });
    make.addEventListener('submit', event => {
        event.preventDefault();
        const text = ask.value.trim();
        if (!text) { ask.focus(); return; }
        ask.value = ''; syncGo();
        void makeFrom(text, mode);
    });

    const tiles = el('div', 'fv-home-tiles'); tiles.setAttribute('aria-label', t('Start something', '开始创作')); tiles.setAttribute('role', 'group');
    const TILE_ICON = {video: 'video', film: 'film', picture: 'picture', cast: 'cast', autopilot: 'autopilot'};
    for (const tile of welcomeTiles(t, can)) {
        const b = el('button'); b.type = 'button'; b.dataset.tile = tile.id;
        b.append(svg(TILE_ICON[tile.id]), el('b', null, tile.name), el('span', null, tile.use));
        b.onclick = () => run(tile.id);
        tiles.append(b);
    }
    const section = (title, linkText, onLink) => {
        const box = el('section', 'fv-home-sec'); box.hidden = true;
        const top = el('div', 'fv-home-sechead'); top.append(el('h2', null, title));
        if (linkText) { const link = el('button', 'fv-home-link', linkText); link.type = 'button'; link.onclick = onLink; top.append(link); }
        box.append(top); return box;
    };
    const castBox = section(t('Your cast', '你的角色'), t('Manage cast', '管理角色'), () => run('cast'));
    const castRow = el('div', 'fv-home-cast'); castBox.append(castRow);
    const recentBox = section(t('Pick up where you left off', '继续上次的创作'), t('All creations', '全部作品'), async () => { showHome(false); (await import('./library.js')).openLibrary(t, {tab: 'works'}); });
    const recentGrid = el('div', 'fv-home-recent'); recentBox.append(recentGrid);
    const foot = el('div', 'fv-home-foot');
    const tour = el('button', 'fv-home-link', t('Show me around', '带我看看')); tour.type = 'button'; tour.onclick = () => run('tour');
    foot.append(tour);
    const startHead = el('h2', 'fv-home-or', t('Or start from', '或者从这里开始'));
    inner.append(head, make, recentBox, startHead, tiles, castBox, foot); home.append(inner);
    // Escape leaves Home for the view under it (not the view itself, which a modal's Escape would close).
    home.addEventListener('keydown', event => { if (event.key === 'Escape') { event.preventDefault(); event.stopPropagation(); showHome(false); } });
    home.addEventListener('cancel', event => event.preventDefault());

    async function fillCast() {
        const cards = await agentGet(api, '/freevideo/agent/cast?kind=character&limit=12').then(r => r.ok ? r.json() : null).then(d => d?.cards || []).catch(() => []);
        castRow.replaceChildren();
        for (const card of cards.slice(0, 8)) {
            const b = el('button'); b.type = 'button';
            const face = el('i', null, (card.name || '?').trim().charAt(0).toUpperCase());
            // The card's face (or front) picture when it has one; the first letter stays if it cannot be shown.
            const file = card.thumbnail?.file;
            if (typeof file === 'string' && file) {
                const at = file.lastIndexOf('/'), img = el('img'); img.alt = ''; img.loading = 'lazy'; img.decoding = 'async';
                img.onload = () => { face.replaceChildren(img); };
                img.src = api.apiURL('/view?' + new URLSearchParams({filename: file.slice(at + 1), subfolder: at < 0 ? '' : file.slice(0, at), type: 'input'}));
            }
            b.append(face, el('span', null, card.name || t('Character', '角色')));
            b.onclick = () => run('cast');
            castRow.append(b);
        }
        const add = el('button', 'fv-home-add', t('+ Add a character', '+ 添加角色')); add.type = 'button'; add.onclick = () => run('cast');
        castRow.append(add);
        castBox.hidden = false;
    }
    async function fillRecent() {
        const {libraryPage, videoThumbnailURL, videoTimestamp} = await import('./library.js');
        const items = await libraryPage(t, {limit: 12}).then(d => d.items || []).catch(() => []);
        const rows = items.filter(row => row.kind !== 'image' && row.video).slice(0, 4);
        recentGrid.replaceChildren();
        for (const row of rows) {
            const b = el('button'); b.type = 'button';
            const pic = el('span', 'fv-home-pic'); const img = el('img'); img.alt = ''; img.loading = 'lazy'; img.decoding = 'async';
            img.src = videoThumbnailURL(row); img.onerror = () => { img.hidden = true; }; pic.append(img);
            const name = el('b', null, t('Video', '视频'));
            b.append(pic, name, el('small', null, videoTimestamp(row, t)));
            // The work's name: the opening words of its prompt.
            Promise.all([savedPrompt(api, row), learnCastNames(api)]).then(([words]) => {
                const short = readablePrompt(String(words || '').split(/[.\n]/)[0]);
                if (short) { name.textContent = short.length > 60 ? short.slice(0, 58) + '…' : short; b.title = words; }
            }).catch(() => {});
            b.onclick = () => { showHome(false); actions.open?.(row); };
            recentGrid.append(b);
        }
        recentBox.hidden = !rows.length;
    }
    async function fillStatus() {
        const queue = await api.fetchApi('/queue').then(r => r.ok ? r.json() : null).catch(() => null);
        const running = queue?.queue_running?.length || 0, waiting = queue?.queue_pending?.length || 0;
        status.hidden = !running && !waiting;
        status.textContent = waiting ? t('Making a video · {n} waiting', '正在生成 · {n} 个排队', {n: waiting}) : t('Making a video · see progress', '正在生成 · 查看进度');
        status.onclick = () => { showHome(false); go('studio'); };
        // A film started from the film page and not yet seen through (film_paste.js remembers it): how it is going,
        // and a press opens the film page, where its progress or Open the film is.
        let film = null; try { film = localStorage.getItem('eclipse.film.following'); } catch { /* none kept */ }
        if (!film) return;
        const view = await agentGet(api, `/freevideo/agent/v1/drama/${encodeURIComponent(film)}`).then(r => r.ok ? r.json() : null).catch(() => null);
        if (!view || !homeOpen) return;
        const fraction = Math.round(Math.max(0, Math.min(1, view.progress?.fraction || 0)) * 100);
        status.textContent = view.status === 'finished' ? t('Your film is ready · open it', '影片完成了 · 打开')
            : ['failed', 'cancelled'].includes(view.status) || view.error_en || view.stalled ? t('Your film stopped · see why', '影片停下了 · 查看原因')
            : t(`Making your film · ${fraction}%`, `正在拍摄影片 · ${fraction}%`);
        status.hidden = false;
        status.onclick = () => run('film');
    }

    // ---------- placing ----------
    let homeOpen = false, current = null, disposed = false, autoShown = false;
    function host() {
        const view = shell()?.view?.();
        if (!view || view === 'nodes' || narrow.matches) return null;
        return shell()?.viewDialog?.(view) || null;
    }
    // Settings is a room over the view (a modal): the menu goes into it while it is open, so it stays in place.
    const settingsRoom = () => [...document.querySelectorAll('dialog.fv-set[open]')].find(dialog => dialog.dataset.closing !== 'true') || null;
    async function leaveSettings() {
        const room = settingsRoom();
        if (!room) return;
        room.querySelector('.st-close')?.click();
        for (const end = Date.now() + 1500; room.open && Date.now() < end;) await new Promise(resolve => setTimeout(resolve, 40));
    }
    // The library room (Creations or Cast) closes when another place is picked, as its own Back would close it.
    async function leaveLibrary() {
        const room = document.querySelector('dialog.fv-library[open]:not([data-closing])');
        const back = room?.querySelector('.fv-library-back');
        if (!back) return;
        back.click();
        for (const end = Date.now() + 1500; room.open && Date.now() < end;) await new Promise(resolve => setTimeout(resolve, 40));
    }
    // The film page closes when another place is picked, as its own Close would close it.
    function leaveFilm() {
        for (const page of document.querySelectorAll('dialog.fv-film[open]')) page.close();
    }
    function sync() {
        if (disposed) return;
        const below = host(), room = below && settingsRoom();
        const place = room || below;
        if (!place) {
            nav.remove(); home.remove(); delete root.dataset.fvRail; root.removeAttribute('data-fv-home');
            return;
        }
        if (nav.parentNode !== place) place.append(nav);
        if (home.parentNode !== below) below.append(home);
        root.dataset.fvRail = '';
        root.toggleAttribute('data-fv-home', homeOpen);
        const view = shell()?.view?.();
        const castOpen = place.querySelector(':scope > dialog.fv-library[open][data-tab="cast"]') || document.querySelector('dialog.fv-library[open][data-tab="cast"]');
        const filmOpen = document.querySelector('dialog.fv-film[open]');
        const libraryOpen = document.querySelector('dialog.fv-library[open]:not([data-closing]):not([data-tab="cast"])');
        current = room ? 'settings' : homeOpen ? 'home' : filmOpen ? 'film' : castOpen ? 'cast' : libraryOpen ? 'library' : VIEW_ITEM[view] || null;
        for (const [id, b] of buttons) { if (id === current) b.setAttribute('aria-current', 'page'); else b.removeAttribute('aria-current'); }
    }
    function showHome(show = true) {
        homeOpen = Boolean(show) && Boolean(host());
        home.hidden = !homeOpen;
        if (homeOpen) {
            hello.textContent = greeting(t);
            void fillStatus(); void fillCast(); void fillRecent();
            requestAnimationFrame(() => (ask.isConnected ? ask : home).focus({preventScroll: true}));
        }
        sync();
        return homeOpen;
    }
    async function go(view) {
        if (shell()?.view?.() === view) return;
        try { await shell()?.go?.(view); } catch (error) { console.warn('Eclipse menu:', error); }
    }
    // Fills the view's prompt with the words and starts it (a picture through Images' own Generate button).
    async function makeFrom(text, kind) {
        showHome(false);
        // A film: the story goes into the chatbot instructions on the film page (a chatbot writes the script).
        if (kind === 'film') {
            try { return (await import('./film_paste.js')).openFilmPaste(t, {story: text}); }
            catch (error) { console.warn('Eclipse film:', error); return; }
        }
        if (kind === 'picture') {
            await go('image');
            const box = await until(() => shell()?.viewDialog?.('image')?.querySelector('textarea.fv-iv-prompt'), 5000);
            if (!box) return;
            box.value = text; box.dispatchEvent(new Event('input', {bubbles: true}));
            const start = await until(() => { const b = box.closest('dialog')?.querySelector('.fv-iv-go'); return b && !b.disabled && b.dataset.state === 'ready' ? b : null; }, 1500);
            if (start) start.click(); else box.focus();
            return;
        }
        await go('studio');
        if (!actions.write?.(text, {start: true})) actions.video?.();
    }
    async function run(id) {
        showHome(false);
        if (id === 'picture') return go('image');
        // Cast is its own place: the library room opened on the characters, scenes and props shelf.
        if (id === 'cast') {
            try { return (await import('./library.js')).openLibrary(t, {tab: 'cast', back: t('Back', '返回')}); }
            catch (error) { console.warn('Eclipse cast:', error); }
        }
        // LoRA Studio: its page over the view; the menu stays where it was.
        if (id === 'lora') {
            try { return (await import('./lora_studio_room.js')).openLoraStudio(t); }
            catch (error) { console.warn('Eclipse LoRA Studio:', error); return; }
        }
        if (id === 'sound') {
            try { return (await import('./sound_studio_room.js')).openSoundStudio(t); }
            catch (error) { console.warn('Eclipse Sound Studio:', error); return; }
        }
        // Creations: the library room on its works shelf.
        if (id === 'library') {
            try { return (await import('./library.js')).openLibrary(t, {tab: 'works'}); }
            catch (error) { console.warn('Eclipse creations:', error); }
        }
        if (['video', 'film', 'cast', 'tour'].includes(id)) await go('studio');
        await actions[id]?.();
    }
    async function pick(item) {
        // The user has gone somewhere: the welcome Home must not open over it when Eclipse finishes starting.
        autoShown = true;
        if (item.id === 'lora' || item.id === 'sound') return run(item.id);   // a room over whatever is open; nothing is left
        if (item.id === 'settings' && settingsRoom()) return;
        await leaveSettings();
        if (item.id !== 'library' && item.id !== 'cast') await leaveLibrary();
        if (item.id === 'film' && current === 'film') return;
        if (item.id !== 'film') leaveFilm();
        if (item.id === 'library' && current === 'library') return;
        // Home stays put when pressed again (like every other place); Esc or another place leaves it.
        if (item.id === 'home') return showHome(true);
        showHome(false);
        if (item.view) {
            if (item.id === 'video') return go('studio').then(() => actions.videoView?.());
            return go(item.view);
        }
        return run(item.id);
    }

    // A film started from the film page finishing (or stopping) while the user is elsewhere: one notice with a way back
    // to it. Checked every 30 s while a film is followed and its page is closed; each outcome is told once.
    const filmWatch = setInterval(async () => {
        if (disposed || document.hidden || document.querySelector('dialog.fv-film[open]')) return;
        let film = null, told = null;
        try { film = localStorage.getItem('eclipse.film.following'); told = localStorage.getItem('eclipse.film.told'); } catch { return; }
        if (!film) return;
        const view = await agentGet(api, `/freevideo/agent/v1/drama/${encodeURIComponent(film)}`).then(r => r.ok ? r.json() : null).catch(() => null);
        if (!view) return;
        const ready = view.status === 'finished' && !view.outputs?.at?.(-1)?.finishing;
        const stopped = ['failed', 'cancelled'].includes(view.status) || !!view.error_en || !!view.stalled;
        const outcome = ready ? 'ready' : stopped ? 'stopped' : '';
        if (!outcome || told === `${film}:${outcome}`) return;
        try { localStorage.setItem('eclipse.film.told', `${film}:${outcome}`); } catch { /* told this time only */ }
        const {toast} = await import('./notifications.js');
        toast(ready ? ['Your film is ready', '影片完成了'] : ['Your film has stopped and needs a look', '影片停下了，需要看一下'],
            {tone: ready ? 'ok' : 'fail', action: {label: ready ? ['Open', '打开'] : ['See why', '查看原因'], use: ['Open the film page', '打开影片页面'], run: () => run('film')}});
    }, 30000);
    const offView = shell()?.onView?.(() => sync()) || (() => {});
    // A view or room opening or closing, and the library room changing shelf (Cast lights while its shelf shows).
    const observer = new MutationObserver(records => { if (records.some(r => r.target.tagName === 'DIALOG')) sync(); });
    observer.observe(document.body, {subtree: true, attributes: true, attributeFilter: ['open', 'data-tab', 'data-closing']});
    narrow.addEventListener('change', sync);
    sync();
    return {
        home: showHome, sync,
        // Whether the menu is showing (not in Nodes, not on a phone-sized window).
        shown: () => Boolean(host()),
        // Home by itself, once per page load: true when it opened now.
        autoHome() { if (autoShown) return false; autoShown = true; return showHome(true); },
        setActions(next) { actions = next; },
        dispose() { installed = null; disposed = true; clearInterval(filmWatch); offView(); observer.disconnect(); narrow.removeEventListener('change', sync); nav.remove(); home.remove(); delete root.dataset.fvRail; },
    };
}
