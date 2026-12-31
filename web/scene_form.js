// "Build a scene" (fork addition, 1 Jan 2027): one form for a shot. It writes the prompt in the layout the model expects
// for what the scene holds (scene_prompt.js), so nobody has to know which one: a place, a picture, one person or several.
import { ensureStyle } from './report_card.js';
import { attachPromptCheck } from './prompt_check.js';
import { language } from './timed_prompt.js';
import { buildScene, arrange, seat, LOOKS, SIZES, HEIGHTS, LENSES, CAMERAS, MAX_PEOPLE, MAX_LINES } from './scene_prompt.js';

const KEY = 'freevideo.scene.form';
const el = (tag, text, cls) => { const e = document.createElement(tag); if (text != null) e.textContent = text; if (cls) e.className = cls; return e; };
const remembered = () => { try { const value = JSON.parse(localStorage.getItem(KEY) || '{}'); return value && typeof value === 'object' && !Array.isArray(value) ? value : {}; } catch { return {}; } };
const remember = value => { try { localStorage.setItem(KEY, JSON.stringify(value)); } catch { /* The form works without it. */ } };

const css = `
.fv-report-card.fv-scene{max-width:640px}
.fv-scene [hidden]{display:none!important}
.fv-scene input[type=text],.fv-scene textarea{width:100%;box-sizing:border-box}
.fv-scene .fv-scene-rows{display:flex;flex-direction:column;gap:8px}
.fv-scene .fv-scene-rows:empty{display:none}
.fv-scene .fv-scene-seat{display:flex;align-items:center;gap:12px}.fv-scene .fv-scene-seat span{flex:1;min-width:0;overflow-wrap:anywhere}
.fv-scene .fv-scene-line{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1.4fr) auto;gap:8px;padding:10px;border:1px solid var(--fv-line,#2a2a35);border-radius:12px}
.fv-scene .fv-scene-line .fv-scene-words{grid-column:1/-1}
.fv-scene .fv-scene-add{align-self:flex-start}
.fv-scene details{margin:0 0 12px}.fv-scene summary{cursor:pointer;font-weight:600;font-size:13px;min-height:32px;line-height:32px}
.fv-scene .fv-scene-text{font:12px/1.5 ui-monospace,monospace;min-height:180px;resize:vertical}
.fv-scene [data-wrong]{border-color:#f0b04b!important}
@media (max-width:520px){.fv-scene .fv-scene-line{grid-template-columns:1fr auto}.fv-scene .fv-scene-line .fv-scene-how{grid-column:1/-1;grid-row:2}}
@media (max-width:720px){.fv-report-card.fv-scene :is(button,select,input[type=text],input[type=number],.fv-ens-pick,.fv-ens-file){min-height:44px}}`;
let styled = false;

