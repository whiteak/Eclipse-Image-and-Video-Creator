// The words of one scene, in the layout MiniMax H3 expects for what the scene holds (1 Jan 2027). The scene form
// (scene_form.js) collects the parts; this file only writes them, so scripts/test_scene_prompt.mjs can check it alone.
//
// Layouts: nobody -> H3's three sections (with its first-frame line when a picture opens the shot); one person -> the
// Create prompt with an @ mention; two to four -> the Ensemble window's plain names, which that window turns into
// <Subject N> with the faces, the summary and the retention lines.

const LOCKED = 'locked-off tripod camera';
export const LOOKS = ['Live-action film look', '2D animation', '3D animation', 'Claymation', 'Watercolour', 'Vintage film look'];
export const SIZES = ['Close-up', 'Medium shot', 'Wide shot'];
export const HEIGHTS = ['eye level', 'a low angle', 'a high angle'];
export const LENSES = ['35mm lens', '50mm lens', '85mm lens'];
export const CAMERAS = ['', 'pushes in', 'pulls out', 'pans left', 'pans right', 'tilts up', 'tilts down', 'trucks left', 'trucks right', 'arcs around the subject'];
export const MAX_PEOPLE = 4, MAX_LINES = 4;

const PLACED = /^(?:at|in|on|by|beside|near|outside|inside|under|behind|next|along|against|around|between|over|aboard|within|beneath|across|among)\b/i;
const CJK = /[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]/;
const ENDS = /[.!?。！？…]$/;
const clean = value => String(value ?? '').replace(/\s+/g, ' ').trim();
const phrase = value => clean(value).replace(/[.。,，;；\s]+$/, '');
const upper = text => text.charAt(0).toUpperCase() + text.slice(1);
// Only a small first word is put in lower case; "London street" keeps its capital.
const lower = text => /^(?:a|an|the)\b/i.test(text) || PLACED.test(text) || /^\w+ly\b/.test(text) ? text.charAt(0).toLowerCase() + text.slice(1) : text;
const sentence = text => { const words = upper(clean(text)); return !words || ENDS.test(words) ? words : words + (CJK.test(words) ? '。' : '.'); };
const join = parts => parts.filter(Boolean).join(' ');
const pad = (value, size) => String(value).padStart(size, '0');
const clock = ms => `${pad(Math.floor(ms / 60000), 2)}:${pad(Math.floor(ms / 1000) % 60, 2)}.${pad(ms % 1000, 3)}`;
const escaped = text => text.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');

// How a line sounds, as words after "says": "warm and quiet" -> "in a warm and quiet voice".
function manner(value) {
    const how = phrase(value).replace(/[:<>]/g, ',');
    if (!how) return '';
    if (/^(?:in|with|like|as)\b/i.test(how) || /^\w+ly\b/i.test(how) || CJK.test(how)) return ' ' + lower(how);
    const words = lower(how).replace(/^an?\s+/i, ''), article = /^[aeiou]/i.test(words) ? 'an' : 'a';
    return ` in ${article} ${words}${/\b(?:voice|tone|whisper|accent)\b/i.test(words) ? '' : ' voice'}`;
}
// Where the people are: words that start like a place ("at a counter") join the sentence, others get their own.
const place = value => { const words = phrase(value); return !words ? ['', ''] : PLACED.test(words) ? [' ' + lower(words), ''] : ['', `The setting is ${lower(words)}.`]; };

// Left, then right, then the centre: Eclipse reads each side from the words right after the name (agent/screen.py).
function standing(people, where) {
    const at = side => people.filter(person => person.side === side).map(person => person.name);
    const [left] = at('left'), [right] = at('right'), centre = at('centre');
    if (!centre.length) return `${left} is on the left and ${right} is on the right${where}.`;
    const middle = `${centre.join(' and ')} ${centre.length > 1 ? 'are' : 'is'} between them in the centre`;
    return `${left} is on the left, ${right} is on the right, and ${middle}${where}.`;
}

