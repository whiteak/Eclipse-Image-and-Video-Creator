// Sound Studio (fork addition): one room for a film's sound. Sound effects from words (MOSS-SoundEffect, set up with
// one click), music from words or a style (the editor's music model), and the library of every sound made here to
// play, download or delete. Voices stay on the cast cards; the room points there. freevideo_engine/sound_studio.py
// and editor_music.py do the work.
import { api } from '../../scripts/api.js';

const el = (tag, className, text) => { const node = document.createElement(tag); if (className) node.className = className; if (text != null) node.textContent = text; return node; };
const headers = {'Content-Type': 'application/json', 'X-FreeVideo-Library': '1'};
const post = (path, body) => api.fetchApi(path, {method: 'POST', headers, body: JSON.stringify(body)});
const FPS = 24;
let open = null;

/** Where a made sound plays from: ComfyUI's own file route, on its output folder. */
export function soundURL(id) {
    const cut = id.lastIndexOf('/');
    return '/view?' + new URLSearchParams({filename: id.slice(cut + 1), subfolder: id.slice(0, cut), type: 'output'});
}

/** The words for why a sound was not made. */
export function reasonText(t, reason) {
    const known = {
        not_set_up: t('Set up sound effects first.', '请先安装音效功能。'),
        busy: t('Too many sounds are waiting. Try again when one finishes.', '排队的声音太多，请稍后再试。'),
        gpu_busy: t('The graphics card stayed busy with a render. Try again when it finishes.', '显卡一直在渲染，请在渲染结束后再试。'),
        out_of_memory: t('The graphics card ran out of memory. Close other renders and try again.', '显存不足，请关闭其他渲染后再试。'),
        unsupported: t('Music is not available on this installation.', '此安装无法生成音乐。'),
        disk_space: t('The disk is full.', '磁盘已满。'),
    };
    return known[reason] || (reason ? t('It did not work: ', '未成功：') + reason : t('It did not work.', '未成功。'));
}

const PHASES = t => ({environment: t('Making its own Python…', '正在创建独立环境…'), packages: t('Installing its packages (a few minutes)…', '正在安装依赖（需几分钟）…'),
    model: t('Downloading the model (about 11 GB)…', '正在下载模型（约 11 GB）…')});

