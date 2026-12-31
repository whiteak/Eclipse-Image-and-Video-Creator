import assert from 'node:assert/strict';
import test from 'node:test';
import {buildScene, arrange, seat} from '../web/scene_prompt.js';
import {language} from '../web/timed_prompt.js';
import {blanks} from '../web/recipes.js';

const BASE = {look: 'Live-action film look', size: 'Medium shot', height: 'eye level', lens: '50mm lens', camera: '', sound: 'Quiet cafe room tone', seconds: 10};
const PAIR = [{name: 'Anna', side: 'left'}, {name: 'Ben', side: 'right'}];
const LINES = [{who: 'Anna', how: 'warm, quiet', words: 'You came back.'}, {who: 'Ben', how: 'in a low, steady voice', words: 'I promised I would'}];
const made = values => buildScene({...BASE, ...values}, language);
const codes = result => result.problems.map(problem => [problem.code, problem.needed]);

test('a place with nobody in it', () => {
    const {route, text, problems} = made({place: 'A harbour at dusk', action: 'boats rock gently', camera: 'pushes in', amplitude: 'small', speed: 'slow', size: 'Wide shot', sound: '', music: ''});
    assert.equal(route, 'create'); assert.deepEqual(problems, []);
    assert.equal(text, 'integrated_multimodal_description: [Shot 1] Live-action film look, a harbour at dusk. Wide shot at eye level, 50mm lens. '
        + 'The camera pushes in with small amplitude at slow speed. Boats rock gently.\n\noverall_soundscape: Soft room tone.\n\nnon_diegetic_music: N/A');
});

test('a picture brought to life', () => {
    const {route, text} = made({picture: true, action: 'The woman lifts her gaze.'});
    assert.equal(route, 'create');
    assert.ok(text.startsWith('For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n'
        + 'integrated_multimodal_description: [Shot 1] Live-action film look, the shot opens on <Picture 1>, keeping its people, clothes, light and layout. Medium shot'));
});

test('one person is mentioned, so their pictures travel with the prompt', () => {
    const {route, text, problems} = made({people: [{name: 'Anna', side: 'left'}], place: 'at a counter', action: 'Anna lifts her gaze', lines: [LINES[0]]});
    assert.equal(route, 'create'); assert.deepEqual(problems, []);
    assert.equal(text, 'Live-action film look.\n[Shot 1] Medium shot at eye level, 50mm lens, locked-off tripod camera. @Anna is at a counter, face turned toward the camera. '
        + '@Anna lifts her gaze. @Anna (S1) says in a warm, quiet voice: <d>[English] You came back.</d> Exactly as the voice stops, the lips close and stay closed.'
        + '\n\noverall_soundscape: Quiet cafe room tone.\n\nnon_diegetic_music: N/A');
});

export const TWO = 'Anna is on the left and Ben is on the right at a quiet cafe counter, evening. Live-action film look.\n'
    + '[Shot 1] Medium two-shot at eye level, 50mm lens, locked-off tripod camera. Both stay turned three-quarters toward the camera, so both faces are clearly seen. '
    + 'Ben lowers his eyes, then looks at her. Anna (S1) says in a warm, quiet voice: <d>[English] You came back.</d> Exactly as the voice stops, the lips close and stay closed. '
    + 'Ben listens with lips closed. At 00:05.000, same framing, Ben (S2) replies in a low, steady voice: <d>[English] I promised I would.</d> '
    + 'Exactly as the voice stops, the lips close and stay closed. Anna listens with lips closed.\n\noverall_soundscape: Quiet cafe room tone.\n\nnon_diegetic_music: N/A';
test('two people', () => {
    const {route, text, problems} = made({people: PAIR, picture: true, place: 'at a quiet cafe counter, evening', action: 'Ben lowers his eyes, then looks at her.', lines: LINES});
    assert.equal(route, 'ensemble'); assert.deepEqual(problems, []); assert.equal(text, TWO);
});