// values: {people: [{name, side, handle}], picture: bool, place, look, action, lines: [{who, how, words}], size, height,
// lens, camera, amplitude, speed, sound, music, seconds}. `language(words)` names the language of a spoken line.
// Returns {route: 'create' | 'ensemble', text, problems: [{field, needed, code, ...}]}; the form words the problems.
export function buildScene(values, language = () => 'English') {
    const people = (values.people || []).filter(person => clean(person.name)).slice(0, MAX_PEOPLE).map(person => ({...person, name: clean(person.name)}));
    const seconds = Number(values.seconds) || 10, group = people.length > 1, problems = [];
    const action = clean(values.action), where = phrase(values.place), look = phrase(values.look);
    if (!where && !action) problems.push({field: 'place', needed: true, code: 'empty'});
    if (group && !values.picture) problems.push({field: 'picture', needed: true, code: 'picture'});
    if (group && (people.filter(p => p.side === 'left').length !== 1 || people.filter(p => p.side === 'right').length !== 1)) problems.push({field: 'people', needed: true, code: 'sides'});
    const lines = (people.length ? values.lines || [] : []).slice(0, MAX_LINES)
        .map(line => ({...line, words: clean(line.words).replace(/^["\u201c\u300c]+|["\u201d\u300d]+$/g, '').replace(/[<>]/g, '').trim()}))
        .filter(line => line.words && people.some(person => person.name === clean(line.who)));
    const spoken = lines.reduce((sum, {words}) => sum + (CJK.test(words) ? (words.match(new RegExp(CJK, 'g')) || []).length / 2 : words.split(' ').length), 0);
    if (spoken > seconds * 2) problems.push({field: 'lines', needed: false, code: 'long', words: Math.round(spoken), limit: Math.floor(seconds * 2)});

    // The shot: size, height, lens and camera.
    const medium = values.size === 'Medium shot';
    const size = medium && people.length === 2 ? 'Medium two-shot' : medium && group ? 'Medium group shot' : phrase(values.size) || 'Medium shot';
    const camera = phrase(values.camera), move = camera && [values.amplitude && `with ${values.amplitude} amplitude`, values.speed && `at ${values.speed} speed`].filter(Boolean).join(' ');
    const shot = [size + (phrase(values.height) ? ` at ${phrase(values.height)}` : ''), phrase(values.lens), camera ? '' : LOCKED].filter(Boolean).join(', ') + '.'
        + (camera ? ` The camera ${camera}${move ? ' ' + move : ''}.` : '');
    const sounds = `overall_soundscape: ${sentence(values.sound) || 'Soft room tone.'}\n\nnon_diegetic_music: ${/^(?:n\/?a\.?)?$/i.test(clean(values.music)) ? 'N/A' : sentence(values.music)}`;

    if (!people.length) {
        const opening = values.picture
            ? join([`[Shot 1] ${look ? look + ', the' : 'The'} shot opens on <Picture 1>, keeping its people, clothes, light and layout.`, sentence(where)])
            : join([`[Shot 1] ${look ? look + (where ? ', ' + lower(where) : '') : upper(where)}`.trimEnd() + (look || where ? '.' : '')]);
        const first = values.picture ? 'For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n' : '';
        return {route: 'create', problems, text: `${first}integrated_multimodal_description: ${join([opening, shot, sentence(action)])}\n\n${sounds}`};
    }

    // One person is mentioned with @, so their pictures travel with the prompt; several go by plain name.
    const said = person => group ? person.name : '@' + (person.handle || person.name);
    let happens = sentence(action);
    if (!group && happens) happens = happens.replace(new RegExp(`(?<![\\w@])${escaped(people[0].name)}(?!\\w)`, 'g'), () => said(people[0]));
    const others = person => !group ? '' : people.length === 2 ? `${said(people.find(p => p !== person))} listens with lips closed.` : 'Everyone else listens with lips closed.';
    const numbers = new Map(), talk = [];
    lines.forEach((line, index) => {
        const person = people.find(p => p.name === clean(line.who)), previous = lines[index - 1];
        if (!numbers.has(person.name)) numbers.set(person.name, numbers.size + 1);
        const at = index ? `At ${clock(Math.round(index * seconds * 1000 / lines.length))}, same framing, ` : '';
        const verb = previous && clean(previous.who) !== person.name ? 'replies' : 'says';
        const words = ENDS.test(line.words) ? line.words : line.words + (CJK.test(line.words) ? '。' : '.');
        talk.push(join([`${at}${said(person)} (S${numbers.get(person.name)}) ${verb}${manner(line.how)}: <d>[${language(words)}] ${words}</d>`,
            'Exactly as the voice stops, the lips close and stay closed.', others(person)]));
    });
    const [joined, apart] = place(where);
    const top = group ? join([standing(people, joined), apart, look && sentence(look)]) : join([look && sentence(look), apart]);
    const faces = group ? `${people.length === 2 ? 'Both stay' : 'Everyone stays'} turned three-quarters toward the camera, so ${people.length === 2 ? 'both faces are' : 'every face is'} clearly seen.`
        : `${said(people[0])} is ${joined ? joined.trim() + ', ' : ''}${joined ? 'face ' : ''}turned toward the camera.`;
    const text = (top ? top + '\n' : '') + `[Shot 1] ${join([shot, faces, happens, ...talk])}\n\n${sounds}`;
    return {route: group ? 'ensemble' : 'create', text, problems};
}

// Two people never share a side: whoever takes one hands their old side to the person who had it.
export function seat(people, index, side) {
    const next = people.map(person => ({...person})), taken = side === 'centre' ? -1 : next.findIndex((person, at) => at !== index && person.side === side);
    if (taken >= 0) next[taken].side = next[index].side;
    next[index].side = side;
    return arrange(next);
}
// Everyone has a side: one left, one right, the rest in the centre.
export function arrange(people) {
    const next = people.map(person => ({...person, side: ['left', 'right', 'centre'].includes(person.side) ? person.side : ''}));
    for (const side of ['left', 'right']) {
        const there = next.filter(person => person.side === side);
        there.slice(1).forEach(person => { person.side = ''; });
        if (!there.length) { const free = next.find(person => !person.side) || next.find(person => person.side === 'centre'); if (free) free.side = side; }
    }
    next.forEach(person => { person.side ||= 'centre'; });
    return next;
}
