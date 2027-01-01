import { expect, test } from '@playwright/test';
import { mkdir } from 'node:fs/promises';
import { fileURLToPath } from 'node:url';

// The scene form (web/scene_form.js): one form, and the right prompt and place for nobody, one person and several.
const nav = (page, name) => page.getByRole('navigation', { name: 'Eclipse', exact: true }).getByRole('button', { name, exact: true }).last();
const form = page => page.getByRole('dialog', { name: 'Build a scene', exact: true });
const ensemble = page => page.getByRole('dialog').filter({ has: page.getByRole('heading', { name: 'Ensemble shot' }) });
const folder = fileURLToPath(new URL('./screenshots/', import.meta.url));
const PNG = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAEAAAABgCAIAAAAip+O/AAAAgUlEQVR42u3TAQ0AMAgDwRXmXzKZjZEcDj49kuRsvltVuwO6W4AAPyAAIYQQsgBCFhCAkACEEELIAghZQABCAhBCCCELIGQBAQgJQAghhCyAkAUEICQAIYQQsgBCFhCAkACEEELIAghZQABCAhBCCCELIGQBAQgJQAihzy4zszrgAcLOB2nUSjFcAAAAAElFTkSuQmCC', 'base64');
const NAMES = ['Anna', 'Ben', 'Cara', 'Dev', 'Eve'];

async function shot(page, name) { await mkdir(folder, { recursive: true }); await page.screenshot({ path: folder + name + '.png', animations: 'disabled' }); }

async function cast(request) {
    const { csrf } = await (await request.get('/api/freevideo/agent/session')).json(), headers = { 'X-FreeVideo-CSRF': csrf };
    const { cards } = await (await request.get('/api/freevideo/agent/cast?kind=character&limit=200', { headers })).json();
    for (const name of NAMES) {
        if (cards.some(card => card.name === name)) continue;
        const upload = await request.post('/api/upload/image', { multipart: { image: { name: `${name}.png`, mimeType: 'image/png', buffer: PNG }, type: 'input' } });
        const file = (await upload.json()).name;
        const made = await request.post('/api/freevideo/agent/cast', { headers, data: { kind: 'character', name, images: [{ media: file, label: 'front' }] } });
        expect(made.ok(), await made.text()).toBe(true);
    }
}

async function openForm(page) {
    await cast(page.request);
    await page.goto('/?freevideo=launch&freevideo_lang=en');
    await expect(nav(page, 'Video')).toBeVisible({ timeout: 60_000 });
    await nav(page, 'Video').click();
    await expect(page.getByRole('combobox', { name: 'Prompt', exact: true })).toBeVisible();
    await page.getByRole('button', { name: 'Build a scene', exact: true }).click();
    await expect(form(page)).toBeVisible();
    return form(page);
}
const pick = (dialog, name) => dialog.locator('.fv-ens-pick', { hasText: name }).click();
// What the model would be sent: the video node's prompt as ComfyUI queues it.
const sent = page => page.evaluate(async () => {
    const { output } = await window.app.graphToPrompt();
    return Object.values(output).find(node => node.class_type === 'FreeVideoGenerate').inputs.text;
});
const media = page => page.evaluate(async () => {
    const { output } = await window.app.graphToPrompt();
    const node = Object.values(output).find(entry => entry.class_type === 'FreeVideoMedia');
    return JSON.parse(node?.inputs.assets || '[]').filter(row => row.enabled !== false).map(row => [row.role, row.cast?.name || '']);
});

test('a place, then one person, reach the model in the right layout', async ({ page }) => {
    const errors = []; page.on('pageerror', error => errors.push(String(error)));
    let dialog = await openForm(page);
    await dialog.getByRole('button', { name: 'Use this scene' }).click();
    await expect(dialog.getByRole('status')).toHaveText('Write where the scene is, or what happens in it.');
    await dialog.getByLabel('Where, and the light').fill('A harbour at dusk');
    await dialog.getByRole('combobox', { name: /^Camera move/ }).selectOption('pushes in');
    await dialog.getByLabel('Seconds').fill('8');
    await expect(dialog.getByLabel('Your look')).toBeHidden(); await expect(dialog.getByLabel('Move speed')).toBeVisible();
    await shot(page, '10-scene-place');
    await dialog.getByRole('button', { name: 'Use this scene' }).click();
    await expect(dialog).toBeHidden();
    await expect.poll(() => sent(page)).toBe('integrated_multimodal_description: [Shot 1] Live-action film look, a harbour at dusk. Medium shot at eye level, 50mm lens. '
        + 'The camera pushes in with small amplitude at slow speed.\n\noverall_soundscape: Soft room tone.\n\nnon_diegetic_music: N/A');

    await page.getByRole('button', { name: 'Build a scene', exact: true }).click(); dialog = form(page);
    await expect(dialog.getByLabel('Where, and the light')).toHaveValue('A harbour at dusk');   // remembered
    await expect(dialog.getByLabel('Seconds')).toHaveValue('8');
    await pick(dialog, 'Anna');
    await dialog.getByRole('button', { name: 'Add a spoken line' }).click();
    await dialog.getByLabel('How it sounds').fill('warm, quiet');
    await dialog.getByLabel('The exact words').fill('You came back');
    await dialog.getByText('See the prompt').click();
    await shot(page, '11-scene-one-person');
    await dialog.getByRole('button', { name: 'Use this scene' }).click();
    await expect(dialog).toBeHidden();
    await expect.poll(() => sent(page)).toMatch(/^subject_definitions: <Subject 1> is Anna.*<Picture 1> shows its appearance\.\n\nLive-action film look\.[^]*<Subject 1> \(S1\) says in a warm, quiet voice: <d>\[English\] You came back\.<\/d>/);
    await shot(page, '12-create-one-person');

    // Nobody again: Anna steps out of the references.
    await page.getByRole('button', { name: 'Build a scene', exact: true }).click(); dialog = form(page);
    await pick(dialog, 'Anna');
    await dialog.getByRole('button', { name: 'Use this scene' }).click();
    await expect.poll(() => sent(page)).toMatch(/^integrated_multimodal_description:/);
    expect(await media(page)).toEqual([]);

    // A picture opens the shot.
    await page.getByRole('button', { name: 'Build a scene', exact: true }).click(); dialog = form(page);
    await dialog.locator('input[type=file]').setInputFiles({ name: 'start.png', mimeType: 'image/png', buffer: PNG });
    await dialog.getByRole('button', { name: 'Use this scene' }).click();
    await expect.poll(() => sent(page)).toMatch(/^For the target video, at 0\.00 seconds into the target video, <Picture 1> \(from \[Shot 1\]\) is fully referenced\.\n\nintegrated_/);
    expect(await media(page)).toEqual([['first', '']]);
    expect(errors).toEqual([]);
});