function effectsTab(t, refresh) {
    const box = el('section', 'fv-sound-tab');
    const setup = el('div', 'fv-sound-setup');
    const form = el('div', 'fv-sound-form');
    const words = el('textarea'); words.rows = 3; words.maxLength = 400;
    words.placeholder = t('Describe the sound: heavy rain on a tin roof with distant thunder', '描述声音：大雨打在铁皮屋顶上，远处有雷声');
    const seconds = el('input'); seconds.type = 'number'; seconds.min = 1; seconds.max = 30; seconds.value = 5;
    const label = el('label', null, t('Seconds ', '秒数 ')); label.append(seconds);
    const make = el('button', 'fv-primary', t('Make sound', '生成声音')); make.type = 'button';
    const stop = el('button', 'fv-quiet', t('Cancel', '取消')); stop.type = 'button'; stop.hidden = true;
    const status = el('p', 'fv-sound-status'); status.setAttribute('role', 'status');
    const player = el('audio'); player.controls = true; player.hidden = true;
    const buttons = el('div', 'fv-sound-row'); buttons.append(make, stop);
    form.append(words, label, buttons, status, player);
    box.append(setup, form);
    let timer = null, alive = true;

    async function readSetup() {
        const found = await api.fetchApi('/freevideo/sound-studio/effects').then(r => r.json()).catch(() => null);
        if (!alive) return;
        const state = found?.setup || {};
        setup.replaceChildren();
        form.hidden = !state.ready;
        if (state.ready) return;
        const running = PHASES(t)[state.phase];
        setup.append(el('p', null, t('Sound effects use MOSS-SoundEffect, a free model cleared for videos you sell. Setting it up downloads about 14 GB once.',
            '音效使用 MOSS-SoundEffect，可用于商用视频的免费模型。首次安装需下载约 14 GB。')));
        if (running) { setup.append(el('p', 'fv-sound-status', running)); timer = setTimeout(readSetup, 4000); return; }
        if (state.phase === 'failed') setup.append(el('p', 'fv-sound-error', t('Set up did not finish: ', '安装未完成：') + (state.error || '')));
        const go = el('button', 'fv-primary', t('Set up sound effects', '安装音效功能')); go.type = 'button';
        go.onclick = async () => { go.disabled = true; await post('/freevideo/sound-studio/setup', {}).catch(() => null); readSetup(); };
        setup.append(go);
    }

    async function follow(id) {
        const found = await api.fetchApi('/freevideo/sound-studio/effects?id=' + encodeURIComponent(id)).then(r => r.json()).catch(() => null);
        if (!alive) return;
        const job = found?.job;
        stop.hidden = !job || !['queued', 'running'].includes(job.state);
        stop.onclick = async () => { stop.disabled = true; await post('/freevideo/sound-studio/effects/cancel', {id}).catch(() => null); stop.disabled = false; };
        if (!job || job.state === 'failed') { status.textContent = reasonText(t, job?.reason); make.disabled = false; return; }
        if (job.state === 'cancelled') { status.textContent = t('Cancelled.', '已取消。'); make.disabled = false; return; }
        if (job.state === 'done') {
            status.textContent = t('Done. It is in the library.', '完成，已存入声音库。');
            player.src = api.apiURL(soundURL(job.result.id)); player.hidden = false; make.disabled = false; refresh();
            return;
        }
        status.textContent = job.phase === 'making' ? t('Making the sound…', '正在生成声音…') : t('Waiting for the graphics card…', '正在等待显卡…');
        timer = setTimeout(() => follow(id), 2000);
    }

    make.onclick = async () => {
        const text = words.value.trim();
        if (text.length < 3) { status.textContent = t('Describe the sound first.', '请先描述声音。'); return; }
        make.disabled = true; player.hidden = true; status.textContent = t('Starting…', '正在开始…');
        const response = await post('/freevideo/sound-studio/effects', {text, seconds: Math.min(30, Math.max(1, Number(seconds.value) || 5))}).catch(() => null);
        const found = await response?.json().catch(() => null);
        if (!response?.ok || !found?.job) { status.textContent = found?.message || reasonText(t, found?.reason); make.disabled = false; return; }
        follow(found.job.id);
    };
    readSetup();
    return {box, stop: () => { alive = false; clearTimeout(timer); }};
}

function musicTab(t, refresh) {
    const box = el('section', 'fv-sound-tab');
    const words = el('textarea'); words.rows = 3; words.maxLength = 512;
    words.placeholder = t('Describe the music, or leave empty and pick a style and mood', '描述音乐，或留空并选择风格和情绪');
    const pick = (options) => { const select = el('select'); for (const [value, name] of options) { const option = el('option', null, name); option.value = value; select.append(option); } return select; };
    const style = pick([['cinematic', t('Cinematic', '电影感')], ['pop', t('Pop', '流行')], ['electronic', t('Electronic', '电子')], ['piano', t('Piano', '钢琴')], ['folk', t('Folk', '民谣')], ['ambient', t('Ambient', '氛围')]]);
    const mood = pick([['calm', t('Calm', '平静')], ['upbeat', t('Upbeat', '欢快')], ['tense', t('Tense', '紧张')], ['warm', t('Warm', '温暖')], ['sad', t('Sad', '忧伤')]]);
    const seconds = el('input'); seconds.type = 'number'; seconds.min = 10; seconds.max = 600; seconds.value = 30;
    const label = el('label', null, t('Seconds ', '秒数 ')); label.append(seconds);
    const make = el('button', 'fv-primary', t('Make music', '生成音乐')); make.type = 'button';
    const status = el('p', 'fv-sound-status'); status.setAttribute('role', 'status');
    const player = el('audio'); player.controls = true; player.hidden = true;
    const row = el('div', 'fv-sound-row'); row.append(style, mood, label);
    box.append(words, row, make, status, player);
    let timer = null, alive = true;

    async function follow(id) {
        const found = await api.fetchApi('/freevideo/editor/music?id=' + encodeURIComponent(id)).then(r => r.json()).catch(() => null);
        if (!alive) return;
        const job = found?.job;
        if (!job || job.state === 'failed') { status.textContent = reasonText(t, job?.reason); make.disabled = false; return; }
        if (job.state === 'cancelled') { status.textContent = ''; make.disabled = false; return; }
        if (job.state === 'done') {
            status.textContent = t('Done. It is in the library.', '完成，已存入声音库。');
            if (job.result?.source) { player.src = api.apiURL(soundURL(job.result.source)); player.hidden = false; }
            make.disabled = false; refresh();
            return;
        }
        status.textContent = job.phase === 'downloading' ? t('Downloading the music model…', '正在下载音乐模型…') : t('Composing…', '正在作曲…');
        timer = setTimeout(() => follow(id), 2000);
    }

    make.onclick = async () => {
        const text = words.value.trim();
        const frames = Math.round(Math.min(600, Math.max(10, Number(seconds.value) || 30)) * FPS);
        make.disabled = true; player.hidden = true; status.textContent = t('Starting…', '正在开始…');
        const response = await post('/freevideo/editor/music', text ? {frames, text} : {frames, style: style.value, mood: mood.value}).catch(() => null);
        const found = await response?.json().catch(() => null);
        if (!response?.ok || !found?.job) { status.textContent = reasonText(t, found?.reason); make.disabled = false; return; }
        follow(found.job.id);
    };
    return {box, stop: () => { alive = false; clearTimeout(timer); }};
}

