// Paste a film: a story told to any chatbot (Claude, ChatGPT…) comes back as one film script in Eclipse's screenplay
// format; pasted here it is checked, shown shot by shot, and made by the built-in director, which shoots every shot,
// keeps the best take of each and joins the cut (freevideo_engine/agent/drama.py, productions.py).
import { api } from '../../scripts/api.js';
import { agentGet, agentPost } from './agent_session.js';
import { ensureStyle } from './report_card.js';
import { storyboard } from './storyboard.js';
import { LOOK_PRESETS } from './look_presets.js';
import { uploadMedia } from './media_upload.js';

const el = (tag, text, cls) => { const e = document.createElement(tag); if (text != null) e.textContent = text; if (cls) e.className = cls; return e; };

// What to give the chatbot, with this computer's cast names in it, so it can name them exactly.
export function filmInstructions(castNames = [], story = '') {
    const cast = castNames.length
        ? `My cast (characters with saved faces): ${castNames.join(', ')}. When one of them is in the film, add "card": "<their name exactly as written here>" to that character.`
        : 'My cast list is empty, so describe every character fully in "look".';
    return `You write short films for Eclipse, an AI video app. Turn my story and outline into ONE film script in the JSON format below.
Reply with the JSON only: no comments, no explanation.

{
  "title": "Film title",
  "aspect": "9:16",
  "quality": "medium",
  "style": "The look of the whole film, said once and used in every shot: live-action or animated, era, place, light, colour and camera. Eclipse adds no look of its own",
  "blocking": {"front door": "Ava stands left, James right, facing each other across the doorway; the camera is on the street side"},
  "characters": {
    "ava": {"name": "Ava", "look": "age, hair, face, exact clothes and colours", "voice": "calm, clear", "height_cm": 168, "card": "Ava"}
  },
  "shots": [
    {"id": "arrival", "scene": "front door", "seconds": 8, "framing": "medium shot, waist up",
     "action": "What happens, second by second, in plain visible terms. Use the characters' names.",
     "camera": "One camera move, or a still camera",
     "lines": [{"who": "ava", "line": "Welcome to the opening night.", "how": "says clearly and slowly"}],
     "sound": "What we hear besides speech",
     "set": "The place at the start of the shot with nobody in it: e.g. the closed black front door of a modern mansion at night, black marble wall, two wall lamps",
     "end": "Only when the shot changes something: how its last frame looks, e.g. the door now open, James in the doorway",
     "end_set": "With end only: the place at the end, nobody in it, e.g. the same door now wide open, a softly lit foyer inside"},
    {"id": "inside", "scene": "front door", "seconds": 10, "continue": true, "framing": "medium close-up", "action": "...", "camera": "..."},
    {"id": "app-booking", "screen": "booking.mp4", "seconds": 3, "over": "inside", "line": 1}
  ]
}

Rules:
- 3 to 15 seconds per shot, up to 40 shots. "aspect" is "9:16" (phone), "16:9" (wide) or "1:1". "quality" is "light" (quick drafts) or "medium".
- "continue": true when a shot carries straight on from the shot before (same place and moment, no cut). Leave it out after a cut. Never use it for a shot with two or more of the characters in the picture: write that as a shot of its own, or their faces drift.
  A continuing shot keeps the same "framing" as the shot before; to get closer, say it in "camera" ("the camera pushes in to a close-up").
- Start every "action" with where everyone is at the first frame (inside or outside, which side, how far apart, standing or seated), then ONE motion.
  Never ask for two states at once ("opens the door" and "stands in the doorway"): split them into two shots, or start
  with the door already open. Opening doors, sitting down and getting into cars are hard: give them their own shot.
- The look is yours to write: Eclipse adds no grade, grain, lens look or lighting of its own, so say the light, colour and
  camera feel you want in "style" (and the light of each place in "set").
- Give every shot a "set": the place at its start with nobody in it (and "end_set" with "end"). The storyboard draws the
  set and places your cast into it from their own photos, which keeps their faces true on video.
- Big expressions cost a face its likeness: a wide-open laugh, a scream or a head thrown back stops looking like the
  person. Write a smile, a quiet laugh, or tears held back, with the face well seen, and give any laugh to a
  close-up of one person: two people laughing in one frame never hold their faces.
- A face holds its likeness only when it is big enough: keep a named character waist-up or closer whenever their face
  is seen (the face at least a tenth of the picture's height). In a wide or full-figure shot show them from behind, in
  profile far off or as a silhouette, keep it short, and cut closer for the face.
- Play actions (doors, walking in, arriving) in a wider shot, then cut closer for faces and spoken lines: a close-up
  (head and shoulders) for one person alone, waist-up for two. Faces hold their likeness best that close. Use "end" on a shot that changes something (the door now open) so the
  storyboard can draw where it must finish.
- Keep hands off handles, knobs, buttons and other small parts (the model grabs the wrong one): start with doors
  already open, or frame the shot so the hand on the handle is out of view.
- Keep people alive: besides the one action, give each person a new small natural movement every two or three seconds
  (a weight shift, a blink, a hand to the hair, a breath and a nod). Never write frozen or posed stillness.
  While a person speaks, keep the bigger movements (a turn of the head, a hand to the hair, a step) for after the last word; blinks, breathing and small expressions carry on through the line.
- Keep expressions natural and understated, and let them change: a neutral, relaxed face first, then a brief soft
  smile with closed lips, then calm again. Never big grins, wide-open laughing mouths, held smiles or exaggerated reactions.
- Eyes: a person speaking to someone in the story looks at that person, or just past the camera. Someone who speaks
  a line to the viewer keeps their head still and their eyes on the lens for the whole line: any glance away or turn of
  the head comes after the line, never before or during it. When the camera pushes in on one person, they hold their
  gaze on the camera for the whole shot.
- A person with a line starts speaking as the shot opens and faces the same way through the line, still natural
  and alive (blinks, breathing, small expressions), never stiff: write a pause, a look away or a head movement before
  or during the line only when the story needs it.
- Give every shot a "scene": a short name for the place ("kitchen"). Shots with the same scene are drawn in the same set,
  even after a cut, so write the same "set" words for them.
- Make the film flow: shots in one place use the same "set" words, the same light and the same "sound" bed, and each
  shot picks up where the last one ended (her line, then his reaction to it). Vary the framing from shot to shot
  (wide, then medium, then close) instead of repeating one framing.
- One clear action per shot. Hands: one simple, slow movement; avoid juggling, pouring, writing, typing or passing small things.
- Describe what is there. Never write "no …" or "without …" (the video model draws what is named): write "bare wrists", not "no watch".
- Spoken lines: short, and numbers written as words ("seven", not "7"), so the voice reads them right.
- Prefer ONE character per shot and cut between them (her walk-in, his reaction, her line): a character on my cast list
  alone in a shot gets their own trained look and holds their face best. Put two people together only when the story
  needs them in one frame, waist-up, turned partly toward each other in three-quarter view and looking at each other
  while they talk, so both faces are seen. Never have two people talking to each other look into the camera, and avoid
  full profile (side-on faces).
- In "blocking", say for each scene who stands left and who stands right. Eclipse turns each single shot's eyes toward
  the other person, so do not write where the eyes go in a single shot of a conversation yourself.
- Keep the camera almost static or moving slowly; one small, natural action per shot.
- A spoken line: "how": "says clearly and slowly", then the words in "line".
- Keep each character's look identical in every shot unless the story changes it.
- Screens: when I list screen recordings or pictures (an app, a website, a product), show each one with a screen shot
  like "app-booking" above: "screen" is the file name exactly as I wrote it, "seconds" how long it shows, "over" the id of
  the shot whose sound plays under it, and "line" (optional, 1 = that shot's first line) the line it starts with. It is
  never filmed: my real recording is cut in over that shot. Never write a filmed shot that shows an app or a phone screen;
  show my recording instead, or keep the phone's screen turned away from the camera. A phone screen is shown in a real
  phone: add "phone": "studio" (the phone turning in a dark studio) or "hero" (face on, the camera pushing in) only when
  I ask for that look; left out, the phone floats over the shot. A finger taps the screen's main button by itself; to
  tap something else add "tap": [x, y] (shares of the picture's width and height, 0 to 1), or "tap": false for no tap.
- Give every character a "height_cm" (a believable adult height when I have not said), so people standing together are drawn at the right size beside each other.
- ${cast}

My story and outline:
${String(story || '').trim() || '[write your story and outline here]'}`;
}

// The JSON object in a pasted reply, which may sit inside a code block or come with a sentence around it.
export function readFilm(text) {
    const source = String(text || '');
    const fenced = /```(?:json)?\s*([\s\S]*?)```/i.exec(source);
    const body = fenced ? fenced[1] : source;
    if (!source.trim()) throw new Error('Paste the chatbot\'s reply in the box first. No reply yet? Press Copy instructions for the chatbot and give them to it with your story.');
    const start = body.indexOf('{'), end = body.lastIndexOf('}');
    if (start < 0 || end <= start) throw new Error('This reply has no film script in it (the part in { curly brackets }). Copy the instructions with the button above, paste them into the chatbot with your story, then paste its whole reply here.');
    try { return JSON.parse(body.slice(start, end + 1)); }
    catch (error) {
        // Where it went wrong, in words: the parser's own message is for programmers.
        const line = /line (\d+)/.exec(error.message)?.[1];
        throw new Error(`The film script is cut off or has a typing mistake${line ? ` near line ${line}` : ''}. Ask the chatbot: "Send the whole JSON again, complete, with nothing else." Then paste its new reply here.`);
    }
}

