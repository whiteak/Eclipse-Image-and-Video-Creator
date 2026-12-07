// The characters shelf of the library room: characters, scenes and props side by side, grouped by kind, and the chosen
// one large on the right with its pictures, its voice and what can be done with it. The data and the edit dialog are
// the cast library's (cast_library.js); this file only lays them out in the room.
import { createCastLibrary } from './cast_library.js';
import { pageLanguage } from './i18n.js';
import { agentInterfaceState } from './agent_connect.js';
import { agentSend, agentPost, agentGet } from './agent_session.js';
import { uploadMedia } from './media_upload.js';
import { issueButton } from './issue_button.js';
import { createPlayBar } from './fv_player.js';
import { userMessage } from './user_message.js';
import { copyText } from './clipboard_text.js';

const css = document.createElement('link'); css.rel = 'stylesheet'; css.href = new URL('./cast_room.css', import.meta.url).href; document.head.append(css);
const el = (tag, text, cls) => { const e = document.createElement(tag); if (text != null) e.textContent = text; if (cls) e.className = cls; return e; };
const button = (text, action, cls = '') => { const b = el('button', text, cls); b.type = 'button'; b.onclick = action; return b; };
const tip = (element, name, use = '', key = '') => { element.dataset.fvTipName = name; if (use) element.dataset.fvTipUse = use; if (key) element.dataset.fvTipKey = key; return element; };
const LINE = {
    grid: '<rect x="2.5" y="2.5" width="4.5" height="4.5" rx="1"/><rect x="9" y="2.5" width="4.5" height="4.5" rx="1"/><rect x="2.5" y="9" width="4.5" height="4.5" rx="1"/><rect x="9" y="9" width="4.5" height="4.5" rx="1"/>',
    person: '<circle cx="8" cy="5.5" r="2.5"/><path d="M3 13.5a5 5 0 0 1 10 0"/>',
    scene: '<path d="m1.5 13 4-6 3 4 2-2.5 4 4.5Z"/><circle cx="11.5" cy="4.5" r="1.3"/>',
    prop: '<path d="M8 1.5 14 5v6l-6 3.5L2 11V5Z"/><path d="M2 5l6 3.5L14 5M8 8.5v6"/>',
    voice: '<path d="M8 2.5v11M5 5.5v5M11 5.5v5M2.5 7v2M13.5 7v2"/>',
    search: '<circle cx="7" cy="7" r="4.5"/><path d="m10.5 10.5 3 3"/>',
    plus: '<path d="M8 3v10M3 8h10"/>', sort: '<path d="M5 2.5v11m0 0-2.5-2.5M5 13.5 7.5 11M11 13.5v-11m0 0L8.5 5M11 2.5 13.5 5"/>',
    at: '<circle cx="8" cy="8" r="2.5"/><path d="M10.5 8v1a2 2 0 0 0 4 0V8a6.5 6.5 0 1 0-2.5 5.1"/>',
    edit: '<path d="m10.5 2.5 3 3-8 8h-3v-3Z"/>', trash: '<path d="M3 4.5h10M6.5 4.5V3h3v1.5M4.5 4.5l.6 8.1a1 1 0 0 0 1 .9h3.8a1 1 0 0 0 1-.9l.6-8.1M7 7v4M9 7v4"/>',
    left: '<path d="m10 3-5 5 5 5"/>', check: '<path d="m3.5 8.5 3 3 6-7"/>',
};
const line = name => {
    const span = el('span', null, 'fv-icon fv-lib-icon'); span.setAttribute('aria-hidden', 'true');
    span.innerHTML = `<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round">${LINE[name]}</svg>`;
    return span;
};
const KINDS = ['character', 'setting', 'prop'];
const fileOf = media => typeof media === 'string' ? media : media?.file || '';