function libraryTab(t) {
    const box = el('section', 'fv-sound-tab');
    const list = el('div', 'fv-sound-list');
    box.append(list);
    async function load() {
        const found = await api.fetchApi('/freevideo/sound-studio/library').then(r => r.json()).catch(() => null);
        list.replaceChildren();
        const sounds = found?.sounds || [];
        if (!sounds.length) { list.append(el('p', 'fv-sound-status', t('Nothing yet. Sounds and music you make appear here.', '暂无内容。生成的声音和音乐会出现在这里。'))); return; }
        for (const sound of sounds) {
            const item = el('div', 'fv-sound-item');
            const kind = sound.kind === 'music' ? t('Music', '音乐') : t('Sound effect', '音效');
            const name = el('div', 'fv-sound-name', sound.kind === 'music' ? kind : sound.name);
            const made = el('small', null, kind + ' · ' + new Date(sound.made * 1000).toLocaleString() + (sound.seconds ? ' · ' + sound.seconds + ' s' : ''));
            const player = el('audio'); player.controls = true; player.preload = 'none'; player.src = api.apiURL(soundURL(sound.id));
            const save = el('a', 'fv-quiet', t('Download', '下载')); save.href = player.src; save.download = sound.id.replace(/\//g, '-');
            const remove = el('button', 'fv-quiet', t('Delete', '删除')); remove.type = 'button';
            remove.onclick = async () => {
                if (remove.dataset.sure !== '1') { remove.dataset.sure = '1'; remove.textContent = t('Delete for good?', '确定删除？'); return; }
                remove.disabled = true;
                await post('/freevideo/sound-studio/library/delete', {id: sound.id}).catch(() => null);
                load();
            };
            // The editor's own import, so the sound sits under Imported there and can go under any shot of a film.
            const send = el('button', 'fv-quiet', t('Send to editor', '发送到剪辑器')); send.type = 'button';
            send.onclick = async () => {
                send.disabled = true; send.textContent = t('Sending…', '发送中…');
                try {
                    const file = await fetch(player.src).then(r => { if (!r.ok) throw new Error('read'); return r.blob(); });
                    const label = (sound.kind === 'music' ? 'Music' : sound.name).replace(/[^\p{L}\p{N} _-]+/gu, ' ').trim().slice(0, 60) || 'Sound';
                    const sent = await api.fetchApi('/freevideo/editor/import', {method: 'POST', body: file,
                        headers: {'Content-Type': 'application/octet-stream', 'X-FreeVideo-Filename': encodeURIComponent(label + '.m4a')}});
                    if (!sent.ok) throw new Error('import');
                    send.textContent = t('In the editor, under Imported', '已在剪辑器的“已导入”中');
                } catch { send.disabled = false; send.textContent = t('Could not send. Try again', '发送失败，请重试'); }
            };
            const text = el('div', 'fv-sound-text'); text.append(name, made);
            item.append(text, player, send, save, remove);
            list.append(item);
        }
    }
    return {box, load, stop: () => {}};
}

function mixTab(t, close) {
    const box = el('section', 'fv-sound-tab');
    box.append(el('p', null, t('Mixing happens on the editor\'s timeline. In the Library, press "Send to editor" on each sound, then open Edit: the sounds wait under Imported, ready to drag under any shot, and the mixer there sets each track\'s level.',
        '混音在剪辑器的时间线上完成。在声音库里对每个声音点“发送到剪辑器”，然后打开剪辑：声音在“已导入”中，可拖到任意镜头下方，并用那里的混音器调节各轨音量。')));
    const go = el('button', 'fv-primary', t('Open Edit', '打开剪辑')); go.type = 'button';
    go.onclick = () => { close(); document.querySelector('.fv-rail-item[data-item="edit"]')?.click(); };
    box.append(go);
    return {box, stop: () => {}};
}

function voicesTab(t, close) {
    const box = el('section', 'fv-sound-tab');
    box.append(el('p', null, t('Each character keeps its voice on its cast card: record or upload a short clip there, and every film speaks with it.',
        '每个角色的声音保存在角色卡上：在那里录制或上传一小段声音，所有影片都会用它说话。')));
    const go = el('button', 'fv-primary', t('Open Cast', '打开角色')); go.type = 'button';
    go.onclick = async () => { close(); try { (await import('./library.js')).openLibrary(t, {tab: 'cast', back: t('Back', '返回')}); } catch (error) { console.warn('Eclipse cast:', error); } };
    box.append(go);
    return {box, stop: () => {}};
}

/** Opens the Sound Studio over the view; resolves when it is closed. */
export function openSoundStudio(t = (en) => en) {
    if (open) return open.closed;
    if (!document.querySelector('link[data-fv-sound-room]')) {
        const css = document.createElement('link'); css.rel = 'stylesheet'; css.dataset.fvSoundRoom = '1';
        css.href = new URL('./sound_studio_room.css', import.meta.url).href; document.head.append(css);
    }
    const dialog = el('dialog', 'fv-sound-room');
    dialog.setAttribute('aria-label', t('Sound Studio', '声音工作室'));
    const header = el('header', 'fv-sound-room-bar');
    const back = el('button', 'fv-quiet', t('← Back', '← 返回')); back.type = 'button';
    header.append(back, el('strong', null, t('Sound Studio', '声音工作室')), el('span', 'fv-sound-room-note', t('Sound effects, music and voices for your films', '影片的音效、音乐和人声')));
    const tabs = el('nav', 'fv-sound-tabs'); tabs.setAttribute('role', 'tablist');
    const body = el('div', 'fv-sound-body');
    const library = libraryTab(t);
    const pages = [
        [t('Sound effects', '音效'), effectsTab(t, () => library.load())],
        [t('Music', '音乐'), musicTab(t, () => library.load())],
        [t('Library', '声音库'), library],
        [t('Mix', '混音'), mixTab(t, () => dialog.close())],
        [t('Voices', '人声'), voicesTab(t, () => dialog.close())],
    ];
    const buttons = pages.map(([name, page], index) => {
        const button = el('button', 'fv-sound-tab-button', name); button.type = 'button'; button.setAttribute('role', 'tab');
        button.onclick = () => {
            buttons.forEach((other, at) => { other.setAttribute('aria-selected', String(at === index)); pages[at][1].box.hidden = at !== index; });
            if (page === library) library.load();
        };
        body.append(page.box);
        return button;
    });
    tabs.append(...buttons);
    dialog.append(header, tabs, body);
    document.body.append(dialog);
    let done;
    const closed = new Promise(resolve => { done = resolve; });
    back.onclick = () => dialog.close();
    dialog.addEventListener('close', () => { pages.forEach(([, page]) => page.stop()); dialog.remove(); open = null; done(); });
    dialog.showModal();
    buttons[0].click();
    open = {dialog, closed};
    return closed;
}
