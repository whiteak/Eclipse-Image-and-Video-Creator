// Storyboard for a pasted film: a start picture for each shot that does not continue another (and an end picture
// where the script says how the shot ends), drawn by the picture model with the cast's photos; the user redoes any,
// then every shot starts from its picture (freevideo_engine/storyboard.py, drama shot "first" / "last").
import { api } from '../../scripts/api.js';
import { presetWords } from './look_presets.js';

const el = (tag, text, cls) => { const e = document.createElement(tag); if (text != null) e.textContent = text; if (cls) e.className = cls; return e; };
const library = {'Content-Type': 'application/json', 'X-FreeVideo-Library': '1'};
const SIZES = {'9:16': [832, 1472], '16:9': [1472, 832], '1:1': [1088, 1088], '4:5': [960, 1200], '3:4': [960, 1280], '4:3': [1280, 960]};
const firstSentence = text => (String(text || '').match(/^[^.!?]*[.!?]/) || [String(text || '')])[0].trim();

let token = null;
// A bare code from the picture service, said in words (a fresh token that still reads 'reload' means the service is not up).
const WORDS = {reload: 'The picture service is not running. Restart Eclipse, then press Redo start.',
    setup_required: 'The picture engine is not set up yet. Open Settings, Models and press Check and install, then press Redo start.'};
const said = (code, fallback) => WORDS[code] || (code ? `${fallback} (${code})` : fallback);
// An error that reached the page as a bare code ("reload") is said in words too.
const plain = text => WORDS[String(text || '').trim()] || text;
async function freshToken() {
    const info = await (await api.fetchApi('/freevideo/image-gen')).json().catch(() => ({}));
    if (!info.token) throw new Error(info.message_en || said(info.error, 'The picture service did not answer.'));
    return info.token;
}
async function picture(prompt, images, [width, height], seed) {
    if (!token) token = await freshToken();
    const post = (action, body) => api.fetchApi('/freevideo/image-gen/' + action, {method: 'POST', headers: {'Content-Type': 'application/json', 'X-FreeVideo-Image': token}, body: JSON.stringify(body)})
        .then(r => r.json().then(v => ({ok: r.ok, ...v})));
    let job = await post('generate', {model: 'minimax-h3-image', prompt, width, height, images, seed});
    if (job.error === 'reload') {   // Eclipse restarted and gave the picture service a new token: fetch it once and retry
        token = await freshToken();
        job = await post('generate', {model: 'minimax-h3-image', prompt, width, height, images, seed});
    }
    if (!job.job) throw new Error(job.message_en || said(job.error, 'The picture could not start.'));
    for (;;) {
        await new Promise(r => setTimeout(r, 2500));
        const state = await post('status', {job: job.job});
        if (state.phase === 'complete') return state.file;
        if (state.phase === 'failed' || state.phase === 'cancelled') throw new Error(state.message_en || said(state.error, 'The picture failed.'));
    }
}

// The words for one picture: the shot's look and start (or end), each person's look, and which pictures show whom.
// The opening words of every storyboard picture: a clean present-day digital photograph (Jason, 6 Dec 2026: the videos
// looked 80s; "film still" pulled pictures toward an old print, and the video starts from these pictures).
// A clear start (Jason, 6 Dec 2026: "let the prompt guide the look"): no look words of its own; the script's style sets it.
const STILL = 'Photoreal frame.';
// The same test as drama.close_framed: a close-up or chest-up framing, not a medium shot from the waist.
export const closeFramed = framing => (/\b(extreme close[- ]?up|close[- ]?up|head and shoulders|head-and-shoulders|tight shot)\b/i.test(framing || '')
    && !/medium shot/i.test(framing || '')) || /\b(medium close[- ]?up|chest[- ]?up)\b/i.test(framing || '');
function describe(play, shot, people, photos, {end = null, offset = 0, moment = null} = {}) {
    const parts = [STILL, presetWords(play)].filter(Boolean);
    if (end) parts.push('The same place, camera position, framing and light as <Picture 1>.');
    if (shot.framing) parts.push(shot.framing + '.');
    if (play.style) parts.push(play.style + '.');
    parts.push(end ? 'Now: ' + end : (moment || firstSentence(shot.action || shot.idea || shot.prompt)));
    if (!end) parts.push('Show exactly this first moment, nothing that happens later in the shot.');
    let n = offset;
    for (const key of people) {
        const person = play.characters?.[key] || {}, name = person.name || key;
        const mine = photos[key] || [];
        const tags = mine.map(() => `<Picture ${++n}>`);
        parts.push(`${name}${person.look ? ': ' + person.look : ''}${tags.length ? `; face exactly as in ${tags.join(' and ')}` : ''}.`);
    }
    return parts.join(' ');
}