test('two people go to the Ensemble window with everything filled in', async ({ page }) => {
    const errors = []; page.on('pageerror', error => errors.push(String(error)));
    let asked = null;
    await page.route('**/freevideo/ensemble', route => { asked = route.request().postDataJSON(); return route.fulfill({ status: 400, body: 'stopped by the test' }); });
    const dialog = await openForm(page);
    await pick(dialog, 'Anna'); await pick(dialog, 'Ben');
    await dialog.getByLabel('Side for Anna').selectOption('right');
    await expect(dialog.getByLabel('Side for Ben')).toHaveValue('left');
    await dialog.getByLabel('Where, and the light').fill('at a quiet cafe counter');
    await dialog.getByLabel('Seconds').fill('10');   // Create keeps the length of the scene before
    await dialog.getByLabel('What happens').fill('Ben lowers his eyes');
    for (const [index, words] of ['You came back.', 'I promised, Anna.'].entries()) {
        await dialog.getByRole('button', { name: 'Add a spoken line' }).click();
        await dialog.getByLabel('The exact words').nth(index).fill(words);
    }
    await dialog.getByRole('button', { name: 'Continue to the Ensemble shot' }).click();
    await expect(dialog.getByRole('status')).toHaveText('Two or more people need a starting picture with everyone in place.');
    await dialog.locator('input[type=file]').setInputFiles({ name: 'cafe.png', mimeType: 'image/png', buffer: PNG });
    await dialog.evaluate(node => { node.scrollTop = 0; }); await shot(page, '13-scene-two-people');
    await dialog.evaluate(node => { node.scrollTop = node.scrollHeight; }); await shot(page, '14-scene-two-people-end');
    await dialog.getByRole('button', { name: 'Continue to the Ensemble shot' }).click();
    const next = ensemble(page);
    await expect(next).toBeVisible();
    await expect(next.getByLabel('Seed')).toHaveValue('');
    await next.getByLabel('Seed').fill('1234');
    await next.getByLabel('Prompt style').selectOption('short');
    await shot(page, '15-ensemble');
    await next.getByRole('button', { name: 'Make the shot' }).click();
    await expect.poll(() => asked).not.toBeNull();
    expect(asked).toMatchObject({ seed: 1234, layout: 'short', takes: 2 });
    expect(asked.width / asked.height).toBeCloseTo(2 / 3, 1);   // the picture's own shape
    expect(asked.cards).toHaveLength(2); expect(asked.opening).toMatch(/\.png$/); expect(asked.camera).toBeUndefined(); expect(asked.interaction).toBeUndefined();
    expect(asked.prompt).toMatch(/^Ben is on the left and Anna is on the right at a quiet cafe counter\./);
    expect(asked.prompt).toContain('At 00:05.000, same framing, Ben (S2) replies: <d>[English] I promised, Anna.</d>');
    expect(errors).toEqual([]);
});

test('four people is the limit, and the form fits a phone', async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await cast(page.request);
    await page.goto('/?freevideo=launch&freevideo_lang=en');
    const open = page.getByRole('button', { name: 'Build a scene', exact: true });
    await expect(async () => { if (!await open.isVisible()) await page.getByRole('button', { name: 'Video', exact: true }).last().click({ timeout: 2000 }); await expect(open).toBeVisible({ timeout: 2000 }); }).toPass({ timeout: 60_000 });
    await open.click();
    const dialog = form(page);
    for (const name of NAMES) await pick(dialog, name);
    await expect(dialog.getByRole('status')).toHaveText('Four people is the limit. Three or fewer hold faces best.');
    await expect(dialog.locator('.fv-scene-seat')).toHaveCount(4);
    const sides = await dialog.locator('.fv-scene-seat select').evaluateAll(all => all.map(one => one.value));
    expect(sides).toEqual(['left', 'right', 'centre', 'centre']);
    await dialog.getByRole('button', { name: 'Add a spoken line' }).click();
    expect(await dialog.evaluate(node => node.scrollWidth <= node.clientWidth + 1)).toBe(true);
    await shot(page, '16-scene-phone');
});