export function createCastRoom({api, t, viewURL: outputURL}) {
    const inputURL = (file, type = 'input') => {
        const split = file.lastIndexOf('/');
        return api.apiURL('/view?' + new URLSearchParams({filename: file.slice(split + 1), subfolder: split < 0 ? '' : file.slice(0, split), type}));
    };
    void outputURL;
    const uploadOne = (file, onProgress = null) => uploadMedia(api, file, {onProgress});
    const libraries = Object.fromEntries(KINDS.map(kind => [kind, createCastLibrary({api, text: t, viewURL: inputURL, uploadOne, kind})]));
    const NAMES = {character: t('Characters', '人物'), setting: t('Scenes', '场景'), prop: t('Props', '道具')};
    const ONE = {character: t('Character', '人物'), setting: t('Scene', '场景'), prop: t('Prop', '道具')};
    const element = el('div', null, 'fv-library-body fv-cast-room'); element.hidden = true;
    let place = 'all', query = '', sort = 'new', selected = null, card = null, view = 0, state = 'loading', disposed = false;

    // Places
    const side = el('nav', null, 'fv-library-side'); side.setAttribute('aria-label', t('Characters', '角色'));
    const places = el('div', null, 'fv-library-side-group'); places.append(el('div', t('Show', '显示'), 'fv-library-side-label'));
    const placeButton = (key, name, glyph, use) => {
        const item = button('', () => { place = key; render(); }, 'fv-library-place'); item.dataset.place = key;
        item.append(line(glyph), el('span', name, 'fv-library-place-name'), el('span', '', 'fv-library-count'));
        item.setAttribute('aria-label', name); tip(item, name, use); places.append(item); return item;
    };
    placeButton('all', t('All', '全部'), 'grid', t('Every character, scene and prop', '全部角色、场景和道具'));
    placeButton('character', NAMES.character, 'person', t('People to keep the same across shots', '在多个镜头里保持一致的人物'));
    placeButton('setting', NAMES.setting, 'scene', t('Places to reuse', '可重复使用的场景'));
    placeButton('prop', NAMES.prop, 'prop', t('Objects to reuse', '可重复使用的道具'));
    const voices = el('div', null, 'fv-library-side-group'); voices.append(el('div', t('Voice', '声音'), 'fv-library-side-label'));
    const voicePlace = button('', () => { place = 'voice'; render(); }, 'fv-library-place'); voicePlace.dataset.place = 'voice';
    voicePlace.append(line('voice'), el('span', t('With a voice', '有声音的角色'), 'fv-library-place-name'), el('span', '', 'fv-library-count'));
    tip(voicePlace, t('With a voice', '有声音的角色'), t('Characters that keep their own voice', '带有专属声音的人物'));
    voices.append(voicePlace);
    side.append(places, voices);

    // Shelf
    const collection = el('section', null, 'fv-library-collection fv-cast-collection'); collection.setAttribute('aria-label', t('Characters', '角色'));
    const toolbar = el('div', null, 'fv-library-toolbar');
    const searchBox = el('label', null, 'fv-library-search');
    const search = el('input'); search.type = 'search'; search.placeholder = t('Search names', '搜索名称'); search.setAttribute('aria-label', t('Search characters', '搜索角色'));
    tip(search, t('Search', '搜索'), t('Find a character, scene or prop by name', '按名称查找角色、场景或道具'), '/');
    search.oninput = () => { query = search.value.trim().toLowerCase(); render(); };
    search.onkeydown = event => { if (event.key === 'Escape' && search.value) { event.preventDefault(); event.stopPropagation(); search.value = ''; search.oninput(); } };
    searchBox.append(line('search'), search);
    const create = button('', () => { const kind = KINDS.includes(place) ? place : 'character'; libraries[kind].openNew(); }, 'fv-library-tool fv-cast-new');
    create.append(line('plus'), el('span', t('New', '新建'), 'fv-library-tool-label'));
    tip(create, t('New', '新建'), t('Add a character, scene or prop from images', '用图片新建角色、场景或道具'));
    const sortButton = button('', () => { sort = sort === 'new' ? 'name' : 'new'; syncSort(); render(); }, 'fv-library-tool fv-cast-sort');
    sortButton.append(line('sort'), el('span', '', 'fv-library-tool-label'));
    const syncSort = () => {
        sortButton.lastElementChild.textContent = sort === 'new' ? t('Newest first', '最新在前') : t('By name', '按名称');
        tip(sortButton, t('Sort', '排序'), sort === 'new' ? t('Switch to sorting by name', '改为按名称排列') : t('Switch to newest first', '改为最新在前'));
    };
    syncSort();
    toolbar.append(searchBox, create, sortButton);
    const shelf = el('div', null, 'fv-cast-shelf');
    const message = el('div', null, 'fv-library-message'); message.setAttribute('role', 'status');
    collection.append(toolbar, shelf, message);

    // Detail
    const detail = el('section', null, 'fv-library-detail fv-cast-detail'); detail.dataset.empty = 'true';
    const back = button('', () => { element.dataset.detail = 'false'; }, 'fv-quiet fv-library-all'); back.append(line('left'), el('span', t('All characters', '全部角色')));
    tip(back, t('All characters', '全部角色'), t('Back to the shelf', '回到角色列表'), 'Esc');
    const frame = el('div', null, 'fv-cast-frame sgf-avoid');
    const viewsRow = el('div', null, 'fv-cast-views-row');
    const title = el('div', null, 'fv-cast-title');
    const nameLine = el('strong'), metaLine = el('span'); title.append(nameLine, metaLine);
    const actions = el('div', null, 'fv-actions fv-cast-actions');
    const use = button('', () => copyMention(), 'fv-action fv-action-primary'); use.append(line('at'), el('span'));
    const edit = button('', () => card && libraries[card.kind]?.openEdit(card.id), 'fv-action fv-action-secondary'); edit.append(line('edit'), el('span', t('Edit', '编辑')));
    tip(edit, t('Edit', '编辑'), t('Change the name or images', '修改名字或图片'));
    let arm = 0;
    const remove = button('', () => removeCard(), 'fv-action fv-action-secondary fv-cast-remove-card'); remove.append(line('trash'), el('span', t('Delete', '删除')));
    tip(remove, t('Delete', '删除'), t('Delete it from the library', '从角色库里删除'));
    actions.append(use, edit, remove);
    const hint = el('p', null, 'fv-cast-hint');
    const voiceBox = el('div', null, 'fv-cast-voice');
    const loraBox = el('div', null, 'fv-cast-voice fv-cast-lora');
    const notice = el('p', null, 'fv-library-message fv-library-notice'); notice.setAttribute('role', 'status');
    const emptyWords = el('span');
    const empty = el('div', null, 'fv-library-detail-empty'); empty.append(line('person'), emptyWords);
    detail.append(back, frame, viewsRow, title, actions, hint, voiceBox, loraBox, notice, empty);
    element.append(side, collection, detail);

    const all = () => KINDS.flatMap(kind => libraries[kind].list().map(row => ({...row, kind: row.kind || kind})));
    const matchesPlace = row => place === 'all' || place === row.kind || (place === 'voice' && row.voice);
    function render() {
        if (disposed) return;
        const rows = all();
        for (const item of side.querySelectorAll('[data-place]')) {
            const key = item.dataset.place;
            item.setAttribute('aria-current', String(key === place ? 'page' : false));
            item.querySelector('.fv-library-count').textContent = String(rows.filter(row => key === 'all' || key === row.kind || (key === 'voice' && row.voice)).length || '');
        }
        voices.hidden = !rows.some(row => row.voice);
        shelf.replaceChildren();
        const shown = rows.filter(matchesPlace).filter(row => !query || String(row.name || '').toLowerCase().includes(query));
        const ordered = sort === 'name' ? [...shown].sort((a, b) => String(a.name).localeCompare(String(b.name), pageLanguage())) : shown;
        for (const kind of KINDS) {
            const group = ordered.filter(row => row.kind === kind);
            if (!group.length) continue;
            const heading = el('div', null, 'fv-library-day fv-cast-group'); heading.append(el('span', NAMES[kind], 'fv-library-day-name'), el('span', String(group.length), 'fv-library-day-count'));
            const tiles = el('div', null, 'fv-cast-tiles'); tiles.dataset.kind = kind;
            for (const row of group) tiles.append(tile(row));
            shelf.append(heading, tiles);
        }
        message.replaceChildren();
        collection.dataset.empty = String(!ordered.length);
        // With nothing on the shelf at all there is nothing to choose, so the side says where a new one appears.
        emptyWords.textContent = rows.length ? t('Choose one to see it here', '选一个角色，在这里查看') : t('Add one and it opens here', '添加后会在这里打开');
        if (state === 'off') message.textContent = t('The assistant features are turned off on this computer, so the character library is unavailable. Turn that setting back on and restart Eclipse to use it.', '这台电脑关闭了助手功能，角色库因此不可用。重新打开该设置并重启 Eclipse 后可以使用。');
        else if (state === 'error') { message.textContent = t('The character library could not be read. Try Refresh.', '角色库暂时无法读取，请点击刷新。'); message.append(issueButton(t, () => ({where: ['Character library', '角色库'], message: message.firstChild?.textContent || ''}))); }
        else if (state === 'loading' && !rows.length) message.textContent = t('Loading…', '正在读取…');
        else if (!ordered.length && query) message.textContent = t('No name matches this search.', '没有符合搜索的名称。');
        else if (!ordered.length) {
            // An empty shelf says what goes here and offers the ways to add one, the shelf's own kind first.
            const kinds = KINDS.includes(place) ? [place] : KINDS;
            const box = el('div', null, 'fv-cast-empty');
            box.append(el('strong', place === 'setting' ? t('No scenes yet', '还没有场景') : place === 'prop' ? t('No props yet', '还没有道具') : t('No characters yet', '还没有角色')),
                el('span', t('Add the people, places and objects that appear in your videos. Eclipse keeps their look the same in every shot; type @ and the name in a prompt to use one.',
                    '添加视频里出现的人物、地点和物品。Eclipse 会让它们在每个镜头里保持一致；在提示词里输入 @ 和名字即可使用。')));
            const row = el('div', null, 'fv-cast-empty-actions');
            const label = {character: t('Add a character', '添加角色'), setting: t('Add a scene', '添加场景'), prop: t('Add a prop', '添加道具')};
            const glyph = {character: 'person', setting: 'scene', prop: 'prop'};
            kinds.forEach((kind, at) => {
                const add = button('', () => libraries[kind].openNew(), at ? 'fv-action fv-action-secondary' : 'fv-action fv-action-primary');
                add.append(line(glyph[kind]), el('span', label[kind])); add.disabled = state === 'off';
                row.append(add);
            });
            box.append(row); message.append(box);
        }
        create.disabled = state === 'off';
        if (selected && !rows.some(row => row.id === selected)) clearDetail();
        else if (!selected && ordered.length && !matchMedia('(max-width: 1180px)').matches) choose(ordered[0], false);
        for (const node of shelf.querySelectorAll('.fv-cast-tile')) node.setAttribute('aria-pressed', String(node.dataset.id === selected));
    }
    function tile(row) {
        const node = button('', () => choose(row), 'fv-cast-tile'); node.dataset.id = row.id;
        const picture = el('div', null, 'fv-cast-picture');
        if (row.thumbnail?.file) { const image = el('img'); image.alt = ''; image.loading = 'lazy'; image.src = inputURL(row.thumbnail.file); image.onerror = () => { image.hidden = true; }; picture.append(image); }
        else picture.append(el('span', String(row.name || '?').slice(0, 1), 'fv-cast-initial'));
        if (row.voice) { const mark = el('span', null, 'fv-cast-voice-mark'); mark.append(line('voice')); picture.append(mark); }
        node.append(picture, el('span', row.name || ONE[row.kind]), el('small', ONE[row.kind]));
        node.setAttribute('aria-label', row.name || ONE[row.kind]);
        tip(node, row.name || ONE[row.kind], t('Show it on the right', '在右侧查看'));
        return node;
    }
    function clearDetail() { selected = null; card = null; detail.dataset.empty = 'true'; frame.replaceChildren(); viewsRow.replaceChildren(); voiceBox.replaceChildren(); loraBox.replaceChildren(); }
    async function choose(row, reveal = true) {
        selected = row.id; view = 0; detail.dataset.empty = 'false'; notice.textContent = ''; resetRemove();
        for (const node of shelf.querySelectorAll('.fv-cast-tile')) node.setAttribute('aria-pressed', String(node.dataset.id === selected));
        card = {...row, images: row.thumbnail ? [{media: row.thumbnail, label: 'front'}] : []};
        paint();
        if (reveal) element.dataset.detail = 'true';
        try {
            const full = await libraries[row.kind].get(row.id);
            if (disposed || selected !== row.id) return;
            card = {...full, kind: full.kind || row.kind}; paint();
        } catch (error) { if (selected === row.id) notice.textContent = userMessage(error, t, t('Could not open it. Try again.', '没能打开，请重试。')); }
    }
    function paint() {
        if (!card) return;
        const images = card.images || [];
        frame.dataset.kind = card.kind; frame.replaceChildren();
        const shown = images[view] || images[0];
        if (shown) { const image = el('img'); image.alt = ''; image.src = inputURL(fileOf(shown.media)); frame.append(image); }
        viewsRow.replaceChildren();
        if (images.length > 1) images.forEach((picture, index) => {
            const thumb = button('', () => { view = index; paint(); }, 'fv-cast-view-thumb'); thumb.setAttribute('aria-pressed', String(index === view));
            const image = el('img'); image.alt = ''; image.src = inputURL(fileOf(picture.media)); thumb.append(image);
            const label = picture.label === 'front' ? t('Front', '正面') : t('Image {number}', '图片 {number}', { number: index + 1 });
            thumb.setAttribute('aria-label', label); tip(thumb, label, t('Show this image large', '放大显示这张图片'));
            viewsRow.append(thumb);
        });
        nameLine.textContent = card.name || ONE[card.kind];
        metaLine.textContent = [ONE[card.kind], !images.length ? '' : images.length === 1 ? t('1 image', '1 张图') : t('{count} images', '{count} 张图', { count: images.length }),
            card.height_cm ? t('{cm} cm tall', '身高 {cm} 厘米', {cm: card.height_cm}) : ''].filter(Boolean).join(' · ');
        use.lastElementChild.textContent = t('Copy @{name}', '复制 @{name}', { name: card.name });
        tip(use, t('Copy mention', '复制引用'), t('Paste it in a prompt to use this one', '粘贴到提示词里即可引用'));
        hint.textContent = t('Type @{name} in a prompt to use it in a shot.', '在提示词中输入 @{name} 即可在镜头里使用。', { name: card.name });
        voiceBox.replaceChildren();
        if (card.voice?.clip?.file || card.voice?.clip?.url) {
            voiceBox.append(el('div', t('Voice', '声音'), 'fv-cast-voice-label'));
            const audio = el('audio'); audio.preload = 'none';
            audio.src = card.voice.clip.url ? api.apiURL(card.voice.clip.url) : inputURL(card.voice.clip.file);
            voiceBox.append(audio, createPlayBar(audio, t).bar);
        }
        voiceTools();
        void loraTools();
    }
    // The card's trained look (its LoRA from LoRA Studio): what it is, the outfit words @Name adds, and the way to train
    // one or a new version, so a character goes from pictures to a trained look without hunting for LoRA Studio.
    const studioURL = query => '/freevideo/lora-studio/?' + new URLSearchParams(query);
    const loraName = name => {
        const leaf = String(name || '').split(/[\\/]/).pop().replace(/\.safetensors$/i, '');
        const m = leaf.match(/^(.+?)_(?:step(\d+)|(\d{4,}))$/);
        return {base: m ? m[1] : leaf, step: m ? String(Number(m[2] || m[3])) : ''};
    };
    let loraTimer = 0, studioToken = '';
    // Outfit words are part of the card's LoRA recipe in LoRA Studio; its writes carry the studio's page token.
    async function saveOutfit(dataset, words) {
        const post = () => api.fetchApi('/freevideo/lora-studio/api/recipe', {method: 'POST', headers: {'Content-Type': 'application/json', 'X-FreeVideo-Lora': studioToken},
            body: JSON.stringify({dataset, prompt_suffix: String(words || '').trim()})});
        if (!studioToken) studioToken = (await (await api.fetchApi('/freevideo/lora-studio/api/info', {cache: 'no-store'})).json()).token || '';
        let response = await post();
        if (response.status === 403) { studioToken = (await (await api.fetchApi('/freevideo/lora-studio/api/info', {cache: 'no-store'})).json()).token || ''; response = await post(); }
        if (!response.ok) throw new Error(t('Could not save the outfit. Try again.', '没能保存服装，请重试。'));
        window.dispatchEvent(new CustomEvent('freevideo-cast-changed'));
    }
    async function loraTools() {
        clearTimeout(loraTimer); loraBox.replaceChildren();
        if (!card || !KINDS.includes(card.kind) || card.revision === undefined) return;
        const identity = card.id;
        let info = null;
        try { const response = await api.fetchApi('/freevideo/lora-studio/api/card?' + new URLSearchParams({cast_id: identity}), {cache: 'no-store'}); info = response.ok ? await response.json() : null; }
        catch { info = null; }
        if (disposed || selected !== identity) return;
        if (!info) return;   // LoRA Studio not available on this installation
        loraBox.replaceChildren(el('div', t('Trained look', '训练的外观'), 'fv-cast-voice-label'));
        // LoRA Studio opens over Eclipse; closing it shows the card's trained look as it is now.
        const open = (label, query, use, primary = false) => {
            const b = button(label, async () => {
                try { const {openLoraStudio} = await import('./lora_studio_room.js'); await openLoraStudio(t, query); }
                catch { window.open(studioURL(query), '_blank', 'noopener'); return; }
                if (selected === identity) void loraTools();
            }, primary ? 'fv-action fv-action-primary' : 'fv-action fv-action-secondary');
            tip(b, label, use); return b;
        };
        const row = el('div', null, 'fv-cast-voice-tools');
        if (info.training) {
            const minutes = info.training.eta_seconds ? Math.max(1, Math.round(info.training.eta_seconds / 60)) : 0;
            loraBox.append(el('p', info.training.step ? t('Training now: step {step} of {total}{left}.', '正在训练：第 {step} / {total} 步{left}。', {step: info.training.step, total: info.training.total,
                left: minutes ? t(', about {minutes} min left', '，约剩 {minutes} 分钟', {minutes}) : ''}) : t('Training is starting…', '正在开始训练…'), 'fv-cast-voice-none'));
            row.append(open(t('Watch in LoRA Studio', '在 LoRA 工作室查看'), {dataset: info.training.dataset}, t('Opens in a new tab', '在新标签页打开')));
            loraTimer = setTimeout(() => { if (selected === identity) void loraTools(); }, 30000);
        } else if (info.link?.lora) {
            const {base, step} = loraName(info.link.lora);
            const strength = Number(info.link.strength ?? 1);
            loraBox.append(el('p', [base, step ? t('step {step}', '第 {step} 步', {step}) : '', t('strength {value}', '强度 {value}', {value: strength.toFixed(2).replace(/0$/, '')})].filter(Boolean).join(' · '), 'fv-cast-voice-none'));
            loraBox.append(el('p', t('Typing @{name} brings this look into a shot: the face, build and outfit.', '输入 @{name} 会把这个外观带进镜头：脸、身材和服装。', {name: card.name}), 'fv-cast-hint'));
            // The outfit (and any look) words @Name adds to every shot: changed here, kept with the card's LoRA recipe.
            const words = el('details', null, 'fv-cast-lora-words');
            const field = el('textarea', null, 'fv-cast-lora-outfit'); field.rows = 4; field.maxLength = 600; field.value = info.link.prompt_suffix || '';
            field.placeholder = t('What they wear in every shot, for example: a black three-piece suit, black shirt and slim black tie', '每个镜头里的穿着，例如：黑色三件套西装、黑衬衫、细黑领带');
            field.setAttribute('aria-label', t('Outfit words', '服装描述'));
            const said = el('span', null, 'fv-cast-lora-said'); said.setAttribute('role', 'status');
            const keep = button(t('Save outfit', '保存服装'), async () => {
                keep.disabled = true; said.textContent = '';
                try { await saveOutfit(info.link.dataset, field.value); said.textContent = t('Saved. The next shot with @{name} uses it.', '已保存。下一个带 @{name} 的镜头会使用它。', {name: card.name}); }
                catch (error) { said.textContent = userMessage(error, t, t('Could not save. Try again.', '没能保存，请重试。')); }
                finally { keep.disabled = false; }
            }, 'fv-action fv-action-secondary');
            const summary = el('summary', info.link.prompt_suffix ? t('Outfit in every shot', '每个镜头的服装') : t('Outfit in every shot (none set)', '每个镜头的服装（未设置）'));
            const tools = el('div', null, 'fv-cast-voice-tools'); tools.append(keep, said);
            words.append(summary, field, tools);
            loraBox.append(words);
            row.append(open(t('Open in LoRA Studio', '在 LoRA 工作室打开'), {dataset: info.link.dataset}, t('Compare checkpoints, strength and outfit words (new tab)', '比较检查点、强度和服装描述（新标签页）')),
                open(t('Train a new version', '训练新版本'), {card: identity, new: '1'}, t('For a new outfit or a better set: starts from this card\'s pictures as they are now; this look stays until the new one is trained', '用于新服装或更好的素材：从这张卡片当前的图片开始；新版本训练好之前保留现在的外观')));
        } else {
            const set = info.sets?.[0];
            loraBox.append(el('p', set ? t('A training set is started ("{name}", {count} pictures) but no LoRA is trained yet.', '已开始训练素材（"{name}"，{count} 张图片），但还没有训练好的 LoRA。', {name: set.name, count: set.count})
                : t('No trained look yet. Training a LoRA from this card keeps the face and outfit steady in every shot of a film.', '还没有训练的外观。用这张卡片训练 LoRA，可以让影片每个镜头里的脸和服装保持一致。'), 'fv-cast-voice-none'));
            row.append(set ? open(t('Carry on in LoRA Studio', '在 LoRA 工作室继续'), {dataset: set.id}, t('Opens in a new tab', '在新标签页打开'), true)
                : open(t('Train a LoRA', '训练 LoRA'), {card: identity}, t('Opens LoRA Studio with this card\'s name, description and pictures already in (new tab). Training uses the graphics card for about half an hour.', '打开 LoRA 工作室，已填好这张卡片的名字、描述和图片（新标签页）。训练会占用显卡约半小时。'), true));
        }
        loraBox.append(row);
    }
    // A character's voice. A card with a voice clip keeps one voice in every shot of a film (the clip goes with the
    // pictures as the person's <Audio N>); without one the video model makes up a voice for each shot.
    // Make a voice films one short line of the character through the film pipeline (their LoRA and pictures, the
    // director keeps the take whose line is heard) and keeps that take's sound as the card's voice.
    const VOICE_FILM = 'fv-cast-voice-film:';
    const VOICE_WORDS = 'fv-cast-voice-words:';   // "How they sound", kept so a new voice starts from the same words
    const VOICE_LINE = "Hi, it's really good to see you. I've been looking forward to this all week, so let's make tonight one to remember.";
    const voiceStatus = el('p', null, 'fv-cast-voice-status'); voiceStatus.setAttribute('role', 'status');
    const voiceTimers = new Map();
    function voiceTools() {
        voiceStatus.textContent = ''; voiceStatus.dataset.state = '';
        if (!card || card.kind !== 'character' || card.revision === undefined) return;
        const has = !!(card.voice?.clip?.file || card.voice?.clip?.url);
        if (!has) voiceBox.append(el('p', t('No voice yet. Without one, a film can give this character a different voice in each shot.', '还没有声音。没有声音时，影片的每个镜头可能给这个人物不同的声音。'), 'fv-cast-voice-none'));
        const sound = el('input', null, 'fv-cast-voice-sound'); sound.type = 'text'; sound.maxLength = 200;
        try { sound.value = localStorage.getItem(VOICE_WORDS + card.id) || ''; } catch { /* not kept */ }
        sound.placeholder = t('How they sound, for example: deep, calm, unhurried', '声音特点，例如：低沉、平静、不急不慢');
        sound.setAttribute('aria-label', t('How they sound', '声音特点'));
        const row = el('div', null, 'fv-cast-voice-tools');
        const make = button(has ? t('Make a new voice', '重新生成声音') : t('Make a voice', '生成声音'), () => makeVoice(sound.value), 'fv-action fv-action-secondary');
        tip(make, make.textContent, has ? t('Films one short line with this character and replaces the voice with its sound (a few minutes on the graphics card)', '用这个人物拍一句台词，并用它的声音替换现有声音（显卡运行几分钟）')
            : t('Films one short line with this character and keeps its sound as the voice (a few minutes on the graphics card)', '用这个人物拍一句台词，把它的声音留作人物声音（显卡运行几分钟）'));
        const pick = el('input'); pick.type = 'file'; pick.accept = 'audio/*,video/*'; pick.hidden = true;
        pick.onchange = () => { const file = pick.files?.[0]; pick.value = ''; if (file) void useRecording(file); };
        const upload = button(t('Use a recording', '使用录音'), () => pick.click(), 'fv-action fv-action-secondary');
        tip(upload, t('Use a recording', '使用录音'), t('A sound or video file of this voice; the first 15 seconds are kept', '这个声音的音频或视频文件；保留前 15 秒'));
        row.append(make, upload, pick);
        voiceBox.append(sound, row, voiceStatus);
        let film = null;
        try { film = localStorage.getItem(VOICE_FILM + card.id); } catch { /* not kept */ }
        if (film) followVoice(card.id, film);
    }
    const sayVoice = (text, state = '') => { voiceStatus.textContent = text; voiceStatus.dataset.state = state; };
    async function setVoice(identity, media, seconds) {
        const full = await libraries.character.get(identity);
        const end = Math.max(2, Math.min(15, Number(seconds) || 15));
        const response = await agentSend(api, 'PATCH', '/freevideo/agent/cast/' + encodeURIComponent(identity), {revision: full.revision, voice: {media, start: 0, end}});
        if (!response.ok) {
            const data = await response.json().catch(() => null);
            throw new Error(data?.error?.message || t('Could not save the voice. Try again.', '没能保存声音，请重试。'));
        }
        window.dispatchEvent(new CustomEvent('freevideo-cast-changed'));
        await libraries.character.refresh();
        if (selected === identity) { const fresh = await libraries.character.get(identity); card = {...fresh, kind: 'character'}; paint(); }
    }
    async function useRecording(file) {
        const identity = card.id;
        sayVoice(t('Uploading…', '正在上传…'));
        try {
            const uploaded = await uploadOne(file);
            await setVoice(identity, uploaded.file, 15);
            if (selected === identity) sayVoice(t('Voice saved. Films keep this voice in every shot.', '声音已保存。影片的每个镜头都会使用这个声音。'), 'pass');
        } catch (error) { if (selected === identity) sayVoice(userMessage(error, t, t('Could not use that recording.', '没能使用这段录音。')), 'fail'); }
    }
    async function makeVoice(words) {
        const identity = card.id, name = card.name || t('This character', '这个人物');
        if (voiceTimers.has(identity)) { sayVoice(t('A voice is already being made for this character.', '已经在为这个人物生成声音。')); return; }
        words = String(words || '').trim();
        try { if (words) localStorage.setItem(VOICE_WORDS + identity, words); } catch { /* not kept */ }
        const how = [words || t('natural and warm', '自然、温暖'), t('neutral accent', '中性口音')].join(', ');
        const screenplay = {title: t('Voice for {name}', '{name} 的声音', {name}), aspect: '16:9', master: 'off',
            characters: {person: {name, card: identity, voice: how, card_voice: false}},
            shots: [{id: 'voice', framing: 'close-up', seconds: 8,
                action: t('{name} looks into the camera and speaks in an even, natural voice.', '{name} 看着镜头，用平稳自然的声音说话。', {name}),
                lines: [{who: 'person', line: VOICE_LINE, how: 'says it warmly and clearly'}]}]};
        sayVoice(t('Starting…', '正在开始…'));
        const response = await agentPost(api, '/freevideo/agent/drama/start', {screenplay, director: 'builtin'}).catch(() => null);
        const answer = response ? await response.json().catch(() => ({})) : {};
        if (!response?.ok || !answer.id) { if (selected === identity) sayVoice(answer.error?.message || t('Could not start. Try again.', '没能开始，请重试。'), 'fail'); return; }
        try { localStorage.setItem(VOICE_FILM + identity, answer.id); } catch { /* followed while open */ }
        followVoice(identity, answer.id);
    }
    // Followed per card and saved even while another card is open (a voice made then left on its own was never saved,
    // 6 Dec 2026); the status line only shows for the open card. Reopening the page picks the film up again.
    function followVoice(identity, film) {
        if (voiceTimers.has(identity)) return;
        voiceTimers.set(identity, 0);
        const say = (text, state) => { if (selected === identity) sayVoice(text, state); };
        const forget = () => { voiceTimers.delete(identity); try { localStorage.removeItem(VOICE_FILM + identity); } catch { /* nothing kept */ } };
        const tick = async () => {
            if (disposed) return;
            const response = await agentGet(api, `/freevideo/agent/v1/drama/${encodeURIComponent(film)}`).catch(() => null);
            if (disposed) return;
            if (response?.status === 404) { forget(); say(''); return; }
            const view = response?.ok ? await response.json().catch(() => null) : null;
            const output = (view?.outputs || []).at(-1);
            if (view?.status === 'finished' && output?.library_id) {
                forget(); say(t('Saving the voice…', '正在保存声音…'));
                try { await setVoice(identity, {library: output.library_id}, output.seconds); say(t('Voice made and saved. Play it above; make another if it is not right.', '声音已生成并保存。可在上方播放；不满意可以再生成一次。'), 'pass'); }
                catch (error) { say(userMessage(error, t, t('Could not save the voice.', '没能保存声音。')), 'fail'); }
                return;
            }
            if (['failed', 'cancelled'].includes(view?.status) || view?.error_en) {
                forget(); say(view.error_en || t('The voice take could not be made. Try again.', '没能生成声音，请重试。'), 'fail'); return;
            }
            say(view?.paused ? t('Paused', '已暂停') : t('Filming a short line to hear the voice… this takes a few minutes.', '正在拍一句台词来生成声音……需要几分钟。'));
            voiceTimers.set(identity, setTimeout(tick, 5000));
        };
        void tick();
    }
    async function copyMention() {
        if (!card) return;
        const text = '@' + card.name + ' ';
        const ok = await copyText(text);
        notice.textContent = ok ? t('Copied @{name}. Paste it in a prompt.', '已复制 @{name}，粘贴到提示词里使用。', { name: card.name }) : t('Could not copy. Type the name after @ in a prompt.', '没能复制。可在提示词中输入 @ 加名字。');
    }
    function resetRemove() { clearTimeout(arm); arm = 0; remove.classList.remove('fv-library-arming'); remove.lastElementChild.textContent = t('Delete', '删除'); }
    async function removeCard() {
        if (!card || card.revision === undefined) return;
        if (!arm) { remove.classList.add('fv-library-arming'); remove.lastElementChild.textContent = t('Confirm delete', '确认删除'); arm = setTimeout(resetRemove, 3000); return; }
        resetRemove(); remove.disabled = true;
        try {
            const response = await agentSend(api, 'DELETE', '/freevideo/agent/cast/' + encodeURIComponent(card.id), {}, {'If-Match': String(card.revision)});
            if (!response.ok) {
                const data = await response.json().catch(() => null);
                throw new Error(response.status === 409 ? t('Changed elsewhere. Refresh and try again.', '已在别处修改，请刷新后重试。') : data?.error?.message || t('Could not delete. Try again.', '没能删除，请重试。'));
            }
            window.dispatchEvent(new CustomEvent('freevideo-cast-changed'));
            clearDetail(); await refresh();
        } catch (error) {
            notice.textContent = userMessage(error, t, t('Could not delete. Try again.', '没能删除，请重试。'));
            notice.append(issueButton(t, () => ({where: ['Character library', '角色库'], message: error.message})));
        } finally { remove.disabled = false; }
    }
    const offs = KINDS.map(kind => libraries[kind].subscribe(() => render()));
    async function refresh() {
        state = (await agentInterfaceState(api)) === 'off' ? 'off' : 'loading'; render();
        if (state === 'off') return;
        try { await Promise.all(KINDS.map(kind => libraries[kind].refresh())); state = 'ready'; }
        catch { state = 'error'; }
        render();
    }
    element.addEventListener('keydown', event => {
        if (event.key === '/' && !event.target.closest('input,textarea')) { event.preventDefault(); search.focus(); }
    });
    return {
        element, refresh,
        // Escape: back from the detail on a narrow window first.
        cancel() { if (element.dataset.detail === 'true' && matchMedia('(max-width: 1180px)').matches) { element.dataset.detail = 'false'; return true; } return false; },
        destroy() { disposed = true; clearTimeout(arm); clearTimeout(loraTimer); for (const timer of voiceTimers.values()) clearTimeout(timer); for (const off of offs) off(); for (const kind of KINDS) libraries[kind].destroy(); element.remove(); },
    };
}