// Characters' "card": a cast name (or an ID) becomes the card's ID; an unknown name is reported, not guessed.
export function linkCards(play, cards) {
    const unknown = [];
    for (const person of Object.values(play.characters || {})) {
        if (!person || typeof person.card !== 'string' || /^c[0-9a-f]{12}$/.test(person.card)) continue;
        const match = cards.find(card => card.name.toLowerCase() === person.card.trim().toLowerCase());
        if (match) person.card = match.id;
        else { unknown.push(person.card); delete person.card; }
    }
    return unknown;
}

// Screen shots name the user's own recordings (an app screen, a product) by file name; each is uploaded once, then the
// script names the uploaded copy. A name with a folder in it is already a file on this computer.
const FOLLOW_KEY = 'eclipse.film.following';   // the last film started here, followed until it is seen finished

export function screenNames(play) {
    const names = [];
    for (const row of [...(play?.shots || []), ...(play?.screens || [])]) {
        const source = row && row.screen;
        const name = typeof source === 'string' ? source : (source && typeof source.file === 'string' ? source.file : '');
        if (name && !name.includes('/') && !names.includes(name)) names.push(name);
    }
    return names;
}
export function linkScreens(play, files) {
    for (const row of [...(play?.shots || []), ...(play?.screens || [])]) {
        if (!row || row.screen == null) continue;
        if (typeof row.screen === 'string' && files.has(row.screen)) row.screen = files.get(row.screen);
        else if (row.screen && typeof row.screen.file === 'string' && files.has(row.screen.file)) row.screen = {...row.screen, file: files.get(row.screen.file)};
    }
    return play;
}