test('three and four people: left, right, then the centre', () => {
    const three = made({people: [{name: 'Cara', side: 'centre'}, {name: 'Ben', side: 'right'}, {name: 'Anna', side: 'left'}], picture: true, place: 'a bar', lines: LINES.slice(0, 1)}).text;
    assert.ok(three.startsWith('Anna is on the left, Ben is on the right, and Cara is between them in the centre. The setting is a bar. Live-action film look.\n[Shot 1] Medium group shot'), three);
    assert.match(three, /Everyone stays turned.*Everyone else listens with lips closed\./s);
    const four = made({people: [...PAIR, {name: 'Cara', side: 'centre'}, {name: 'Dev', side: 'centre'}], picture: true, place: 'at a bar'}).text;
    assert.ok(four.startsWith('Anna is on the left, Ben is on the right, and Cara and Dev are between them in the centre at a bar.'), four);
});

test('lines are spread over the shot and a speaker keeps their number', () => {
    const {text} = made({people: PAIR, picture: true, place: 'at a bar', seconds: 9, lines: [LINES[1], LINES[0], {who: 'Ben', how: 'softly', words: '\u201cGood\u201d'}, {who: 'Ben', words: ''}]});
    assert.deepEqual([...text.matchAll(/(\w+) \((S\d)\) (\w+)/g)].map(m => m.slice(1).join(' ')), ['Ben S1 says', 'Anna S2 replies', 'Ben S1 replies']);
    assert.deepEqual([...text.matchAll(/At (\S+),/g)].map(m => m[1]), ['00:03.000', '00:06.000']);
    assert.match(text, /replies softly: <d>\[English\] Good\.<\/d>/);
});

test('empty fields leave no gaps', () => {
    for (const values of [{place: 'a pier'}, {action: 'Rain falls'}, {people: PAIR, picture: true, place: 'on a pier'}, {people: PAIR.slice(0, 1), action: 'Anna waves'}, {picture: true, action: 'Rain falls'}]) {
        const {text} = made({look: '', sound: '', lens: '', height: '', ...values});
        assert.doesNotMatch(text, / {2}|\.\.| [.,]|undefined|null|\n /, text);
    }
});

test('what stops a scene and what only advises', () => {
    assert.deepEqual(codes(made({})), [['empty', true]]);
    assert.deepEqual(codes(made({people: PAIR, place: 'at a bar'})), [['picture', true]]);
    assert.deepEqual(codes(made({people: [PAIR[0], {name: 'Ben', side: 'left'}], picture: true, place: 'at a bar'})), [['sides', true]]);
    assert.deepEqual(codes(made({people: PAIR.slice(0, 1), place: 'at a bar', seconds: 5, lines: [{who: 'Anna', words: 'one two three four five six seven eight nine ten eleven'}]})), [['long', false]]);
});

test('other languages keep their tag and their full stop', () => {
    assert.match(made({people: PAIR.slice(0, 1), place: 'at a bar', lines: [{who: 'Anna', words: '你回来了'}]}).text, /<d>\[Chinese\] 你回来了。<\/d>/);
});

test('names keep their capitals', () => {
    assert.match(made({place: 'London street, rain'}).text, /look, London street, rain\./);
});

test('taking a side swaps with whoever had it', () => {
    const people = arrange([{name: 'A'}, {name: 'B'}, {name: 'C'}]);
    assert.deepEqual(people.map(p => p.side), ['left', 'right', 'centre']);
    assert.deepEqual(seat(people, 2, 'left').map(p => p.side), ['centre', 'right', 'left']);
    assert.deepEqual(seat(people.slice(0, 2), 0, 'right').map(p => p.side), ['right', 'left']);
    assert.deepEqual(arrange(people.slice(1)).map(p => p.side), ['right', 'left']);
});

test('Tab stops at the parts to replace, not at the marks of the model', () => {
    const text = '[Shot 1] [Who] says: <d>[English] [Your line]</d> [Shot 2] [where: a bar]';
    assert.deepEqual(blanks(text).map(([a, b]) => text.slice(a, b)), ['[Who]', '[Your line]', '[where: a bar]']);
});