// cards: [{id, name}] character cards. first: {file, url} the first frame Create has, or null. onUse(scene) puts the
// scene to work: {route, text, people: [ids], picture: File | input name | null, seconds}; it may return a promise.
export function openSceneForm(t = en => en, {cards = [], picked = [], first = null, seconds: length = 10, onUse} = {}) {
    ensureStyle();
    if (!styled) { document.head.append(el('style', css)); styled = true; }
    const saved = remembered();
    const dialog = el('dialog', null, 'fv-report-card fv-ens fv-scene');
    dialog.setAttribute('aria-label', t('Build a scene', '搭建场景'));
    const field = (label, input, cls = '') => { const box = el(input.matches?.('input,select,textarea') ? 'label' : 'div', null, 'fv-ens-field' + (cls ? ' ' + cls : '')); box.append(el('span', label, 'fv-ens-label'), input); return box; };
    const line = (value, placeholder, cls = '') => { const input = el('input', null, cls); input.type = 'text'; input.value = typeof value === 'string' ? value : ''; input.placeholder = placeholder; return input; };
    const choice = (options, value) => {
        const select = el('select');
        for (const [word, label] of options) { const o = el('option', label); o.value = word; select.append(o); }
        if (options.some(([word]) => word === value)) select.value = value;
        return select;
    };

    // Who.
    let people = arrange((picked.length ? picked : Array.isArray(saved.people) ? saved.people.map(p => p?.id) : [])
        .map(id => cards.find(card => card.id === id)).filter(Boolean).slice(0, MAX_PEOPLE)
        .map(card => ({id: card.id, name: card.name, side: (Array.isArray(saved.people) ? saved.people : []).find(p => p?.id === card.id)?.side})));
    let lines = (Array.isArray(saved.lines) ? saved.lines : []).filter(row => row && typeof row === 'object').slice(0, MAX_LINES)
        .map(row => ({who: String(row.who || ''), how: String(row.how || ''), words: String(row.words || '')}));
    const picks = el('div', null, 'fv-ens-picks'), seats = el('div', null, 'fv-scene-rows'), talk = el('div', null, 'fv-scene-rows');
    const boxes = cards.map(card => {
        const label = el('label', null, 'fv-ens-pick'), box = el('input'); box.type = 'checkbox'; box.value = card.id; box.checked = people.some(p => p.id === card.id);
        label.append(box, el('span', card.name)); picks.append(label);
        box.addEventListener('change', () => {
            if (box.checked && people.length >= MAX_PEOPLE) { box.checked = false; say(t('Four people is the limit. Three or fewer hold faces best.', '最多四人；三人或更少时面孔最稳定。')); return; }
            people = arrange(box.checked ? [...people, {id: card.id, name: card.name}] : people.filter(p => p.id !== card.id));
            drawPeople(); refresh();
        });
        return box;
    });
    if (!cards.length) picks.append(el('p', t('No character cards yet. Make one in Cast to put a person in the scene.', '还没有角色卡。先在“角色”里创建，才能把人物放进场景。'), 'fv-rc-note'));
    const SIDES = [['left', t('Left', '左边')], ['centre', t('Centre', '中间')], ['right', t('Right', '右边')]];

    // The starting picture.
    let picture = first?.file || null, shown = '';
    const file = el('input'); file.type = 'file'; file.accept = 'image/*';
    const choose = el('label', t('Choose a picture', '选择图片'), 'fv-ens-file'); choose.prepend(file);
    const thumb = el('img', null, 'fv-ens-thumb'); thumb.alt = '';
    const without = el('button', t('Remove', '移除')); without.type = 'button';
    const pictureNote = el('span', '', 'fv-rc-note');
    const opening = el('div', null, 'fv-ens-opening'); opening.append(thumb, choose, without, pictureNote);
    const drawPicture = () => {
        if (shown) { URL.revokeObjectURL(shown); shown = ''; }
        const chosen = picture instanceof File;
        if (chosen) shown = URL.createObjectURL(picture);
        thumb.hidden = !picture; without.hidden = !picture;
        if (picture) thumb.src = chosen ? shown : first.url;
        pictureNote.textContent = chosen ? picture.name : picture ? t('The first frame from Create.', '使用创作面板的首帧。')
            : people.length > 1 ? t('Needed for two or more people: everyone already in place, on the sides chosen above.', '两人以上需要：所有人已按上面选择的位置站好。')
            : t('Optional. The video starts on this picture.', '可选。视频从这张图片开始。');
    };
    file.addEventListener('change', () => { if (file.files[0]) { picture = file.files[0]; file.value = ''; drawPicture(); refresh(); } });
    without.onclick = () => { picture = null; drawPicture(); refresh(); choose.querySelector('input').focus(); };
    opening.addEventListener('dragover', event => { if (event.dataTransfer?.types?.includes('Files')) { event.preventDefault(); opening.dataset.over = ''; } });
    opening.addEventListener('dragleave', () => { delete opening.dataset.over; });
    opening.addEventListener('drop', event => {
        delete opening.dataset.over;
        const dropped = [...(event.dataTransfer?.files || [])].find(f => f.type.startsWith('image/')); if (!dropped) return;
        event.preventDefault(); picture = dropped; drawPicture(); refresh();
    });

    // What is in the scene.
    const place = line(saved.place, t('at a quiet cafe counter, evening, warm lamp light', '在安静的咖啡馆吧台，傍晚，暖色灯光'));
    const action = el('textarea'); action.rows = 2; action.value = typeof saved.action === 'string' ? saved.action : '';
    action.placeholder = t('One slow action, for example: Ben lowers his eyes, then looks at her.', '一个缓慢的动作，例如：小明垂下眼睛，然后看向她。');
    const add = el('button', t('Add a spoken line', '添加台词'), 'fv-scene-add'); add.type = 'button';
    add.onclick = () => { if (lines.length < MAX_LINES) { lines.push({who: people[lines.length % people.length]?.name || '', how: '', words: ''}); drawLines(); refresh(); talk.lastElementChild?.querySelector('.fv-scene-words')?.focus(); } };
    const talkField = field(t('Spoken lines', '台词'), talk); talkField.append(add);
    const seatsField = field(t('Where each person is', '每个人的位置'), seats);

    // The look, the shot and the camera.
    const look = choice(LOOKS.map((word, i) => [word, [t('Live-action film', '实拍电影'), t('2D animation', '二维动画'), t('3D animation', '三维动画'), t('Claymation', '黏土动画'), t('Watercolour', '水彩'), t('Vintage film', '复古胶片')][i]]).concat([['', t('Other (write it)', '其他（自己写）')]]), saved.look ?? LOOKS[0]);
    const ownLook = line(saved.ownLook, t('Soft pastel stop-motion', '柔和粉彩定格动画'));
    const ownLookField = field(t('Your look', '自定风格'), ownLook);
    const size = choice([[SIZES[0], t('Close-up', '特写')], [SIZES[1], t('Medium shot', '中景')], [SIZES[2], t('Wide shot', '全景')]], saved.size ?? SIZES[1]);
    const height = choice([[HEIGHTS[0], t('Eye level', '平视')], [HEIGHTS[1], t('Low angle', '低角度')], [HEIGHTS[2], t('High angle', '高角度')]], saved.height);
    const lens = choice([[LENSES[0], t('35mm (wider)', '35 毫米（较广）')], [LENSES[1], t('50mm (natural)', '50 毫米（自然）')], [LENSES[2], t('85mm (portrait)', '85 毫米（人像）')]], saved.lens ?? LENSES[1]);
    const MOVES = [t('Still camera', '固定镜头'), t('Push in', '推近'), t('Pull out', '拉远'), t('Pan left', '左摇'), t('Pan right', '右摇'), t('Tilt up', '上仰'), t('Tilt down', '下俯'), t('Move left', '左移'), t('Move right', '右移'), t('Arc around', '环绕')];
    const camera = choice(CAMERAS.map((word, i) => [word, MOVES[i]]), saved.camera);
    const amplitude = choice([['small', t('Small', '小')], ['', t('Medium', '中')], ['large', t('Large', '大')]], saved.amplitude ?? 'small');
    const speed = choice([['slow', t('Slow', '慢')], ['', t('Normal', '正常')], ['fast', t('Fast', '快')]], saved.speed ?? 'slow');
    const amplitudeField = field(t('Move size', '运动幅度'), amplitude), speedField = field(t('Move speed', '运动速度'), speed);
    const seconds = el('input'); seconds.type = 'number'; seconds.min = '5'; seconds.max = '15'; seconds.step = '1';
    seconds.value = String(Math.min(15, Math.max(5, Math.round(Number(length)) || 10)));
    const sound = line(saved.sound, t('Soft room tone', '轻柔的室内环境声'));
    const music = line(saved.music, t('None. Or: sparse piano, slow tempo', '无。或：稀疏的钢琴，慢速'));
    const grid = el('div', null, 'fv-ens-grid');
    grid.append(field(t('Look', '风格'), look), field(t('Seconds', '秒数'), seconds), ownLookField, field(t('Shot size', '景别'), size), field(t('Camera height', '机位高度'), height),
        field(t('Lens', '镜头'), lens), field(t('Camera move', '运镜'), camera), amplitudeField, speedField, field(t('Sound', '声音'), sound), field(t('Music', '音乐'), music));

    // The words it makes, and what stops or advises.
    const text = el('textarea', null, 'fv-scene-text'); text.readOnly = true; text.setAttribute('aria-label', t('The finished prompt', '生成的提示词'));
    const peek = el('details'); peek.append(el('summary', t('See the prompt', '查看提示词')), text);
    const status = el('p', null, 'fv-rc-note'); status.setAttribute('role', 'status');
    const advice = el('p', null, 'fv-rc-note');
    const say = (words, wrong = false) => { status.textContent = words; status.className = wrong ? 'fv-rc-fail' : 'fv-rc-note'; };
    const values = () => ({people, picture: Boolean(picture), place: place.value, action: action.value, lines, look: look.value || ownLook.value, size: size.value, height: height.value,
        lens: lens.value, camera: camera.value, amplitude: amplitude.value, speed: speed.value, sound: sound.value, music: music.value, seconds: Math.min(15, Math.max(5, Number(seconds.value) || 10))});
    const wording = problem => ({
        empty: t('Write where the scene is, or what happens in it.', '请写出场景地点，或发生的事情。'),
        picture: t('Two or more people need a starting picture with everyone in place.', '两人以上需要一张所有人已就位的开场图。'),
        sides: t('Put one person on the left and one on the right.', '请让一个人在左边、一个人在右边。'),
        long: t('About {words} spoken words in {seconds} seconds. Around {limit} is comfortable; more gets rushed or cut off.', '{seconds} 秒里约有 {words} 个词的台词，约 {limit} 个较合适，过多会赶或被截断。', {words: problem.words, limit: problem.limit, seconds: values().seconds}),
    })[problem.code] || '';
    function refresh() {
        ownLookField.hidden = look.value !== ''; amplitudeField.hidden = speedField.hidden = camera.value === '';
        const made = buildScene(values(), language);
        if (text.value !== made.text) { text.value = made.text; text.dispatchEvent(new Event('input')); }
        advice.textContent = made.problems.filter(p => !p.needed).map(wording).join(' '); advice.hidden = !advice.textContent;
        use.textContent = made.route === 'ensemble' ? t('Continue to the Ensemble shot', '前往多人镜头') : t('Use this scene', '使用这个场景');
        for (const node of [place, opening]) delete node.dataset.wrong;
        if (status.className === 'fv-rc-fail') say('');
        return made;
    }
    function drawPeople() {
        seatsField.hidden = people.length < 2;
        seats.replaceChildren(...(people.length < 2 ? [] : people.map((person, index) => {
            const row = el('div', null, 'fv-scene-seat'), side = choice(people.length === 2 ? SIDES.filter(([word]) => word !== 'centre') : SIDES, person.side);
            side.setAttribute('aria-label', t('Side for {name}', '{name} 的位置', {name: person.name}));
            side.onchange = () => { people = seat(people, index, side.value); drawPeople(); refresh(); seats.children[index]?.querySelector('select').focus(); };
            row.append(el('span', person.name), side); return row;
        })));
        lines = lines.filter(row => row.words || people.some(p => p.name === row.who));
        drawLines(); drawPicture();
    }
    function drawLines() {
        talkField.hidden = !people.length; add.hidden = lines.length >= MAX_LINES;
        talk.replaceChildren(...(!people.length ? [] : lines.map((row, index) => {
            if (!people.some(p => p.name === row.who)) row.who = people[0].name;
            const box = el('div', null, 'fv-scene-line');
            const who = choice(people.map(p => [p.name, p.name]), row.who); who.setAttribute('aria-label', t('Who speaks', '谁说'));
            const how = line(row.how, t('How: warm, quiet', '语气：温暖、轻声'), 'fv-scene-how'); how.setAttribute('aria-label', t('How it sounds', '怎么说'));
            const words = line(row.words, t('The exact words', '台词原文'), 'fv-scene-words'); words.setAttribute('aria-label', t('The exact words', '台词原文'));
            const gone = el('button', '×'); gone.type = 'button'; gone.setAttribute('aria-label', t('Remove this line', '删除这句台词'));
            who.onchange = () => { row.who = who.value; refresh(); }; how.oninput = () => { row.how = how.value; refresh(); }; words.oninput = () => { row.words = words.value; refresh(); };
            gone.onclick = () => { lines.splice(index, 1); drawLines(); refresh(); add.focus(); };
            box.append(who, how, gone, words); return box;
        })));
    }

    const use = el('button', t('Use this scene', '使用这个场景'), 'fv-rc-primary'), close = el('button', t('Close', '关闭'));
    use.type = close.type = 'button';
    const keep = () => remember({people: people.map(({id, side}) => ({id, side})), lines, place: place.value, action: action.value, look: look.value, ownLook: ownLook.value, size: size.value,
        height: height.value, lens: lens.value, camera: camera.value, amplitude: amplitude.value, speed: speed.value, sound: sound.value, music: music.value});
    use.onclick = async () => {
        const made = refresh(), stop = made.problems.find(problem => problem.needed);
        if (stop) {
            say(wording(stop), true);
            const at = {place, picture: opening, people: picks}[stop.field]; at.dataset.wrong = ''; at.scrollIntoView({block: 'nearest'}); (stop.field === 'place' ? place : at.querySelector('input'))?.focus();
            return;
        }
        keep(); use.disabled = true; say(picture instanceof File ? t('Adding the picture…', '正在添加图片…') : '');
        try { await onUse?.({...made, people: people.map(p => p.id), picture, seconds: values().seconds}); dialog.close(); }
        catch (error) { say(error?.message || t('The scene could not be used. Try again.', '无法使用这个场景，请重试。'), true); }
        finally { use.disabled = false; }
    };
    close.onclick = () => dialog.close();
    dialog.addEventListener('close', () => { keep(); if (shown) URL.revokeObjectURL(shown); dialog.remove(); });
    const actions = el('div', null, 'fv-rc-actions'); actions.append(close, use);
    dialog.append(el('h2', t('Build a scene', '搭建场景')), el('p', t('Fill in what you know. Eclipse writes the prompt in the form the model needs.', '填写你知道的部分，Eclipse 会按模型需要的格式写好提示词。'), 'fv-rc-note'),
        field(t('Who is in it', '人物'), picks), seatsField, field(t('Starting picture', '开场图'), opening), field(t('Where, and the light', '地点与光线'), place), field(t('What happens', '发生什么'), action), talkField, grid, peek, advice, status, actions);
    for (const input of [place, action, look, ownLook, size, height, lens, camera, amplitude, speed, sound, music, seconds]) { input.addEventListener('input', refresh); }
    attachPromptCheck(text, peek, t);   // the same advice as under the Create prompt
    drawPeople(); refresh();
    document.body.append(dialog); dialog.showModal();
    return dialog;
}