const plainProblem = problem => {
    const where = String(problem.path || '').replace(/^\/screenplay/, '').replace(/^\/shots\/(\d+)/, (_, n) => `Shot ${Number(n) + 1}`)
        .replace(/^\/characters\//, 'Character ').replace(/\//g, ' › ');
    return (where ? where + ': ' : '') + (problem.message || 'is not right');
};

// How the finished cut is joined and graded (freevideo_engine/film_look.py). The picks are remembered on this computer.
export const FINISH_TRANSITIONS = [
    ['', 'As in the script', '按剧本'], ['cut', 'Cut', '直接切'], ['crossfade', 'Crossfade', '交叉淡化'],
    ['fade_black', 'Fade through black', '黑场过渡'], ['luma', 'Light dissolve', '亮部溶解'], ['whip', 'Whip pan', '甩镜'],
    ['zoom', 'Zoom punch', '推拉冲击'], ['flash', 'Flash', '闪白']];
export const FINISH_LOOKS = [
    ['', 'Match the look (none without one)', '跟随风格预设（无预设则不调色）'], ['none', 'None', '无'], ['modern', 'Modern (clean)', '现代（干净）'],
    ['night', 'Night', '夜景'], ['luxury', 'Luxury', '奢华'], ['lifestyle', 'Warm lifestyle', '暖调生活'], ['social', 'Social (vivid)', '社交（鲜艳）'],
    ['classic', 'Classic film', '经典胶片'], ['mono', 'Black and white (clean)', '黑白（干净）'],
    ['cinema', 'Cinema', '电影感'], ['warm', 'Warm', '暖色'], ['cool', 'Cool', '冷色'],
    ['noir', 'Noir', '黑色电影'], ['vintage', 'Vintage', '复古'], ['dream', 'Dream', '梦幻']];
// v3 (7 Dec 2026, look presets): picks saved before (a None that would keep a preset's grade off) are not carried over.
const FINISH_KEY = 'freevideo.film.finish.v3';

// Writes the picked finish into a screenplay: a transition only when one is picked (else the script's own stands).
export function applyFinish(play, finish) {
    if (!play || !finish) return play;
    if (finish.transition) play.transition = finish.transition;
    // '' leaves the grade to the look preset (none without one); 'none' is a picked None and keeps any preset's grade off.
    if (finish.look) play.look = finish.look; else delete play.look;
    if (finish.letterbox) play.letterbox = true; else delete play.letterbox;
    // Options, never defaults (Jason, 7 Dec 2026): a camera look said in every shot, and skin colour evened out across shots.
    if (finish.camera) play.camera_look = finish.camera; else if (finish.camera === '') delete play.camera_look;
    if (finish.skin) play.match_skin = true; else delete play.match_skin;
    if (finish.shine) play.skin_shine = true; else delete play.skin_shine;
    if (finish.sound) play.finish_sound = true; else if (finish.sound === false) delete play.finish_sound;
    if (finish.brand) play.brand = finish.brand; else if (finish.brand === '') delete play.brand;   // undefined: the script's own stands
    if (finish.master) play.master = finish.master;
    if (finish.score) play.score = finish.score; else if (finish.score === '') delete play.score;
    // Captions and the end card's motion: '' (or not sent) leaves the script's own choice; picked values win.
    if (finish.captions) play.caption_style = finish.captions;
    if (finish.motion) play.end_card_motion = finish.motion;
    if (finish.appLine) play.app_line = finish.appLine;
    return play;
}

// The film's own captions and end card choices, sent with a delivery pack so its shapes match the finished film.
export function cardChoices(play) {
    const found = {};
    if (!play) return found;
    if (typeof play.caption_style === 'string') found.captions = play.caption_style;
    if (typeof play.end_card_motion === 'string') found.reveal = play.end_card_motion;
    if (typeof play.app_line === 'string') found.app_line = play.app_line;
    if (found.captions && found.captions !== 'off') {
        found.lines = (play.shots || []).flatMap(shot => (Array.isArray(shot?.lines) ? shot.lines : [])
            .map(line => line?.line).filter(line => typeof line === 'string'));
    }
    return found;
}

function finishPicker(t) {
    let saved = {};
    try { saved = JSON.parse(localStorage.getItem(FINISH_KEY) || '{}') || {}; } catch { saved = {}; }
    const row = el('div', null, 'fv-film-finish');
    row.style.cssText = 'display:flex;flex-wrap:wrap;gap:8px 14px;align-items:center;margin:8px 0';
    const select = (label, options, value) => {
        const wrap = el('label'); wrap.style.cssText = 'display:flex;gap:6px;align-items:center';
        const pick = el('select');
        for (const [key, en, zh] of options) { const option = el('option', t(en, zh)); option.value = key; pick.append(option); }
        pick.value = options.some(([key]) => key === value) ? value : options[0][0];
        const name = el('span', label); name.style.whiteSpace = 'nowrap';   // "Look" and "End card" broke over two lines
        wrap.append(name, pick); row.append(wrap); return pick;
    };
    const transition = select(t('Between shots', '镜头之间'), FINISH_TRANSITIONS, saved.transition || '');
    transition.title = t('Styled moves (whip, zoom, flash, fade, light dissolve) go only where the story cuts; a shot that carries on from the one before joins it with a plain cut.',
        '风格化转场只用在剧情切换处；接上一镜的镜头直接相接。');
    const look = select(t('Film look', '影片风格'), FINISH_LOOKS, saved.look || '');
    look.title = t('A colour grade on every frame of the cut. Match the look uses the look preset\'s light grade (none without a preset). Cinema, Warm, Cool, Noir, Vintage and Dream add glow, film grain and vignette, which look older. The takes themselves stay as they are.',
        '给成片每一帧加调色、柔光、胶片颗粒和暗角，原始镜头不变。');
    const camera = select(t('Look', '风格预设'), [['', 'None (as the script says)', '无（按剧本）'],
        ...Object.entries(LOOK_PRESETS).map(([key, p]) => [key, p.name, p.name]), ['digital', 'Modern digital cinema (D brief)', '现代数字电影机（D）']], saved.camera || '');
    camera.title = t('A look preset: its words go into every shot and storyboard picture, with a light matching grade and a music suggestion. None leaves the look to the script. If the script\'s style already describes a look, the preset is left out and Check says so.',
        '风格预设：写入每个镜头和分镜的描述，并配轻度调色和配乐建议。选无则完全按剧本。剧本风格里已写明画面风格时不使用预设。');
    const skinWrap = el('label'); skinWrap.style.cssText = 'display:flex;gap:6px;align-items:center';
    const skin = el('input'); skin.type = 'checkbox'; skin.checked = !!saved.skin;
    skinWrap.title = t('Evens out skin colour between shots made separately (a small colour change per shot).', '让分别生成的镜头肤色一致（每个镜头做少量调色）。');
    skinWrap.append(skin, el('span', t('Match skin colour', '统一肤色'))); row.append(skinWrap);
    // An option, not remembered between films (Jason, 7 Dec 2026: "How do we fix the shiny skin?").
    const shineWrap = el('label'); shineWrap.style.cssText = 'display:flex;gap:6px;align-items:center';
    const shine = el('input'); shine.type = 'checkbox'; shine.checked = false;
    shineWrap.title = t('Tones down bright, oily-looking shine on skin only, in waist-up and wider shots; chest-up close-ups and the rest of the picture stay as filmed.', '只在腰部以上及更宽的镜头中减弱皮肤油光；胸部以上特写和画面其他部分不变。');
    shineWrap.append(shine, el('span', t('Soften skin shine', '减弱皮肤油光'))); row.append(shineWrap);
    // An option, never a default (11 Dec 2026): the editor's sound finish run on the joined film, saved as a mixed copy.
    const soundWrap = el('label'); soundWrap.style.cssText = 'display:flex;gap:6px;align-items:center';
    const sound = el('input'); sound.type = 'checkbox'; sound.checked = !!saved.sound;
    soundWrap.title = t('After the film is joined, its sound is finished as in the editor: dialogue evened out, the room sound steadier across cuts, the score (if the script has one) under the speech, one loudness. Saved as a second copy; the plain film stays.',
        '成片后像剪辑器一样做声音收尾：对白音量一致、剪接处环境声更连贯、配乐（剧本有时）让开对白、统一响度。另存一份，原片保留。');
    soundWrap.append(sound, el('span', t('Finish the sound: even dialogue, steady background, score under speech', '声音收尾：对白音量一致、背景声连贯、配乐让开对白'))); row.append(soundWrap);
    const barsWrap = el('label'); barsWrap.style.cssText = 'display:flex;gap:6px;align-items:center';
    const bars = el('input'); bars.type = 'checkbox'; bars.checked = !!saved.letterbox;
    barsWrap.title = t('Black bars top and bottom for a 2.39:1 cinema frame. Only on wide (16:9) films.', '上下黑边，2.39:1 电影画幅。仅用于横屏影片。');
    barsWrap.append(bars, el('span', t('Wide-screen bars', '电影宽银幕黑边'))); row.append(barsWrap);
    // End card: a brand preset (card, logo, look, sound) put on the joined film by itself. Shown once presets exist.
    const brandWrap = el('label'); brandWrap.style.cssText = 'display:none;gap:6px;align-items:center';
    const brand = el('select'); const none = el('option', t('None', '无')); none.value = ''; brand.append(none);
    brandWrap.title = t('Finishes the joined film with this brand: its end card after the last word, its look and its sound level.', '用该品牌完成成片：最后一句话后加片尾卡，并应用其画面风格和音量。');
    brandWrap.append(el('span', t('End card', '片尾卡')), brand); row.append(brandWrap);
    // The last choice makes a new brand right here (report_card.js brandForm); it is picked once saved.
    const makeNew = el('option', t('Make a brand…', '创建品牌…')); makeNew.value = '__new';
    brand.addEventListener('change', async event => {
        if (brand.value !== '__new') return;
        event.stopImmediatePropagation(); brand.value = '';
        if (row.parentElement?.querySelector('.fv-brand-form')) return;
        const {brandForm, ensureStyle} = await import('./report_card.js');
        ensureStyle();
        const form = brandForm(t, made => {
            const o = el('option', made.name); o.value = made.id; brand.insertBefore(o, makeNew); brand.value = made.id;
            row.dispatchEvent(new Event('change', {bubbles: true}));
        });
        row.after(form);
    });
    // The film's own score, composed to its length and played under it in place of the brand's music (needs an end card).
    const scoreWrap = el('label'); scoreWrap.style.cssText = 'display:none;gap:6px;align-items:center;flex:1 1 260px';
    const score = el('input'); score.type = 'text'; score.maxLength = 300; score.value = saved.score || ''; score.style.flex = '1';
    score.placeholder = t('Leave empty for the brand music, or describe it: warm jazz trio, late night', '留空则用品牌音乐，或描述配乐：温暖的爵士三重奏，深夜');
    scoreWrap.title = t('Eclipse composes music for this film, as long as the film, and plays it under the lines instead of the brand music.', 'Eclipse 会按影片长度作曲，并在台词下播放，替代品牌音乐。');
    scoreWrap.append(el('span', t('Film score', '影片配乐')), score); row.append(scoreWrap);
    // The look preset's music style, offered as the score's example (typed words always win).
    const hintScore = () => { const p = LOOK_PRESETS[camera.value]; score.placeholder = p ? t(`Leave empty for the brand music, or describe it, e.g. ${p.music}`, `留空则用品牌音乐，或描述配乐，例如：${p.music}`) : t('Leave empty for the brand music, or describe it: warm jazz trio, late night', '留空则用品牌音乐，或描述配乐：温暖的爵士三重奏，深夜'); };
    camera.addEventListener('change', hintScore); hintScore();
    // Word-by-word captions and the end card's motion, drawn when the film is finished with its brand (finish.py).
    const captions = select(t('Captions', '字幕'), [['', 'As the script says', '按剧本'], ['off', 'None', '无'],
        ['highlight', 'Words light up', '逐词高亮'], ['box', 'Word on a colour block', '色块逐词'], ['single', 'One word at a time', '一次一个词']], saved.captions || '');
    captions.title = t('Words on the picture as they are said, in the brand\'s colour, for viewers watching with the sound off. Drawn when the film gets its end card.',
        '台词说出时逐词显示在画面上（品牌色），方便静音观看。随片尾卡一起加上。');
    const captionsWrap = captions.parentElement; captionsWrap.style.display = 'none';
    const motion = select(t('End card motion', '片尾动效'), [['', 'Brand\'s own', '按品牌'], ['fade', 'Fade up', '淡入'],
        ['sweep', 'Focus and light sweep', '聚焦加扫光'], ['wipe', 'Light wipe', '光线揭示']], saved.motion || '');
    motion.title = t('How the end card arrives: the logo settles into focus and a band of light passes over it, or the logo is uncovered by a line of light.',
        '片尾卡出现方式：标志聚焦落定并有一道光扫过，或由一道光线揭示。');
    const motionWrap = motion.parentElement; motionWrap.style.display = 'none';
    const appWrap = el('label'); appWrap.style.cssText = 'display:none;gap:6px;align-items:center';
    const appLine = el('input'); appLine.type = 'text'; appLine.maxLength = 60; appLine.value = saved.appLine || '';
    appLine.placeholder = t('Brand\'s own, or e.g. Download the app', '按品牌，或如：下载应用');
    appWrap.title = t('A small button on the end card under its lines.', '片尾卡文字下方的小按钮。'); appWrap.append(el('span', t('App line', '应用提示')), appLine); row.append(appWrap);
    const syncScore = () => {
        const on = brandWrap.style.display !== 'none' && brand.value && brand.value !== '__new';
        for (const wrap of [scoreWrap, captionsWrap, motionWrap, appWrap]) wrap.style.display = on ? 'flex' : 'none';
    };
    brand.addEventListener('change', syncScore);
    const master = select(t('Master copy', '母版'), [['1080p', '1080p', '1080p'], ['4k-quick', '4K quick preview', '4K 快速预览'], ['4k', '4K best quality', '4K 最佳画质'], ['off', 'None', '不做']], saved.master || 'off');
    master.title = t('After the film is joined, a larger copy is made frame by frame and saved in the output folder under finished.', '成片剪辑后，逐帧放大另存一份到输出文件夹的 finished 中。');
    api.fetchApi('/freevideo/brands').then(r => r.json()).then(list => {
        for (const b of Array.isArray(list) ? list : []) { const o = el('option', b.name); o.value = b.id; brand.append(o); }
        brand.append(makeNew);
        if ((list || []).some(b => b.id === saved.brand)) brand.value = saved.brand;
        brandWrap.style.display = 'flex'; syncScore();
    }).catch(() => { /* The brand list could not be read: the picker stays hidden. */ });
    const value = () => ({transition: transition.value, look: look.value, letterbox: bars.checked, master: master.value,
        camera: camera.value, skin: skin.checked, shine: shine.checked, sound: sound.checked,
        ...(brandWrap.style.display === 'none' || brand.value === '__new' ? {} : {brand: brand.value}),
        ...(scoreWrap.style.display === 'none' ? {} : {score: score.value.trim(), captions: captions.value, motion: motion.value,
            appLine: appLine.value.trim()})});
    row.addEventListener('change', () => { try { const {shine: _, ...kept} = value(); localStorage.setItem(FINISH_KEY, JSON.stringify(kept)); } catch { /* Not remembered. */ } });
    return {row, value};
}

// The order of the shots as blocks that move together: a shot that carries on from the shot before it (filmed from its
// last frame) stays with it, and a cutaway laid over a shot goes with that shot. view.order is the order the user last
// joined; without it, as written. Exported for the page test.
export function shotBlocks(view) {
    const shots = view?.shots || [];
    const byId = new Map(shots.map(shot => [shot.id, shot]));
    const ids = Array.isArray(view?.order) && view.order.length === shots.length && view.order.every(id => byId.has(id))
        ? view.order : shots.map(shot => shot.id);
    const over = new Map((view?.screenplay?.shots || []).filter(s => s && s.over != null && byId.has(s.id) && byId.has(s.over)).map(s => [s.id, s.over]));
    const blocks = [];
    for (const id of ids) {
        if (over.has(id)) continue;
        const shot = byId.get(id);
        if (shot.continues && blocks.length) blocks.at(-1).push(shot); else blocks.push([shot]);
    }
    for (const [id, hostId] of over) blocks.find(block => block.some(shot => shot.id === hostId))?.push(byId.get(id));
    return blocks;
}

// The shots of a finished film with every usable take: pick another take, film a shot again with a note, move shots,
// then join the film again (a new cut; earlier cuts stay in Creations). again(): follow the film once it is filming or
// joining again. Moving shots films nothing: the chosen takes are joined again in the new order, the end card last.
async function filmEditor(identity, host, onAgain, t) {
    const box = el('div', null, 'fv-film-edit');
    host.append(box);
    const say = el('p', '', 'fv-rc-note');
    let moved = null;   // shot ids in the order the user moved them to, kept while takes are picked (the list repaints)
    const videoURL = library => api.apiURL('/view?' + new URLSearchParams({filename: 'video.mp4', subfolder: 'FreeVideo/' + library, type: 'output'}));
    const send = async (path, body, failed) => {
        const response = await agentPost(api, `/freevideo/agent/drama/${encodeURIComponent(identity)}${path}`, body).catch(() => null);
        const answer = response ? await response.json().catch(() => ({})) : {};
        if (!response?.ok) { say.textContent = answer.error?.message || failed; say.className = 'fv-rc-fail'; return null; }
        return answer;
    };
    const paint = async () => {
        const response = await agentGet(api, `/freevideo/agent/v1/drama/${encodeURIComponent(identity)}`).catch(() => null);
        const view = response?.ok ? await response.json().catch(() => null) : null;
        box.replaceChildren(el('p', t('Change the film', '修改影片'), 'fv-film-live-head'));
        if (!view) { box.append(el('p', t('Could not read the film. Try again.', '没能读取影片，请重试。'), 'fv-rc-fail')); return; }
        box.append(el('p', t('Pick another take for any shot, film a shot again with a note, or move shots up and down. Then join the film again; the earlier cut stays in Creations.',
            '可为任一镜头换一条、写上说明重拍某个镜头，或上下移动镜头。然后重新剪辑成片；之前的成片仍保留在作品中。'), 'fv-rc-note'));
        const written = shotBlocks(view).flat().map(shot => shot.id);
        let blocks = shotBlocks(view);
        if (moved && moved.length === written.length) blocks = shotBlocks({...view, order: moved});
        const list = el('div', null, 'fv-film-edit-list');
        const orderNow = () => [...list.children].flatMap(wrap => (wrap.dataset.shots || '').split(' ').filter(Boolean));
        const placeAll = () => [...list.children].forEach((wrap, i, all) => {
            wrap.querySelector('.fv-film-edit-place').textContent = t('Place {n} of {all}', '第 {n} 位，共 {all} 位').replace('{n}', i + 1).replace('{all}', all.length);
            wrap.querySelector('.fv-film-edit-up').disabled = i === 0;
            wrap.querySelector('.fv-film-edit-down').disabled = i === all.length - 1;
        });
        const move = (wrap, step) => {
            const other = step < 0 ? wrap.previousElementSibling : wrap.nextElementSibling;
            if (!other) return;
            if (step < 0) list.insertBefore(wrap, other); else list.insertBefore(other, wrap);
            moved = orderNow(); placeAll();
            const changed = moved.join(' ') !== written.join(' ');
            say.textContent = changed ? t('Shots moved. Join the film again to see the new order; nothing is filmed again.', '镜头已移动。重新剪辑即可看到新顺序，不会重拍。') : '';
            say.className = 'fv-rc-note';
            (step < 0 ? wrap.querySelector('.fv-film-edit-up') : wrap.querySelector('.fv-film-edit-down'))?.focus();
        };
        for (const block of blocks) {
            const wrap = el('div', null, 'fv-film-edit-block');
            wrap.dataset.shots = block.map(shot => shot.id).join(' ');
            const bar = el('div', null, 'fv-film-edit-move');
            const up = el('button', t('Move up', '上移'), 'fv-film-edit-up'), down = el('button', t('Move down', '下移'), 'fv-film-edit-down');
            up.onclick = () => move(wrap, -1); down.onclick = () => move(wrap, 1);
            bar.append(el('span', '', 'fv-film-edit-place'), up, down);
            if (block.length > 1) bar.append(el('span', t('These shots move together (one carries on from the other, or is shown over it).', '这些镜头一起移动（一个接着另一个，或叠在它上面）。'), 'fv-rc-note'));
            bar.hidden = blocks.length < 2;
            wrap.append(bar);
            list.append(wrap);
        }
        box.append(list);
        placeAll();
        const wrapOf = id => [...list.children].find(wrap => wrap.dataset.shots.split(' ').includes(id));
        for (const shot of blocks.flat()) {
            const row = el('section', null, 'fv-film-edit-shot');
            row.append(el('strong', t('Shot {n}: {id}', '镜头 {n}：{id}').replace('{n}', shot.index).replace('{id}', shot.id)));
            const takes = el('div', null, 'fv-film-edit-takes');
            for (const take of (shot.takes || []).filter(item => item.state === 'succeeded' && !item.stale && item.library_id && !item.cleared)) {
                const card = el('div', null, 'fv-film-edit-take');
                const video = el('video'); video.src = videoURL(take.library_id); video.preload = 'metadata'; video.controls = true; video.playsInline = true;
                const chosen = take.take === shot.chosen;
                const pick = el('button', chosen ? t('In the film', '已在成片中') : t('Use this take', '用这一条'), chosen ? 'fv-rc-primary' : '');
                pick.disabled = chosen; pick.setAttribute('aria-pressed', String(chosen));
                pick.onclick = async () => {
                    pick.disabled = true;
                    if (await send(`/shots/${encodeURIComponent(shot.id)}/choose`, {take: take.take}, t('Could not pick that take.', '没能选用这一条。'))) {
                        say.textContent = t('Take changed. Join the film again to see it in the cut.', '已更换。重新剪辑后即可在成片中看到。'); say.className = 'fv-rc-pass';
                        await paint();
                    } else pick.disabled = false;
                };
                card.append(video, el('span', t('Take {n}', '第 {n} 条').replace('{n}', take.take), 'fv-rc-note'), pick);
                takes.append(card);
            }
            const again = el('div', null, 'fv-film-edit-again');
            const note = el('input'); note.type = 'text'; note.maxLength = 400;
            note.placeholder = t('What to change, for example: she looks at him, not the camera', '要改什么，例如：她看着他，而不是镜头');
            const redo = el('button', t('Film this shot again', '重拍这个镜头'));
            redo.onclick = async () => {
                redo.disabled = true;
                const body = note.value.trim() ? {note: note.value.trim()} : {};
                if (await send(`/shots/${encodeURIComponent(shot.id)}/reshoot`, body, t('Could not film it again.', '没能重拍。'))) {
                    box.remove(); onAgain();
                } else redo.disabled = false;
            };
            again.append(note, redo);
            row.append(takes, again);
            wrapOf(shot.id).append(row);
        }
        const join = el('button', t('Join the film again', '重新剪辑成片'), 'fv-rc-primary');
        join.onclick = async () => {
            join.disabled = true;
            // The order is sent only when the shots were moved: otherwise the order the film last had stands.
            const order = orderNow();
            const body = moved && order.join(' ') !== written.join(' ') ? {order} : {};
            if (await send('/finish', body, t('Could not join the film again.', '没能重新剪辑成片。'))) { box.remove(); onAgain(); }
            else join.disabled = false;
        };
        const close = el('button', t('Done', '完成'));
        close.onclick = () => { box.remove(); host.querySelector('.fv-film-live-change')?.removeAttribute('hidden'); };
        const actions = el('div', null, 'fv-film-edit-actions'); actions.append(join, close);
        box.append(actions, say);
    };
    await paint();
}

// story: words typed on Home with Film picked; they go into the chatbot instructions in place of the blank.
export async function openFilmPaste(t = (en) => en, {story = ''} = {}) {
    ensureStyle();
    const dialog = el('dialog', null, 'fv-report-card fv-film');
    // The steps along the top: Script (paste) → Check → Storyboard → Shoot; each lights as it is reached.
    const stepBar = el('ol', null, 'fv-film-steps'); stepBar.setAttribute('aria-label', t('Steps', '步骤'));
    const stepNames = [t('Script', '剧本'), t('Check', '检查'), t('Storyboard', '分镜'), t('Shoot', '拍摄')];
    const stepItems = stepNames.map(name => { const li = el('li', name); stepBar.append(li); return li; });
    const reach = (now, done = now) => stepItems.forEach((li, i) => { li.dataset.state = i < done ? 'done' : i === now ? 'now' : ''; });
    reach(0, 0);
    const cards = await agentGet(api, '/freevideo/agent/cast?kind=character&limit=200').then(r => r.json()).then(d => d.cards || []).catch(() => []);
    const steps = el('ol'); steps.style.cssText = 'margin:0 0 10px 18px;padding:0';
    for (const step of [t('Copy the instructions and paste them into Claude, ChatGPT or any chatbot, with your story and outline at the end.', '复制说明，粘贴到 Claude、ChatGPT 等聊天机器人，并在末尾写上故事和大纲。'),
                        t('Paste its whole reply below and press Check.', '把它的完整回复粘贴到下面，点“检查”。'),
                        t('Press Make the film. Eclipse shoots every shot, keeps the best take of each and joins the cut.', '点“生成影片”。Eclipse 会拍摄每个镜头，保留最好的一条并剪辑成片。')]) steps.append(el('li', step));
    const copy = el('button', t('Copy instructions for the chatbot', '复制给聊天机器人的说明'));
    copy.onclick = async () => {
        const text = filmInstructions(cards.map(card => card.name), story);
        try { await navigator.clipboard.writeText(text); copy.textContent = story ? t('Copied with your story. Paste it into the chatbot', '已连同故事一起复制，粘贴到聊天机器人') : t('Copied. Paste it into the chatbot', '已复制，粘贴到聊天机器人'); }
        catch {
            // The browser would not copy: the instructions show in a box of their own, selected for Ctrl+C, so they are
            // never mistaken for the chatbot's reply (they used to fill the reply box).
            manual.value = text; manual.hidden = false; manual.focus(); manual.select();
            copy.textContent = t('Press Ctrl+C to copy the selected text', '按 Ctrl+C 复制选中的文字');
        }
    };
    const manual = el('textarea', null, 'fv-film-manual'); manual.readOnly = true; manual.rows = 6; manual.hidden = true;
    manual.setAttribute('aria-label', t('Instructions for the chatbot', '给聊天机器人的说明'));
    const pasted = el('textarea'); pasted.rows = 10; pasted.style.width = '100%';
    // The script is code: once Check reads it, it folds away behind one line and the shots below show it in words.
    const code = el('details', null, 'fv-film-code'); code.open = true;
    const codeSummary = el('summary', t('Script', '剧本')); code.append(codeSummary, pasted);
    const foldCode = shots => { code.open = false; codeSummary.textContent = t('Show script code ({shots} shots)', '显示剧本代码（{shots} 个镜头）').replace('{shots}', String(shots)); };
    const openCode = () => { code.open = true; codeSummary.textContent = t('Script', '剧本'); };
    pasted.placeholder = t("Paste the chatbot's reply here", '把聊天机器人的回复粘贴到这里');
    const result = el('div'), say = el('p', null, 'fv-rc-note');
    const finish = finishPicker(t);
    const check = el('button', t('Check', '检查')), make = el('button', t('Make the film now', '直接生成影片'));
    const board = el('button', t('Storyboard first (recommended)', '先画分镜（推荐）'), 'fv-rc-primary');
    board.title = t('A start picture for each shot (and an end picture where something changes), so the staging is right before filming', '每个镜头先画开始画面（有变化的加结尾画面），开拍前确认站位和动作');
    let request = null, planRows = [], ends = [], sets = [];
    // Both buttons run Check first when it was skipped (they used to sit disabled with no sign why).
    board.onclick = async () => {
        if (!request) await check.onclick();
        if (!request) return;
        board.disabled = make.disabled = true;
        // The storyboard is drawing below: no gold on a button that cannot be pressed until filming can start.
        board.classList.remove('fv-rc-primary');
        make.textContent = t('Make the film from these', '用这些画面生成影片');
        reach(2, 2);
        await storyboard(result, request.screenplay, planRows, ends, t, {sets, onReady: film => { request = {...request, screenplay: film}; make.disabled = false;
            // The way on is now filming: the gold moves from Storyboard first to Make the film from these.
            board.classList.remove('fv-rc-primary'); make.classList.add('fv-rc-primary'); }});
    };
    // The user's own screen recordings, by the name the script gives them: uploaded once per dialog.
    const screenFiles = new Map();
    let useFlow = false;   // off unless ticked (Jason, 7 Dec 2026): cutaways the script didn't write are an option, not a default
    const plan = async play => {
        const response = await agentPost(api, '/freevideo/agent/drama/plan', {screenplay: play, director: 'builtin'}).catch(() => null);
        return {response, answer: response ? await response.json().catch(() => ({})) : {}};
    };
    const refuse = answer => {
        const problems = answer.error?.details?.errors || answer.errors || answer.details || [];
        say.textContent = t('The script needs a fix before it can be made. Ask the chatbot to correct these, or edit them here:', '剧本需要修改后才能生成。请让聊天机器人改正以下问题，或直接在这里修改：');
        say.className = 'fv-rc-fail';
        const list = el('ul');
        for (const problem of (Array.isArray(problems) ? problems : []).slice(0, 12)) list.append(el('li', plainProblem(problem)));
        if (!list.children.length) list.append(el('li', answer.error?.message || answer.message || t('Could not read the script.', '无法读取剧本。')));
        result.append(list);
    };
    // One file picker per screen the script names and this dialog has not uploaded yet; Check runs again once all are in.
    const askScreens = names => {
        say.textContent = names.length === 1
            ? t('The script shows one of your screen recordings. Choose the file below; Eclipse cuts it in for you.', '剧本用到一段你的屏幕录像。请在下面选择文件，Eclipse 会自动剪进去。')
            : t(`The script shows ${names.length} of your screen recordings. Choose each file below; Eclipse cuts them in for you.`, `剧本用到 ${names.length} 段你的屏幕录像。请在下面逐个选择文件，Eclipse 会自动剪进去。`);
        say.className = 'fv-rc-note';
        const list = el('ul', null, 'fv-film-screen-picks');
        for (const name of names) {
            const row = el('li', null, 'fv-film-screen-pick');
            // A themed button over the browser's own file input (kept for the keyboard and screen readers), and a drop target.
            const pick = el('input'); pick.type = 'file'; pick.accept = 'video/*,image/*';
            const button = el('label', null, 'fv-film-file'); button.append(pick, el('span', t('Choose file', '选择文件')));
            const state = el('span', t('or drop it here', '或拖到这里'), 'fv-rc-note');
            row.ondragover = event => { event.preventDefault(); row.dataset.over = 'true'; };
            row.ondragleave = () => { delete row.dataset.over; };
            row.ondrop = event => { event.preventDefault(); delete row.dataset.over; const file = event.dataTransfer?.files?.[0]; if (file && !pick.disabled) void take(file); };
            pick.onchange = () => { const file = pick.files?.[0]; if (file) void take(file); };
            const take = async file => {
                pick.disabled = true; row.dataset.state = 'busy'; state.textContent = t('Uploading…', '上传中…');
                try {
                    const uploaded = await uploadMedia(api, file, {onProgress: part => { state.textContent = t(`Uploading… ${Math.round(part * 100)}%`, `上传中… ${Math.round(part * 100)}%`); }});
                    screenFiles.set(name, uploaded.file); state.textContent = t('Ready', '已就绪'); row.dataset.state = 'done';
                    if (names.every(n => screenFiles.has(n))) await check.onclick();
                } catch (error) { state.textContent = error.message; pick.disabled = false; delete row.dataset.state; }
            };
            row.append(el('b', name), button, state); list.append(row);
        }
        result.append(list);
    };
    check.onclick = async () => {
        result.replaceChildren(); make.disabled = board.disabled = true; request = null; make.textContent = t('Make the film now', '直接生成影片'); make.classList.remove('fv-rc-primary'); board.classList.remove('fv-rc-primary');   // gold again once the script checks out
        let play;
        try { play = readFilm(pasted.value); } catch (error) { say.textContent = error.message; say.className = 'fv-rc-fail'; return; }
        play = play.screenplay || play;      // the full request shape is accepted too
        const unknown = linkCards(play, cards);
        // "end" (how a shot's last frame looks) is for the storyboard's end picture; the film format has no such field.
        ends = (play.shots || []).map(shot => { const text = typeof shot?.end === 'string' ? shot.end.trim() : ''; if (shot) delete shot.end; return text; });
        // "set" / "end_set" (the place with nobody in it) let the storyboard place the cast from their own photos.
        sets = (play.shots || []).map(shot => { const value = {start: typeof shot?.set === 'string' ? shot.set.trim() : '', end: typeof shot?.end_set === 'string' ? shot.end_set.trim() : ''};
            if (shot) { delete shot.set; delete shot.end_set; } return value; });
        // A shot that continues the one before is in the same place; scripts leave its "set" out. Without one, a
        // two-person continuing shot was drawn whole by the picture model instead of from the cast's photos (2 Dec 2026).
        (play.shots || []).forEach((shot, i) => { if (shot?.continue && i && !sets[i].start) sets[i].start = sets[i - 1].end || sets[i - 1].start; });
        // Kept by shot id: screens leave the filmed shots and cutaways join them, so places move.
        const setsById = new Map(), endsById = new Map();
        (play.shots || []).forEach((shot, i) => { if (shot?.id) { setsById.set(shot.id, sets[i]); endsById.set(shot.id, ends[i]); } });
        const missing = screenNames(play).filter(name => !screenFiles.has(name));
        if (missing.length) { askScreens(missing); return; }
        linkScreens(play, screenFiles);
        say.textContent = t('Checking…', '检查中…'); say.className = 'fv-rc-note';
        applyFinish(play, finish.value());
        let {response, answer} = await plan(play);
        if (!response?.ok) { refuse(answer); return; }
        // Story flow: pacing that fits the words and short cutaways over the joins, offered for the user to keep or drop.
        const smoother = answer.preview?.flow;
        let film = answer.request?.screenplay || play;
        if (smoother && useFlow) {
            const second = await plan(smoother.screenplay);
            if (second.response?.ok) {
                ({response, answer} = second);
                film = answer.request?.screenplay || smoother.screenplay;
                for (const row of smoother.added || []) {
                    const place = setsById.get(row.place) || {start: '', end: ''};
                    setsById.set(row.id, row.kind === 'glance' ? {start: place.start, end: ''}
                        : row.kind === 'place' ? {start: place.start ? 'A close detail of the place: ' + place.start : '', end: ''} : {start: '', end: ''});
                }
            }
        }
        sets = (film.shots || []).map(shot => setsById.get(shot.id) || {start: '', end: ''});
        ends = (film.shots || []).map(shot => endsById.get(shot.id) || '');
        const shots = answer.preview?.shots || answer.shots || [];
        const total = (film.shots || []).filter(shot => shot.over == null).reduce((sum, shot) => sum + (Number(shot.seconds) || Number(film.seconds) || 0), 0);
        // Filmed shots and cutaways counted apart: a cutaway is laid over a shot, so it adds no time to the film.
        const filmed = (film.shots || []).filter(shot => shot.over == null).length, laid = (film.shots || []).length - filmed;
        say.textContent = (laid ? t('Ready: {shots} shots and {laid} cutaways, about {seconds} seconds.', '可以生成：{shots} 个镜头和 {laid} 个插入镜头，约 {seconds} 秒。')
            : t('Ready: {shots} shots, about {seconds} seconds.', '可以生成：{shots} 个镜头，约 {seconds} 秒。'))
            .replace('{shots}', String(filmed)).replace('{laid}', String(laid)).replace('{seconds}', String(Math.round(total)));
        foldCode(filmed);   // the script steps back once it reads well, so the plan below fits on screen
        say.className = 'fv-rc-pass';
        // The film in order: each filmed shot, with the cutaways and your screens laid over it listed under it.
        const list = el('ol', null, 'fv-film-shots');
        const tag = (text, kind) => el('span', text, 'fv-film-tag' + (kind ? ' fv-film-tag-' + kind : ''));
        const extra = (kind, label, seconds, text) => {
            const row = el('li', null, 'fv-film-over'); row.dataset.kind = kind;
            row.append(tag(label, kind), seconds ? el('span', `${seconds} s`, 'fv-film-sec') : '', el('span', text, 'fv-film-what'));
            return row;
        };
        const screenName = row => { const source = typeof row.screen === 'string' ? row.screen : row.screen?.file || row.screen?.library || '';
            return [...screenFiles].find(([, file]) => file === source)?.[0] || String(source).split('/').pop(); };
        let number = 0;
        (film.shots || []).forEach((shot, i) => {
            if (shot.over != null) return;
            number += 1;
            // The cast each shot carries pictures for (the plan names them by character key).
            const people = (shots[i]?.cast || []).map(p => film.characters?.[p.character]?.name || p.character || '').filter(Boolean).join(', ');
            const item = el('li', null, 'fv-film-row');
            const head = el('div', null, 'fv-film-row-head');
            head.append(el('span', String(number), 'fv-film-num'), el('span', `${shot.seconds || film.seconds || ''} s`, 'fv-film-sec'),
                el('span', String(shot.action || shot.idea || shot.prompt || '').slice(0, 160), 'fv-film-what'));
            const tags = el('div', null, 'fv-film-tags');
            if (shot.continue) tags.append(tag(t('Continues', '接上一镜')));
            if (people) tags.append(tag(people, 'cast'));
            if (shots[i]?.ensemble) tags.append(tag(t('Faces held', '保持人脸'), 'cast'));
            if (tags.children.length) head.append(tags);
            item.append(head);
            const under = el('ul', null, 'fv-film-overs');
            for (const cut of (film.shots || []).filter(c => c.over === shot.id))
                under.append(extra('cutaway', t('Cutaway', '插入镜头'), cut.show || cut.seconds, String(cut.action || cut.idea || '').slice(0, 140)));
            for (const row of (film.screens || []).filter(r => r.over === shot.id)) {
                const when = row.line ? t(`from line ${row.line}`, `从第 ${row.line} 句开始`) : row.at != null ? t(`at ${row.at} s`, `第 ${row.at} 秒`) : t('at the end of the shot', '放在镜头结尾');
                under.append(extra('screen', t('Your screen', '你的屏幕'), row.seconds || row.show, `${screenName(row)}, ${when}. Picture only; the shot's sound plays on.`));
            }
            if (under.children.length) item.append(under);
            list.append(item);
        });
        result.append(list);
        if (smoother) {
            const box = el('div', null, 'fv-film-flow');
            const label = el('label');
            const keep = el('input'); keep.type = 'checkbox'; keep.checked = useFlow;
            label.append(keep, el('span', t('Smooth the story flow: add the cutaways listed below (optional)', '让故事更连贯：加入下列插入镜头（可选）')));
            keep.onchange = () => { useFlow = keep.checked; void check.onclick(); };
            const changes = el('ul');
            for (const change of smoother.changes || []) changes.append(el('li', change.text, 'fv-rc-note'));
            box.append(label, changes);
            box.dataset.on = String(useFlow);
            result.append(box);
        }
        // A continuing shot that asks for a new framing is usually cut by the model instead of carried on.
        const jumps = (film.shots || []).map((shot, i) => shot.continue && i > 0 && shot.framing && film.shots[i - 1].framing
            && shot.framing.trim().toLowerCase() !== film.shots[i - 1].framing.trim().toLowerCase() ? i + 1 : 0).filter(Boolean);
        if (jumps.length) result.append(el('p', t('Shot {list} continues the shot before but asks for a new framing, so the video will probably cut there. Keep the same framing and put the change in "camera" (for example "the camera pushes in to a close-up").',
            '镜头 {list} 接续上一镜，却换了景别，视频很可能会在那里切镜。请保持同样的景别，把变化写进 "camera"（例如"镜头推近到特写"）。', {list: jumps.join(', ')}).replace('{list}', jumps.join(', ')), 'fv-rc-note'));
        // What the finished film would show (voices, faces, checks that cannot run): said now, while a change is free.
        // Shots fitted to their words when planned (a long shot with a short line was filled with silent mouthing).
        const paced = Array.isArray(answer.preview?.paced) ? answer.preview.paced : [];
        if (paced.length) {
            result.append(el('p', t('Shot lengths fitted to their words:', '镜头时长已按台词调整：'), 'fv-rc-note'));
            const fitted = el('ul'); fitted.style.cssText = 'margin:2px 0 0 18px;padding:0';
            for (const row of paced.slice(0, 12)) fitted.append(el('li', String(row.text || ''), 'fv-rc-note'));
            result.append(fitted);
        }
        const warnings = Array.isArray(answer.preview?.warnings) ? answer.preview.warnings : [];
        if (warnings.length) {
            result.append(el('p', t('Before you film:', '开拍前请留意：'), 'fv-rc-note'));
            const advice = el('ul'); advice.style.cssText = 'margin:2px 0 0 18px;padding:0';
            for (const text of warnings.slice(0, 8)) advice.append(el('li', String(text), 'fv-rc-note'));
            result.append(advice);
        }
        if (unknown.length) result.append(el('p', t('Not in your cast (described from the script instead): ', '不在角色库中（按剧本描述生成）：') + unknown.join(', '), 'fv-rc-note'));
        request = {screenplay: film, director: 'builtin'}; planRows = shots; make.disabled = false; board.disabled = false; board.classList.add('fv-rc-primary');
        reach(2, 2);
    };
    make.onclick = async () => {
        if (!request) await check.onclick();
        if (!request) return;
        make.disabled = true; say.textContent = t('Starting…', '正在开始…');
        request = {...request, screenplay: applyFinish({...request.screenplay}, finish.value())};   // a pick changed after Check
        const response = await agentPost(api, '/freevideo/agent/drama/start', request).catch(() => null);
        const answer = response ? await response.json().catch(() => ({})) : {};
        if (!response?.ok) { say.textContent = answer.error?.message || answer.message || t('Could not start the film.', '没能开始影片。'); say.className = 'fv-rc-fail'; make.disabled = false; return; }
        reach(4, 4);
        say.textContent = t('The film has started. Eclipse shoots every shot, keeps the best take of each and joins the cut. You can close this page: filming carries on.', '影片已开始。Eclipse 会拍摄每个镜头，保留最好的一条并剪辑成片。可以关闭此页面，拍摄会继续。');
        say.className = 'fv-rc-pass';
        // The film is under way: the buttons that would plan or start it again step aside, and its progress shows here.
        check.hidden = board.hidden = make.hidden = true;
        if (answer.id) { earlier.replaceChildren(); follow(answer.id); }
    };
    // A started film followed on this page: how far along, then Open the film once it is joined. A pasted film belongs
    // to no Autopilot conversation, so this page is where it shows.
    // host: where the card goes (this page's answer, or the top of the page when a film started earlier is still being
    // followed). The film's id is remembered, so closing the page and opening Films again finds it.
    const follow = (identity, host = result) => {
        try { localStorage.setItem(FOLLOW_KEY, identity); } catch { /* followed while the page is open */ }
        const live = el('div', null, 'fv-film-live');
        const head = el('p', host === result ? t('Starting…', '正在开始…') : t('Your last film…', '你上一部影片…'), 'fv-film-live-head');
        const bar = el('div', null, 'fv-film-live-bar'), fill = el('i'); bar.append(fill);
        const detail = el('p', '', 'fv-film-live-detail');
        const open = el('button', t('Open the film', '打开影片'), 'fv-rc-primary fv-film-live-open'); open.hidden = true;
        // A finished film can be changed here: another take of a shot, a shot filmed again with a note, joined again.
        const change = el('button', t('Change the film', '修改影片'), 'fv-film-live-change'); change.hidden = true;
        change.onclick = () => { change.hidden = true; void filmEditor(identity, live, () => follow(identity, host), t); };
        // Delivery pack: 9:16, 4:5, 1:1 and 16:9 framed on the faces (with the film's end card), captions and a thumbnail.
        const pack = el('button', t('Delivery pack', '交付包'), 'fv-film-live-change'); pack.hidden = true;
        pack.title = t('9:16, 4:5, 1:1 and 16:9 framed on the faces, with captions (.srt) and a thumbnail, saved in the output folder under finished/pack',
            '9:16、4:5、1:1、16:9 按人脸取景，附字幕 (.srt) 和封面图，保存到输出文件夹 finished/pack');
        const packNote = el('p', '', 'fv-rc-note');
        let packFor = null;
        pack.onclick = async () => {
            if (!packFor) return;
            // The film may have been changed and joined again since this card stopped reading (a reshoot from another
            // page or tab): pack the latest cut, not the one this card saw last.
            const latest = await agentGet(api, `/freevideo/agent/v1/drama/${encodeURIComponent(identity)}`)
                .then(r => r?.ok ? r.json() : null).catch(() => null);
            const newest = (latest?.outputs || []).filter(o => o.library_id && !o.finishing).at(-1);
            if (newest) packFor = {id: newest.library_id, brand: latest.screenplay?.brand ?? packFor.brand, play: latest.screenplay ?? packFor.play};
            pack.disabled = true; packNote.className = 'fv-rc-note';
            packNote.textContent = t('Making the delivery pack… this takes a few minutes.', '正在制作交付包……需要几分钟。');
            const response = await api.fetchApi('/freevideo/export-pack', {method: 'POST', headers: {'Content-Type': 'application/json', 'X-FreeVideo-Library': '1'},
                body: JSON.stringify({id: packFor.id, brand: packFor.brand || null, ...cardChoices(packFor.play)})}).catch(() => null);
            const result = response ? await response.json().catch(() => null) : null;
            const names = [...(result?.videos || []), ...(result?.files || [])].map(v => String(v).split(/[\\/]/).pop());
            packNote.textContent = response?.ok ? t('Saved in the output folder under finished/pack: {files}', '已保存到输出文件夹 finished/pack：{files}').replace('{files}', names.join(', '))
                : (result?.error || t('Could not make the delivery pack.', '没能制作交付包。'));
            if (response?.ok && !names.some(name => name.endsWith('.srt'))) {
                packNote.textContent += ' No captions were made. No speech was detected or the speech checker is unavailable.';
            }
            packNote.className = response?.ok ? 'fv-rc-pass' : 'fv-rc-fail';
            pack.disabled = false;
        };
        // Done with it: a finished or stopped film is forgotten once seen, so the next visit starts clean.
        const forget = () => { try { if (localStorage.getItem(FOLLOW_KEY) === identity) localStorage.removeItem(FOLLOW_KEY); } catch { /* nothing kept */ } };
        // The film as an edit, cut at its shots (made when the film was joined), for titles, grading and timing in Edit.
        const edit = el('button', t('Open in the editor', '在剪辑中打开'), 'fv-film-live-change'); edit.hidden = true;
        edit.title = t('Each shot is its own part, ready for titles, colour and cuts. It is the cut before the end card.', '每个镜头是单独的一段，可加标题、调色、剪辑。这是加片尾之前的版本。');
        live.append(head, bar, detail, open, change, edit, pack, packNote);
        // A film from an earlier visit can be put away (filming itself carries on).
        if (host !== result) {
            const hide = el('button', t('Hide', '隐藏'), 'fv-film-live-hide'); hide.title = t('Stop showing this film here. Filming carries on.', '不再在这里显示这部影片，拍摄会继续。');
            hide.onclick = () => { forget(); live.remove(); };
            live.append(hide);
        }
        if (host === result) result.replaceChildren(live); else host.replaceChildren(live);
        const minutes = s => s >= 90 ? t(`about ${Math.round(s / 60)} min left`, `约剩 ${Math.round(s / 60)} 分钟`) : t('under 2 min left', '不到 2 分钟');
        const tick = async () => {
            if (!dialog.isConnected) return;
            const response = await agentGet(api, `/freevideo/agent/v1/drama/${encodeURIComponent(identity)}`).catch(() => null);
            if (response?.status === 404) { forget(); live.remove(); return; }
            const view = response?.ok ? await response.json().catch(() => null) : null;
            if (view && dialog.isConnected) {
                const p = view.progress || {}, shots = p.shots || {}, takes = p.takes || {};
                const output = (view.outputs || []).at(-1);
                fill.style.width = `${Math.round(Math.max(0, Math.min(1, p.fraction || 0)) * 100)}%`;
                live.dataset.state = view.status;
                if (host === result && (view.status === 'finished' || ['failed', 'cancelled'].includes(view.status) || view.error_en || view.stalled)) say.textContent = '';
                if (view.status === 'finished' && output) {
                    head.textContent = output.finishing ? t('Adding the end card…', '正在加片尾…')
                        : output.mastering ? t('Your film is ready. Making the larger master copy…', '影片完成了，正在制作高清母版…') : t('Your film is ready', '影片完成了');
                    if (output.master) detail.dataset.master = output.master;
                    detail.textContent = [output.report?.summary || t(`${shots.total || ''} shots, ${Math.round(output.seconds || 0)} seconds.`, `${shots.total || ''} 个镜头，${Math.round(output.seconds || 0)} 秒。`),
                        output.master ? t('Master copy saved in the output folder under finished.', '高清母版已保存在输出文件夹的 finished 中。') : ''].filter(Boolean).join(' ');
                    fill.style.width = '100%';
                    if (!output.finishing && output.library_id) {
                        const first = open.hidden;
                        open.hidden = false;
                        if (first && !live.querySelector('.fv-film-edit')) change.hidden = false;
                        packFor = {id: output.library_id, brand: view.screenplay?.brand, play: view.screenplay}; pack.hidden = false;
                        edit.hidden = false;
                        edit.onclick = async () => {
                            try { sessionStorage.setItem('fv-editor-open-work', JSON.stringify({id: output.library_id})); } catch { /* opens the last edit instead */ }
                            forget(); dialog.close();
                            try { await globalThis.FreeVideoShell?.go?.('editor'); } catch (error) { console.warn('Eclipse film edit:', error); }
                        };
                        open.onclick = async () => { forget(); dialog.close(); (await import('./library.js')).openLibrary(t, {selectedWork: output.library_id}); };
                        if (first) { dialog.addEventListener('close', forget, {once: true}); if (host === result) open.focus(); }
                        if (!output.mastering) return;   // the master copy is still being made: keep reading
                    }
                } else if (['failed', 'cancelled'].includes(view.status)) {
                    head.textContent = view.status === 'cancelled' ? t('The film was stopped', '影片已停止') : t('The film could not finish', '影片没能完成');
                    detail.textContent = view.error_en || '';
                    dialog.addEventListener('close', forget, {once: true});
                    return;
                } else if (view.error_en || view.stalled) {
                    // Stuck: say why in plain words, and which shots need another go. It keeps being read, so a fix shows.
                    head.textContent = t('The film has stopped and needs a look', '影片停下了，需要查看');
                    const redo = (view.todo || []).filter(row => row.action === 'reshoot').map(row => row.shot);
                    detail.textContent = [String(view.error_en || view.stalled?.message || '').replace(/([^.!?])$/, '$1.'), redo.length ? t(`Shots without a good take: ${redo.join(', ')}.`, `没有可用镜头：${redo.join('、')}。`) : ''].filter(Boolean).join(' ');
                    live.dataset.state = 'failed';
                } else if (view.paused) {
                    head.textContent = t('Paused', '已暂停'); detail.textContent = '';
                } else {
                    head.textContent = view.join?.state === 'running' ? t('Joining the cut…', '正在剪辑成片…') : t('Shooting your film…', '正在拍摄影片…');
                    const parts = [t(`Shots done: ${shots.completed || 0} of ${shots.total || 0}`, `已完成镜头：${shots.completed || 0} / ${shots.total || 0}`),
                        t(`takes made: ${takes.completed || 0} of ${takes.total || 0}`, `已生成：${takes.completed || 0} / ${takes.total || 0} 条`)];
                    if (Number.isFinite(p.remaining_seconds) && p.remaining_seconds > 0) parts.push(minutes(p.remaining_seconds));
                    detail.textContent = parts.join(' · ');
                }
            }
            setTimeout(tick, 4000);
        };
        void tick();
    };
    const close = el('button', t('Close', '关闭')); close.onclick = () => dialog.close();
    dialog.addEventListener('close', () => dialog.remove());
    // Trial (Settings, Films & checks): the local prompt model suggests a rewrite of each shot's action. Each one is shown
    // beside the words it replaces, with any words it left out (no rule can tell that "the key" became "a pistol"), and
    // only the ticked ones go into the script. An answer that comes back after the script was edited is thrown away.
    const enhance = el('button', t('Enhance actions (trial)', '增强动作描述（试用）')); enhance.hidden = true;
    enhance.title = t('The local prompt model suggests a rewrite of what happens in each shot. You tick the ones to use. People, clothes, framing and spoken lines stay as written.', '本地提示词模型为每个镜头里发生的事提出改写建议，由你勾选采用。人物、服装、构图和台词保持不变。');
    const lib = {'Content-Type': 'application/json', 'X-FreeVideo-Library': '1'};
    api.fetchApi('/freevideo/switches', {headers: lib}).then(r => r.json()).then(state => {
        enhance.hidden = !(state?.switches || []).some(item => item.id === 'film_enhance' && item.value === true);
    }).catch(() => {});
    const enhanceLabel = () => { enhance.textContent = t('Enhance actions (trial)', '增强动作描述（试用）'); };
    let beforeEnhance = null, afterEnhance = null;   // the script box exactly as it was, and as the rewrites left it
    const freshCheck = () => { request = null; result.replaceChildren(); };   // Check must run again on the new words
    enhance.onclick = async () => {
        if (beforeEnhance !== null) {      // Undo: the script box exactly as it was before the rewrites went in
            const edited = pasted.value !== afterEnhance;
            pasted.value = beforeEnhance; beforeEnhance = afterEnhance = null; enhanceLabel(); freshCheck();
            say.textContent = edited ? t('The script is back as it was before the rewrites. Edits made since then were undone too.', '剧本已恢复到改写前的样子，之后的修改也一并撤销了。')
                : t('The script is back as it was before the rewrites.', '剧本已恢复到改写前的样子。');
            say.className = 'fv-rc-note'; return;
        }
        const sent = pasted.value;
        let play;
        try { play = readFilm(sent); } catch (error) { say.textContent = error.message; say.className = 'fv-rc-fail'; return; }
        const whole = play.screenplay ? play : null;
        enhance.disabled = check.disabled = true; say.textContent = t('Rewriting the actions… this can take a few minutes.', '正在改写动作描述…可能需要几分钟。'); say.className = 'fv-rc-note';
        try {
            const response = await api.fetchApi('/freevideo/film/enhance', {method: 'POST', headers: lib, body: JSON.stringify({screenplay: whole ? whole.screenplay : play})});
            const answer = await response.json().catch(() => ({}));
            if (!response.ok) throw new Error(answer.error || t('Could not rewrite the script.', '没能改写剧本。'));
            if (pasted.value !== sent) throw new Error(t('The script was edited while it was being rewritten, so the rewrites were not used. Press Enhance again.', '改写期间剧本被修改了，所以没有采用改写。请再点一次增强。'));
            const rows = Array.isArray(answer.reports) ? answer.reports : [];
            const count = status => rows.filter(row => row.status === status).length;
            const asked = rows.length - count('skipped'), ready = rows.filter(row => row.status === 'changed');
            const parts = [t('{c} of {e} shots with an action line have a rewrite to read ({n} shots in all).', '{e} 个有动作描述的镜头中有 {c} 个改写可查看（共 {n} 个镜头）。')
                .replace('{c}', String(ready.length)).replace('{e}', String(asked)).replace('{n}', String(rows.length))];
            if (count('failed')) parts.push(t('The prompt model gave no usable answer for {f}.', '提示词模型没能为其中 {f} 个给出可用答案。').replace('{f}', String(count('failed'))));
            if (count('dropped')) parts.push(t('{d} broke a rule and keep their own words.', '{d} 个违反规则，保持原文。').replace('{d}', String(count('dropped'))));
            if (!ready.length) { say.textContent = parts.join(' ') + ' ' + t('Nothing was changed.', '没有改动。'); say.className = count('failed') ? 'fv-rc-fail' : 'fv-rc-note'; }
            else { say.textContent = parts.join(' ') + ' ' + t('Tick the ones to use, then press Use the ticked rewrites.', '勾选要采用的改写，然后点“采用勾选的改写”。'); }
            result.replaceChildren(); request = null;
            const list = el('ul', null, 'fv-film-enhance'), ticks = [];
            const label = {skipped: t('not sent', '未发送'), same: t('no change', '无改动'), dropped: t('kept its words', '保持原文'), failed: t('no answer', '没有答案')};
            for (const row of rows) {
                const item = el('li');
                if (row.status === 'changed') {
                    const tick = el('input'); tick.type = 'checkbox'; tick.dataset.index = String(row.index); ticks.push([tick, row]);
                    const head = el('label'); head.append(tick, el('b', ` ${row.id}`));
                    item.append(head, el('div', t('Was: ', '原文：') + row.before), el('div', t('Now: ', '改写：') + row.after));
                    if (row.lost?.length) item.append(el('div', t('Left out: ', '删去的词：') + row.lost.join(', '), 'fv-rc-note'));
                } else item.append(el('b', `${row.id}: `), document.createTextNode([label[row.status] || row.status, row.reason].filter(Boolean).join(', ')));
                list.append(item);
            }
            result.append(list);
            if (!ready.length) return;
            const all = el('button', t('Tick all', '全选')), use = el('button', t('Use the ticked rewrites', '采用勾选的改写'), 'fv-rc-primary');
            all.onclick = () => { for (const [tick] of ticks) tick.checked = true; };
            use.onclick = () => {
                if (pasted.value !== sent) { say.textContent = t('The script was edited after the rewrites were made, so they were not used. Press Enhance again.', '改写之后剧本被修改了，所以没有采用。请再点一次增强。'); say.className = 'fv-rc-fail'; return; }
                const picked = ticks.filter(([tick]) => tick.checked).map(([, row]) => row);
                if (!picked.length) { say.textContent = t('Tick at least one rewrite first.', '请先勾选至少一个改写。'); say.className = 'fv-rc-note'; return; }
                const copy = readFilm(sent), film = copy.screenplay || copy;   // a fresh copy of what was sent; everything else stays as pasted
                for (const row of picked) if (film.shots?.[row.index]?.action === row.before) film.shots[row.index].action = row.after;
                beforeEnhance = sent;
                pasted.value = afterEnhance = JSON.stringify(copy, null, 2);
                openCode(); freshCheck();
                say.textContent = t('Put {n} rewrites into the script. Read them, then press Check. Undo enhance puts the script back exactly as it was.', '已把 {n} 个改写放进剧本。请查看后点“检查”。“撤销增强”会把剧本完全恢复原样。').replace('{n}', String(picked.length));
                say.className = 'fv-rc-note';
                enhance.textContent = t('Undo enhance', '撤销增强');
            };
            const row = el('div', null, 'fv-rc-actions'); row.append(all, use); result.append(row);
        } catch (error) { say.textContent = error.message; say.className = 'fv-rc-fail'; }
        finally { enhance.disabled = check.disabled = false; }
    };
    const actions = el('div', null, 'fv-rc-actions'); actions.append(check, board, make, enhance, close);
    copy.className = 'fv-rc-primary';
    // One gold button at a time: Copy leads until a reply is pasted, then the way on (Storyboard first) does.
    pasted.addEventListener('input', () => { openCode(); const has = !!pasted.value.trim(); copy.classList.toggle('fv-rc-primary', !has); if (!make.classList.contains('fv-rc-primary')) board.classList.toggle('fv-rc-primary', has); pasted.rows = 10; });
    board.classList.remove('fv-rc-primary');   // gold once there is a reply to storyboard (Copy leads until then)
    pasted.addEventListener('input', () => reach(pasted.value.trim() ? 1 : 0, pasted.value.trim() ? 1 : 0), {passive: true});
    // A film started from this page earlier and not yet seen through: its progress leads the page.
    const earlier = el('div', null, 'fv-film-earlier');
    dialog.append(el('p', t('Film', '影片'), 'fv-film-kicker'), el('h2', t('From a story to a finished cut', '从故事到成片')), earlier, stepBar, steps, copy, manual, code, finish.row, say, result, actions);

    // Inside a view (Create, under the side menu) the film is a page of its own: the top bar and the side menu stay
    // usable and another place closes it. Without a view it covers the window as before.
    const host = globalThis.FreeVideoShell?.viewDialog?.() || null;
    if (host?.open) {
        dialog.dataset.fvEmbedded = 'true'; host.append(dialog); dialog.show();
        const hostClosed = () => dialog.close();
        host.addEventListener('close', hostClosed, {once: true});
        dialog.addEventListener('close', () => host.removeEventListener('close', hostClosed), {once: true});
        dialog.tabIndex = -1; dialog.focus({preventScroll: true});
        dialog.addEventListener('keydown', event => { if (event.key === 'Escape' && !event.defaultPrevented) { event.preventDefault(); dialog.close(); } });
    } else { document.body.append(dialog); dialog.showModal(); }
    // From Home: the story is already in the instructions; copying them is the one step before the chatbot.
    if (story) {
        say.textContent = t('Your story is in the instructions. Press Copy, paste them into Claude or ChatGPT, then paste its whole reply below.', '你的故事已写进说明。点“复制”，粘贴到 Claude 或 ChatGPT，再把它的完整回复粘贴到下面。');
        say.className = 'fv-rc-note'; copy.focus();
    }
    let followed = null; try { followed = localStorage.getItem(FOLLOW_KEY); } catch { /* none kept */ }
    if (followed) follow(followed, earlier);
}