// Fills `host` with the storyboard and resolves with the film's screenplay using the approved pictures.
// sets[i] = {start, end}: the script's "set" / "end_set" lines (the place with nobody in it). With one, and every person
// in the picture on a cast card, the picture is a composite: the set drawn empty, each person cut from their own photo
// and placed (freevideo_engine/storyboard.py compose), which holds faces on video; otherwise the people are drawn.
export async function storyboard(host, play, rows, ends, t, {onReady, sets = []}) {
    host.replaceChildren(el('p', t('Drawing the storyboard: a start picture for each shot (and an end picture where the script says how it ends). Redo any that is wrong.', '正在画分镜：每个镜头一张开始画面（剧本写明结尾的再加一张结尾画面）。不满意的可以重画。'), 'fv-rc-note'));
    const size = SIZES[play.aspect] || SIZES['9:16'];
    const cardIds = [...new Set(Object.values(play.characters || {}).map(p => p?.card).filter(c => typeof c === 'string'))];
    const cast = cardIds.length ? await (await api.fetchApi('/freevideo/storyboard/cast', {method: 'POST', headers: library, body: JSON.stringify({cards: cardIds})})).json() : {};
    const castPhotos = cast;   // (a shot's own "cast" list shadows the name below)
    // Which shots stand in one set (storyboard.set_plan): shots of one scene share the set drawn for the first of them,
    // even after a cut (11 Dec 2026: a wide shot and the wide shot after its close-ups stood in two different rooms).
    const setPlan = await api.fetchApi('/freevideo/storyboard/set-plan', {method: 'POST', headers: library,
        body: JSON.stringify({play, sets: (play.shots || []).map((_, i) => (sets[i] || {}).start || '')})})
        .then(r => r.json()).then(v => v.plan || []).catch(() => []);
    const sceneSides = {};  // set_plan key -> {card id: x}: where the first two-person composite of the scene placed people
    const sceneSets = {};   // set_plan key -> {set, setReference, shot}: the set drawn for the scene, reused after cuts
    const photosFor = keys => Object.fromEntries(keys.map(key => [key, (cast[play.characters?.[key]?.card]?.photos || []).slice(0, 2)]));
    // A character's name as the script's sentences use it ("the waiter" -> "waiter"), and the sentences naming them.
    const bare = key => String(play.characters?.[key]?.name || key).toLowerCase().replace(/^(the|a|an)\s+/, '');
    const named = (key, text) => new RegExp(`\\b${bare(key).replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}\\b`, 'i').test(String(text || ''));
    const sentencesOf = (key, text) => String(text || '').split(/(?<=[.!?;])\s+/).filter(part => named(key, part)).join(' ');
    const board = el('div'); board.className = 'fv-film-board'; board.style.cssText = 'display:grid;grid-template-columns:repeat(auto-fill,minmax(150px,1fr));gap:10px;max-height:52vh;overflow:auto';
    host.append(board);
    const frames = {};   // shot index -> {start: {frame, reference}, end: {frame}}
    // The picture reader's check (people, hands, placing, clothes, pose) of every drawn picture, asked for with a button
    // once the board is drawn: it uses the graphics card, so it does not run between pictures.
    const readable = new Map();   // "shot:kind" -> {frame, cards, people, words, note}
    const read = el('button', t('Check pictures (hands, clothes, pose)', '检查画面（手、服装、姿势）')); read.disabled = true; read.style.cssText = 'margin:6px 0';
    read.title = t('Has the picture reader look at every storyboard picture before filming. Takes a few seconds per picture.', '拍摄前让读图模型检查每张分镜。每张几秒钟。');
    read.onclick = async () => {
        read.disabled = true;
        for (const row of readable.values()) {
            row.note.style.color = ''; row.note.textContent = t('Checking…', '检查中…');
            try {
                const found = await (await api.fetchApi('/freevideo/storyboard/look', {method: 'POST', headers: library,
                    body: JSON.stringify({frame: row.frame, cards: row.cards, people: row.people, words: row.words})})).json();
                if (found.error) { row.note.textContent = plain(found.error); if (!found.flags) break; }
                else if (found.flags?.length) { row.note.style.color = '#e0a030'; row.note.textContent = found.flags.map(f => f.text).join(' '); }
                else row.note.textContent = t('Looks right.', '看起来没问题。');
            } catch (error) { row.note.textContent = plain(error.message); break; }
        }
        read.disabled = false;
    };
    host.append(read);
    const jobs = [];
    // A shot that continues the one before carries only one small picture of each person, and with two or more cast
    // members both faces drift (0.41-0.59 against 0.65-0.82 in the shot it continued, 2 Dec 2026). Such a shot is made as
    // a shot of its own: it gets a storyboard picture and the model that holds several faces.
    const apart = i => Boolean(play.shots?.[i]?.continue) && (rows[i]?.cast || []).map(p => p.character)
        .filter(key => typeof play.characters?.[key]?.card === 'string').length >= 2;
    (play.shots || []).forEach((shot, i) => {
        if (shot.continue && !apart(i)) return;      // a continuing shot starts from the shot before it
        const people = (rows[i]?.cast || []).map(p => p.character).filter(Boolean);
        const cell = el('div'); cell.className = 'fv-film-shot'; cell.style.cssText = 'border:1px solid var(--border-color,#444);border-radius:8px;padding:6px;font-size:12px';
        // Filmed shots numbered as the plan above numbers them; a cutaway says which shot it is laid over.
        const filmedNumber = j => (play.shots || []).slice(0, j + 1).filter(s => s.over == null).length;
        const host = shot.over != null ? (play.shots || []).findIndex(s => s.id === shot.over) : -1;
        const title = el('div', null, 'fv-film-shot-title');
        title.append(el('span', shot.over != null ? (host >= 0 ? t(`Cutaway over ${filmedNumber(host)}`, `插入到镜头 ${filmedNumber(host)}`) : t('Cutaway', '插入镜头')) : String(filmedNumber(i)), shot.over != null ? 'fv-film-shot-cut' : 'fv-film-num'),
            el('span', String(shot.action || shot.idea || '').replace(/^A close detail of the place, nobody in it: (.)/, (_, c) => c.toUpperCase()).replace(/^(.{0,80})\s.*$/s, (whole, cut) => whole.length > 80 ? cut.replace(/[,;:.]$/, '') + '…' : whole)));
        cell.append(title);
        const make = (kind) => {
            // The frame keeps the film's shape while it waits, so the board does not jump as pictures arrive.
            const box = el('div'); const img = el('img'); img.style.cssText = `width:100%;border-radius:6px;display:block;margin-top:4px;background:#111;aspect-ratio:${size[0]}/${size[1]};object-fit:cover`;
            img.alt = ''; img.onerror = () => img.removeAttribute('src');
            const say = el('div', t('Waiting…', '等待中…'), 'fv-film-shot-say'); const redo = el('button', kind === 'start' ? t('Redo start', '重画开始') : t('Redo end', '重画结尾'));
            // What this picture must show, in words the user can correct before a redo ("she is outside; the door is closed").
            const words = el('textarea'); words.rows = 3; words.style.cssText = 'width:100%;font-size:11px;margin-top:4px';
            const setText = (sets[i] || {})[kind] || '';
            words.value = setText || (kind === 'start' ? firstSentence(shot.action || shot.idea || shot.prompt) : ends[i]);
            words.title = t('What this picture shows. Change it, then press Redo.', '这张画面要表现的内容。修改后点重画。');
            const look = el('div'); look.style.cssText = 'font-size:11px';
            // Says what the words are: the place drawn empty (the cast is placed into it), or what the picture shows.
            const wordsLabel = el('label', setText ? t('The place, with nobody in it', '场景（无人）') : t('What this picture shows', '画面内容'), 'fv-film-shot-label');
            redo.disabled = true; box.append(el('b', kind === 'start' ? t('Start', '开始') : t('End', '结尾')), img, wordsLabel, words, say, look, redo);
            let seed = 1000 + i * 10 + (kind === 'end' ? 5 : 0);
            // Each kept picture is face-checked before any film is shot from it: a film cannot look more like someone
            // than its first frame, and an extra figure in the picture is an extra figure in the take.
            let drawn = 0;
            const inspect = async (frame, cards, count) => {
                const mine = drawn;
                try {
                    const found = await (await api.fetchApi('/freevideo/storyboard/check', {method: 'POST', headers: library,
                        body: JSON.stringify({frame, cards, people: count})})).json();
                    if (mine !== drawn || !found.faces) return;
                    const scores = found.faces.filter(f => typeof f.score === 'number' && !f.small).map(f => `${f.name} ${f.score.toFixed(2)}`).join(', ');
                    if (found.warnings?.length) { say.style.color = '#e0a030'; say.textContent = found.warnings.join(' ') + ' ' + t('Redo it before filming.', '请在拍摄前重画。'); }
                    else if (scores) say.textContent = t(`Faces: ${scores}.`, `人脸：${scores}。`);
                } catch { /* the check is advice: without it the picture stands as before */ }
            };
            const offer = (frame, cards, count, moment) => { readable.set(`${i}:${kind}`, {frame, cards, people: count, words: moment, note: look}); read.disabled = false; };
            // Where each person stood in the picture before this one: this shot's start picture for its end picture,
            // the shot before for a shot that continues it. People swapped sides between two shots of one table.
            const shotBefore = () => {       // the nearest drawn shot this one continues: its index, or -1
                if (!play.shots[i]?.continue) return -1;
                for (let j = i - 1; j >= 0; j -= 1) {
                    if (frames[j]?.start?.sides) return j;
                    if (!play.shots[j]?.continue) return -1;
                }
                return -1;
            };
            const sidesBefore = () => {
                if (kind === 'end') return frames[i]?.start?.sides;
                const j = shotBefore();
                return j < 0 ? undefined : (frames[j].end || frames[j].start).sides;
            };
            const draw = async () => {
                drawn += 1; say.style.color = ''; look.textContent = ''; readable.delete(`${i}:${kind}`);
                redo.disabled = true; say.textContent = t('Drawing…', '绘制中…');
                try {
                    // The start picture shows who is there at the first moment (named in the action's first sentence);
                    // the end picture shows everyone in the shot.
                    const opening = firstSentence(shot.action || shot.idea || shot.prompt).toLowerCase();
                    const opens = people.filter(key => opening.includes(String(play.characters?.[key]?.name || key).toLowerCase()));
                    // Only when someone comes into the shot does it open on fewer people: a shot whose first sentence is
                    // about the waiter still has the couple at their table from its first frame (2 Dec 2026).
                    const arrival = /\b(enters?|arrives?|walks? in|comes? in|steps? in|appears?|joins?|approach(es)?|returns?)\b/i.test(String(shot.action || shot.idea || ''));
                    const present = kind === 'start' && opens.length && arrival ? opens : people;
                    const photos = photosFor(present), faces = present.flatMap(key => photos[key]);
                    const carded = present.filter(key => typeof play.characters?.[key]?.card === 'string');
                    // One person with a LoRA Studio recipe: the shot is filmed from their LoRA with no picture, in a tall film
                    // as in a wide one. A tall film used to start from their approved still on its grey studio backdrop, and
                    // four of five such shots opened on the backdrop and morphed into the set over 1.2-1.7 s (3 Dec 2026);
                    // the engine no longer starts film shots from it. In a wide film a lone cast member's shot drawn as
                    // pictures went to the model that takes no LoRA, and in a wide doorway shot her face read as somebody
                    // else for 7 of 8 seconds (0.19-0.23); her own LoRA with no picture passed (0.72) (2 Dec 2026).
                    const lone = people.length === 1 && carded.length === 1;
                    // A close or chest-up shot of one cast member starts from a chest-up picture of them in the place,
                    // filmed with their LoRA and face picture (drama.cast_references first_lora; Jason chose this, 7 Dec
                    // 2026): from words alone every chest-up test came out hips- or knees-up.
                    if (lone && kind === 'start' && closeFramed(shot.framing)) {
                        const key = carded[0], mine = castPhotos[play.characters[key].card] || {}, name = play.characters[key].name || key;
                        // Only the face picture: the outfit photo is full length, and the picture drew her full length.
                        const refs = (mine.photos || []).slice(0, 1);
                        const parts = [STILL, presetWords(play), `${shot.framing}.`, 'The frame runs from mid-chest to just above the head; nothing below the chest is in the picture.'];
                        if (play.style) parts.push(play.style + '.');
                        if (setText) parts.push(`The place: ${setText}.`);
                        parts.push(firstSentence(shot.action || shot.idea || shot.prompt), 'Show exactly this first moment.');
                        if (refs.length) parts.push(`${name}: face exactly as in <Picture 1>.`);
                        // What a chest-up frame shows of the card's wardrobe (storyboard.card_photos close_wear).
                        const wear = String(mine.close_wear ?? '').trim().replace(/^(wearing|wears|in)\s+/i, '').replace(/[.\s]+$/, '');
                        if (wear) parts.push(`${name} wears ${wear}.`);
                        parts.push('A calm, natural expression, mouth closed; the film plays any smile or laugh.');
                        const file = await picture(parts.filter(Boolean).join(' '), refs, size, seed);
                        // Kept cut to chest-up around her face: the picture model draws "chest-up" wider (7 Dec 2026).
                        const kept = await (await api.fetchApi('/freevideo/storyboard/keep', {method: 'POST', headers: library, body: JSON.stringify({file, crop: 'chest'})})).json();
                        if (!kept.frame) throw new Error(kept.error || 'The picture was not kept.');
                        frames[i] = {...frames[i], start: kept};
                        img.src = api.apiURL('/view?' + new URLSearchParams({filename: kept.frame.split('/').pop(), subfolder: kept.frame.split('/').slice(0, -1).join('/'), type: 'input'}));
                        say.textContent = t(`Chest-up start, filmed with ${name}'s LoRA.`, `胸部以上开始画面，用${name}的LoRA拍摄。`);
                        void inspect(kept.frame, [play.characters[key].card], 1);
                        offer(kept.frame, [play.characters[key].card], 1, firstSentence(shot.action || shot.idea || shot.prompt));
                        redo.disabled = false; seed += 1; check();
                        return;
                    }
                    if (lone && kind === 'end' && closeFramed(shot.framing)) {
                        frames[i] = {...frames[i], noEnd: true};   // the LoRA carries the shot on from its chest-up start
                        say.textContent = t('No end picture: this shot is filmed from the LoRA look, which holds the face.', '不画结尾画面：此镜头用LoRA拍摄以保持人脸。');
                        check();
                        return;
                    }
                    if (lone && castPhotos[play.characters[carded[0]].card]?.still) {
                        frames[i] = {own: true};
                        say.textContent = kind === 'start'
                            ? t(`Starts from ${play.characters[carded[0]].name || carded[0]}'s own LoRA look, no picture needed.`, `用${play.characters[carded[0]].name || carded[0]}自己的LoRA开始，无需画面。`)
                            : t('No end picture: this shot is filmed from the LoRA look, which holds the face.', '不画结尾画面：此镜头用LoRA拍摄以保持人脸。');
                        check();
                        return;
                    }
                    // Two or more cast members in a close-up or medium shot are filmed from their cards and the words,
                    // with no picture: the same shots came out with real depth and matching light where the picture gave
                    // a pasted-in look, at equal or better face scores (close-up 0.70-0.72 and 0.77-0.81; medium first
                    // take 0.73 and 0.82 against one pass in six with a picture; Jason chose both, 3 Dec 2026). Wide
                    // shots keep their picture, where placing people matters most.
                    // A shot with someone without a cast card (a waiter) goes without a picture too: its composite pasted
                    // three cut-outs in a row ("looks awful"), and from words alone the same shot was one natural moment
                    // with one waiter (Jason chose this, 3 Dec 2026).
                    if (carded.length >= 2 && /\b(close|medium)/i.test(shot.framing || '') && !/\bwide/i.test(shot.framing || '')) {
                        frames[i] = {own: true};
                        say.textContent = kind === 'start'
                            ? t('No picture: a close-up or medium shot of two or more cast members is filmed from their cast cards, which looks more natural.', '不画画面：多人特写或中景直接用角色卡拍摄，更自然。')
                            : t('No end picture for this shot.', '此镜头不画结尾画面。');
                        check();
                        return;
                    }
                    if (setText && carded.length && present.every(key => typeof play.characters?.[key]?.card === 'string' || typeof play.characters?.[key]?.look === 'string')) {
                        // Composite: the set drawn empty (from the words box), then the cast placed from their photos.
                        if (kind === 'end' && !frames[i]?.start) throw new Error(t('Draw the start picture first.', '请先画开始画面。'));
                        // The framing's people words ("two-shot", "full figures") made the picture model draw strangers
                        // into the set (29 Nov 2026), so only its camera distance is kept, and the set is called deserted.
                        const camera = (shot.framing || '').replace(/\b(two[- ]shot|full[- ]figures?|figures?|waist[- ]up|over[- ]the[- ]shoulder)\b/gi, '')
                            .replace(/\s*,(\s*,)+/g, ',').replace(/^[\s,]+|[\s,]+$/g, '');
                        const whole = String(shot.action || shot.idea || shot.prompt || '');
                        const moment = kind === 'start' ? firstSentence(whole) : ends[i];
                        // People with no cast card (a waiter, a passer-by) cannot be placed from a photo, and were left out
                        // or had their part given to a cast member (James held the waiter's menu, 2 Dec 2026): they are
                        // drawn into the set by the picture model, and the cast is placed beside them.
                        const extras = Object.keys(play.characters || {}).filter(key => typeof play.characters[key]?.card !== 'string'
                            && named(key, kind === 'start' && !arrival ? whole : moment));
                        const parts = [extras.length ? STILL : STILL + ' A deserted place, before anyone arrives.', presetWords(play)].filter(Boolean);
                        if (kind === 'end') parts.push('The same place, camera position, framing and light as <Picture 1>.');
                        if (camera) parts.push(camera + ' of the place.');
                        if (play.style) parts.push(play.style + '.');
                        parts.push(words.value.trim());
                        if (extras.length) {
                            for (const key of extras) parts.push(`${bare(key)}: ${play.characters[key].look || 'a person'}. ${sentencesOf(key, whole) || moment}`);
                            parts.push(`${extras.length === 1 ? 'That person is' : 'They are'} the only ${extras.length === 1 ? 'person' : 'people'} in the picture; the rest of the place is still, with empty chairs and open space ready for other actors.`);
                        } else parts.push('The place is deserted and still: empty furniture, empty floor, open space ready for actors.');
                        // A shot that continues another stands in that shot's own set picture: drawn again from the same
                        // words, the wall and window came out different (2 Dec 2026). Changed words draw a new one.
                        const before = kind === 'start' ? shotBefore() : -1;
                        const sameWords = !extras.length && words.value.trim() === setText;
                        // After a cut, a shot of the same scene stands in the scene's set too (set_plan); a redo of the
                        // shot that drew it, or changed words, draws a new one, which becomes the scene's set.
                        const key = setPlan[i]?.key, scene = key && sceneSets[key];
                        const sceneSet = kind === 'start' && sameWords && scene && scene.shot !== i ? scene : null;
                        const earlier = before >= 0 && sameWords ? (frames[before].end || frames[before].start) : sceneSet;
                        const set = earlier?.set || await picture(parts.join(' '), kind === 'end' ? [frames[i].start.setReference] : [], size, seed);
                        const setKept = earlier?.setReference ? {reference: earlier.setReference} : await (await api.fetchApi('/freevideo/storyboard/keep', {method: 'POST', headers: library, body: JSON.stringify({file: set})})).json();
                        const cast = carded.map(key => [play.characters[key].card, play.characters[key].name || key]);
                        // The moment's words, with the sentences that name a cast member the moment does not (a shot that
                        // opens on the waiter still seats Scarlett and James as its second sentence says).
                        // Someone seated in the shot this one continues is still seated unless these words move them: a
                        // laugh at the table was drawn with both people standing (2 Dec 2026).
                        const SITS = /\b(sit|sits|sitting|seated|sat)\b/i, MOVES = /\b(stands?|standing|rises?|gets? up|walks?|leaves?|runs?|steps?|kneels?|lies|lying)\b/i;
                        const earlierWords = before >= 0 ? String(play.shots[before].action || play.shots[before].idea || '') : '';
                        const stay = carded.filter(key => SITS.test(sentencesOf(key, earlierWords)) && !SITS.test(sentencesOf(key, whole)) && !MOVES.test(sentencesOf(key, whole) || whole))
                            .map(key => `${play.characters[key].name || key} is seated.`);
                        const placing = [moment, ...carded.filter(key => !named(key, moment)).map(key => sentencesOf(key, whole)), ...stay]
                            .filter((part, at, all) => part && all.indexOf(part) === at).join(' ');
                        // Each person drawn in this moment's pose from their card photos, on a studio backdrop, then
                        // cut out: card photos stand straight with arms down, and the film kept that stiff pose.
                        const poses = {};
                        const pose = async (key, poseSeed) => {
                            const card = play.characters[key].card, mine = castPhotos[card] || {}, refs = [...(mine.photos || []).slice(0, 1), ...(mine.front ? [mine.front] : [])];
                            if (!refs.length) return;
                            const name = play.characters[key].name || key;
                            // Only this person's part of the moment: a sentence naming both drew extra people (29 Nov 2026).
                            // Everyone else in the script, with or without a card: their part is not this person's.
                            const others = Object.keys(play.characters || {}).filter(k => k !== key).map(bare);
                            const sits = /\b(sit|sits|sitting|seated|sat)\b/i.test(sentencesOf(key, placing));
                            // A sentence about somebody else alone is left out whole: "The waiter arrives, holding menus"
                            // gave "holding menus" to both people at the table, who each then held one (2 Dec 2026).
                            const has = (part, who) => part.toLowerCase().includes(String(who).toLowerCase());
                            const mine_words = placing.split(/(?<=[.!?;])\s+/).filter(sentence => has(sentence, name) || !others.some(o => has(sentence, o)))
                                .flatMap(sentence => sentence.split(/[;,.]|\band\b/)).map(part => part.trim()).filter(part => part
                                && (has(part, name) || !others.some(o => has(part, o))))
                                .join(', ').replace(/\bboth\b/gi, '')
                                // Words for being with someone drew a second person into the pose, who was then placed
                                // with it: two Jameses beside one Scarlett (2 Dec 2026).
                                .replace(/\b(side[- ]by[- ]side|shoulder[- ]to[- ]shoulder|arm[- ]in[- ]arm|hand[- ]in[- ]hand|together|as a couple|as a pair|next to each other|beside each other|close to each other|facing each other)\b/gi, '')
                                // A face drawn mid-laugh does not read as the person (0.35 against 0.84 calm), and the film
                                // can look no more like them than its first frame: the picture smiles, the film laughs.
                                // Even a light smile cost 0.15 (0.62-0.71 against 0.82-0.84 with the card's own face).
                                .replace(/\b(bursts? out laughing|laugh(s|ing)?( out loud| loudly)?|shout(s|ing)?|scream(s|ing)?|yell(s|ing)?|sob(s|bing)?|cr(ies|ying)|gasp(s|ing)?|smil(es?|ing)( warmly| softly| faintly| back)?|grin(s|ning)?)\b/gi, '')
                                .replace(/\s*,(\s*,)+/g, ',').replace(/^[\s,]+|[\s,]+$/g, '').replace(/\s+/g, ' ').trim() || `${name} stands`;
                            say.textContent = t(`Posing ${name}…`, `正在为${name}摆姿势…`);
                            poses[card] = await picture([sits ? 'Photoreal full-length studio photo of one person seated on a plain low stool, on a plain light grey backdrop, soft even light, head to shoes in the frame.'
                                : 'Photoreal full-length studio photo of one person on a plain light grey backdrop, soft even light, head to shoes in the frame.',
                                refs.length > 1 ? `<Picture 1> shows ${name}'s face, <Picture 2> their body and clothes.` : `<Picture 1> shows ${name}.`,
                                'Exactly the same face, hair, body, clothes, shoes and accessories.',
                                // Named too: from the pictures alone a pose redraw dropped Ava's blazer (29 Nov 2026).
                                // The card's own wardrobe words come before the script's "look": a script that said "a
                                // black coat over a black dress" put Scarlett in a blazer in the two-person shots while her
                                // close-ups wore the card's leather dress, and gave James a tie (2 Dec 2026).
                                ...(mine.wear || play.characters[key].look ? [`${name}: ${mine.wear || play.characters[key].look}; every item worn exactly as listed, nothing added.`] : []),
                                `${name}'s pose: ${mine_words}.`,
                                // The moment's words speak of everyone ("each holding a glass", "they raise their glasses"):
                                // one person then held two glasses, and a table with a third glass was drawn beside the
                                // other and placed into the shot with him (2 Dec 2026).
                                'The face keeps the calm, neutral expression it has in <Picture 1>, mouth closed, eyes open, turned toward the camera: the film itself plays any smile, laugh or tears.',
                                `This is one person: where the words say "each", "both" or "they", ${name} alone does it, holding at most one of any thing. No table, chair back, furniture or other object stands in the photo: only ${name}${sits ? ', the stool' : ''} and what ${name} holds.`,
                                sits ? `A relaxed, natural, candid seated pose: sitting upright and easy on the stool with both feet on the floor, shoulders loose, hands resting loosely in the lap, a calm neutral face. ${name} is the only person in the photo, alone on the plain grey backdrop, seated on their own.`
                                    : `A relaxed, natural, candid pose: weight on one leg, shoulders loose, arms bent and hands doing something, a calm neutral face. ${name} is the only person in the photo, alone on the plain grey backdrop, standing on their own.`].join(' '),
                                refs, [832, 1472], poseSeed);
                        };
                        for (const key of carded) await pose(key, seed);
                        say.textContent = t('Drawing…', '绘制中…');
                        const compose = async () => (await api.fetchApi('/freevideo/storyboard/compose', {method: 'POST', headers: library,
                            body: JSON.stringify({set, cast, framing: shot.framing || '', action: placing, size, poses, others: extras.map(bare), sides: sidesBefore() || (key && sceneSides[key]) || undefined,
                                // What the script says of each person, so a tall man stands taller than a small woman.
                                looks: Object.fromEntries(carded.map(key => [play.characters[key].card, play.characters[key].look || ''])),
                                heights: Object.fromEntries(carded.filter(key => Number.isFinite(play.characters[key].height_cm)).map(key => [play.characters[key].card, play.characters[key].height_cm]))})})).json();
                        let kept = await compose();
                        // The picture model sometimes stands a person the words seat (a standing James beside a seated
                        // Scarlett, 2 Dec 2026): that pose is drawn once more, then the picture is put together again.
                        const upright = carded.filter(key => (kept.standing || []).includes(play.characters[key].card));
                        if (kept.frame && upright.length) {
                            for (const key of upright) await pose(key, seed + 500);
                            say.textContent = t('Drawing…', '绘制中…');
                            kept = await compose();
                        }
                        if (!kept.frame) throw new Error(kept.error || 'The picture was not made.');
                        frames[i] = {...frames[i], [kind]: {...kept, set, setReference: setKept.reference}};
                        if (kind === 'start' && key && !extras.length && !earlier) sceneSets[key] = {set, setReference: setKept.reference, shot: i};
                        // People keep their sides through the scene after a cut, not only along a "continue" chain.
                        if (key && cast.length >= 2 && kept.sides && !sceneSides[key]) sceneSides[key] = kept.sides;
                        const name = kept.frame.split('/').pop();
                        img.src = api.apiURL('/view?' + new URLSearchParams({filename: name, subfolder: kept.frame.split('/').slice(0, -1).join('/'), type: 'input'}));
                        say.textContent = earlier && earlier === sceneSet ? t(`Same set as shot ${filmedNumber(sceneSet.shot)}.`, `与镜头 ${filmedNumber(sceneSet.shot)} 同一场景。`) : '';
                        redo.disabled = false; seed += 1; check();
                        void inspect(kept.frame, cast.map(c => c[0]), cast.length + extras.length); offer(kept.frame, cast.map(c => c[0]), cast.length + extras.length, placing);
                        return;
                    }
                    let prompt, images;
                    if (kind === 'start') { prompt = describe(play, shot, present, photos, {moment: words.value.trim()}); images = faces; }
                    else {
                        if (!frames[i]?.start) throw new Error(t('Draw the start picture first.', '请先画开始画面。'));
                        prompt = describe(play, shot, present, photos, {end: words.value.trim() || ends[i], offset: 1}); images = [frames[i].start.reference, ...faces];
                    }
                    const file = await picture(prompt, images, size, seed);
                    const kept = await (await api.fetchApi('/freevideo/storyboard/keep', {method: 'POST', headers: library, body: JSON.stringify({file})})).json();
                    if (!kept.frame) throw new Error(kept.error || 'The picture was not kept.');
                    frames[i] = {...frames[i], [kind]: kept};
                    img.src = api.apiURL('/view?' + new URLSearchParams({filename: file.split('/').pop(), subfolder: file.split('/').slice(0, -1).join('/'), type: 'output'}));
                    say.textContent = '';
                    if (carded.length) void inspect(kept.frame, carded.map(key => play.characters[key].card), present.length);
                    offer(kept.frame, carded.map(key => play.characters[key].card), present.length, kind === 'start' ? firstSentence(shot.action || shot.idea || shot.prompt) : ends[i]);
                } catch (error) { say.textContent = plain(error.message); }
                redo.disabled = false; seed += 1; check();
            };
            redo.onclick = () => void draw();
            jobs.push(draw);
            return box;
        };
        cell.append(make('start'));
        if (ends[i]) cell.append(make('end'));
        board.append(cell);
    });
    const check = () => {
        const wanted = (play.shots || []).map((shot, i) => (shot.continue && !apart(i)) || frames[i]?.own ? true : Boolean(frames[i]?.start) && (!ends[i] || Boolean(frames[i]?.end) || Boolean(frames[i]?.noEnd)));
        if (wanted.every(Boolean)) onReady(filmWith());
    };
    // The film: each shot starts (and ends) on its approved pictures; shots with two or more cast members get three
    // takes, so the director can keep the one whose faces come out best.
    const filmWith = () => {
        const film = JSON.parse(JSON.stringify(play));
        // A scene with no written sides gets the sides its first two-person picture placed people on, in words, so the
        // single shots of the scene look toward each other (drama.single_eye_line, 11 Dec 2026).
        film.shots.forEach((shot, i) => {
            const sides = sceneSides[setPlan[i]?.key], scene = shot.scene;
            if (!sides || typeof scene !== 'string' || (film.blocking && typeof film.blocking[scene] === 'string' && film.blocking[scene].trim())) return;
            const placed = Object.keys(play.characters || {}).filter(k => Number.isFinite(sides[play.characters[k]?.card]))
                .sort((a, b) => sides[play.characters[a].card] - sides[play.characters[b].card]);
            if (placed.length < 2) return;
            film.blocking = {...(film.blocking || {}), [scene]: `${play.characters[placed[0]].name || placed[0]} stands on the left, ${play.characters[placed[placed.length - 1]].name || placed[placed.length - 1]} on the right.`};
        });
        film.shots.forEach((shot, i) => {
            if (apart(i)) delete shot.continue;
            // A shot filmed without a picture (a close-up from the person's own LoRA) is told its place in words, or
            // the model makes up a room: two close-ups of one restaurant scene came out in other rooms (2 Dec 2026).
            const first = setPlan[i]?.first;
            const place = (sets[i] || {}).start || (first != null ? (sets[first] || {}).start : '');
            if (place && !frames[i]?.start && !shot.continue && !(shot.continuity && shot.continuity.set))
                // Said twice over for a close-up: its background is small and soft, and the person's LoRA put its own room there
                // (a blue city-window room behind two close-ups of a restaurant scene, 3 Dec 2026).
                shot.continuity = {...(shot.continuity || {}), set: `The place: ${place.replace(/[.\s]+$/, '')}. Everything seen behind and around the people is this same place and nowhere else, in the same light`};
            // A shot filmed without a picture keeps people on the sides they had in the nearest picture before it, in
            // words, so two people do not swap seats between a wide shot and its close-up.
            const carded = (rows[i]?.cast || []).map(p => p.character).filter(key => typeof play.characters?.[key]?.card === 'string');
            if (frames[i]?.own && carded.length >= 2 && !shot.blocking) {
                let sides = null;
                for (let j = i - 1; j >= 0 && !sides; j -= 1) sides = (frames[j]?.end || frames[j]?.start)?.sides || null;
                const placed = sides && carded.filter(key => Number.isFinite(sides[play.characters[key].card]))
                    .sort((a, b) => sides[play.characters[a].card] - sides[play.characters[b].card]);
                if (placed && placed.length === carded.length)
                    shot.blocking = `${play.characters[placed[0]].name || placed[0]} is on the left of the picture, ${play.characters[placed[placed.length - 1]].name || placed[placed.length - 1]} on the right.`;
            }
            if (frames[i]?.start) shot.first = {file: frames[i].start.frame};
            if (frames[i]?.end && !frames[i]?.own) shot.last = {file: frames[i].end.frame};
            if (rows[i]?.ensemble || (rows[i]?.cast || []).length >= 2) shot.takes = Math.max(shot.takes || 0, 3);
        });
        return film;
    };
    for (const job of jobs) await job();   // one picture at a time: they share the graphics card
}
