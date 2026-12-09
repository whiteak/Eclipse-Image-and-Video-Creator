import { expect, test } from '@playwright/test';
import { mkdir } from 'node:fs/promises';
import { spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';

const shotIds = ['arrival', 'departure'];
const nav = (page, name) => page.getByRole('navigation', { name: 'Eclipse', exact: true })
    .getByRole('button', { name, exact: true }).last();
const button = (container, name) => container.getByRole('button', { name, exact: true });
const filmDialog = page => page.getByRole('dialog', { name: '', exact: true }).filter({
    has: page.getByRole('heading', { name: 'From a story to a finished cut' }),
});
const editor = page => page.getByRole('dialog', { name: 'Edit', exact: true });
const endpoint = (response, path, method = 'GET') => new URL(response.url()).pathname.endsWith(path)
    && response.request().method() === method;
const screenshotFolder = fileURLToPath(new URL('./screenshots/', import.meta.url));

async function shot(page, name) {
    await mkdir(screenshotFolder, { recursive: true });
    await page.screenshot({ path: screenshotFolder + name + '.png', animations: 'disabled' });
}

async function openEclipse(page) {
    const diagnostics = { console: [], uncaught: [], health: [] };
    page.on('console', message => {
        if (message.type() === 'error') diagnostics.console.push({ text: message.text(), url: message.location().url });
    });
    page.on('pageerror', error => diagnostics.uncaught.push(String(error)));
    page.on('request', request => {
        // The page publishes the checks from window.__freevideoHealth to this endpoint.
        if (new URL(request.url()).pathname.endsWith('/freevideo/launcher/ui') && request.method() === 'POST') {
            diagnostics.health.push(request.postDataJSON());
        }
    });
    await page.goto('/?freevideo=launch&freevideo_lang=en');
    await expect(nav(page, 'Films')).toBeVisible({ timeout: 60_000 });
    await expect.poll(() => diagnostics.health.some(row => ['ready', 'error'].includes(row.state)),
        { timeout: 60_000, message: 'Eclipse publishes its page health check' }).toBe(true);
    return diagnostics;
}

async function openFilm(page) {
    await openEclipse(page);
    await nav(page, 'Films').click();
    const dialog = filmDialog(page);
    await expect(dialog).toBeVisible();
    return dialog;
}

async function json(response) {
    const body = await response.json();
    expect(response.ok(), JSON.stringify(body)).toBe(true);
    return body;
}

async function filmReader(page, id) {
    const session = await json(await page.request.get('/api/freevideo/agent/session'));
    const headers = { 'X-FreeVideo-CSRF': session.csrf };
    return async () => json(await page.request.get('/api/freevideo/agent/v1/drama/' + encodeURIComponent(id), { headers }));
}

async function startFilm(page, title, screenshots = false) {
    const dialog = await openFilm(page);
    await dialog.getByPlaceholder("Paste the chatbot's reply here").fill(JSON.stringify({
        title, aspect: '16:9', megapixels: .12,
        shots: [
            { id: 'arrival', seconds: 2, action: 'Sunlight fills the room.' },
            { id: 'departure', seconds: 2, action: 'The door swings shut.' },
        ],
    }, null, 2));
    await dialog.getByRole('combobox', { name: 'End card', exact: true }).selectOption('e2e');
    if (screenshots) await shot(page, '02-pasted-screenplay');
    const started = page.waitForResponse(r => endpoint(r, '/freevideo/agent/drama/start', 'POST'));
    await button(dialog, 'Make the film now').click();
    const { id } = await json(await started);
    expect(id).toBeTruthy();
    const read = await filmReader(page, id);
    if (screenshots) {
        await expect(dialog.getByText(/Shots done: \d of 2.*takes made:/)).toBeVisible();
        await shot(page, '03-film-shooting');
    }
    await expect(dialog.getByText('Your film is ready', { exact: true })).toBeVisible({ timeout: 60_000 });
    const state = await read();
    expect(state.status).toBe('finished');
    expect(state.outputs.at(-1)).toMatchObject({
        library_id: expect.any(String), finished: expect.any(String), finishing: false,
    });
    return { dialog, read, state };
}

function fileView(subfolder, filename) {
    return '/api/view?' + new URLSearchParams({ subfolder, filename, type: 'output' });
}

function leaf(path) {
    return path.split(/[\\/]/).at(-1);
}

async function inspectVideo(page, url, { lastPixel = false } = {}) {
    const reply = await page.request.get(url);
    expect(reply.ok(), url).toBe(true);
    const python = fileURLToPath(new URL(process.platform === 'win32' ? './.cache/venv/Scripts/python.exe' : './.cache/venv/bin/python', import.meta.url));
    const result = spawnSync(python, ['-c', `
import av, io, json, sys
with av.open(io.BytesIO(sys.stdin.buffer.read())) as movie:
    stream = movie.streams.video[0]
    frames = movie.decode(stream)
    frame = next(frames)
    if sys.argv[1] == 'true':
        for frame in frames:
            pass
    print(json.dumps(dict(width=frame.width, height=frame.height, seconds=float(stream.duration * stream.time_base),
                          pixel=frame.to_image().getpixel((10, 10)))))
`, String(lastPixel)], { input: await reply.body(), encoding: 'utf8', timeout: 30_000 });
    expect(result.status, result.stderr || String(result.error || '')).toBe(0);
    return JSON.parse(result.stdout);
}

test('Home, Video, Pictures, Films, Cast, Edit, Creations and Settings open cleanly', async ({ page }) => {
    const diagnostics = await openEclipse(page);

    await nav(page, 'Home').click();
    await expect(page.getByRole('heading', { name: 'What would you like to make?' })).toBeVisible();
    await shot(page, '01-home');
    await nav(page, 'Video').click();
    await expect(page.getByRole('combobox', { name: 'Prompt', exact: true })).toBeVisible();
    await shot(page, '01-video');
    await nav(page, 'Pictures').click();
    await expect(page.getByRole('complementary', { name: 'Make an image' })).toBeVisible();
    await shot(page, '01-pictures');
    await nav(page, 'Films').click();
    await expect(filmDialog(page)).toBeVisible();
    await shot(page, '01-films');
    await button(filmDialog(page), 'Close').click();
    await nav(page, 'Cast').click();
    const library = page.getByRole('dialog', { name: 'Creations', exact: true });
    await expect(library).toBeVisible();
    await expect(library.getByRole('region', { name: 'Characters' })).toBeVisible();
    await shot(page, '01-cast');
    await button(library, 'Back').click();
    await nav(page, 'Edit').click();
    await expect(editor(page).getByRole('region', { name: 'Editing tracks' })).toBeVisible();
    await shot(page, '01-edit');
    await nav(page, 'Creations').click();
    await expect(library).toBeVisible();
    await shot(page, '01-creations');
    await button(library, 'Back to create').click();
    await expect(library).toBeHidden();
    await nav(page, 'Settings').click();
    await expect(page.getByRole('dialog', { name: 'Eclipse settings' })).toBeVisible();
    await shot(page, '01-settings');

    expect(diagnostics.uncaught).toEqual([]);
    expect(diagnostics.health.at(-1)?.state).toBe('ready');
    expect(diagnostics.health.flatMap(row => row.problems)).toEqual([]);
    expect(diagnostics.health.flatMap(row => row.errors)).toEqual([]);
    const startupConsoleError = ({ text, url }) => {
        const target = new URL(url || 'about:blank');
        const path = decodeURIComponent(target.pathname).replace(/^\/api(?=\/)/, '');
        if (target.hostname === 'api.comfy.org' && path === '/releases') return text.startsWith('Failed to load resource:');
        if (text.includes('https://api.comfy.org/releases?') && text.includes('CORS policy')) return true;
        if (target.hostname !== '127.0.0.1') return false;
        if (path.startsWith('/assets/settingStore-') && text === 'ComfyApp graph accessed before initialization') return true;
        if (text.includes('status of 400 ')) return ['/freevideo/image-gen', '/freevideo/prompt-vlm'].includes(path);
        if (!text.includes('status of 404 ')) return false;
        if (path === '/userdata') return ['workflows', 'subgraphs'].includes(target.searchParams.get('dir'));
        return ['/user.css', '/userdata/user.css', '/userdata/comfy.templates.json',
            '/userdata/freevideo/prompt-draft.json', '/userdata/freevideo/guide.json', '/freevideo/chains'].includes(path);
    };
    // Fresh CPU-only workspaces log errors for optional user data and unavailable chain/model routes.
    // The pinned ComfyUI frontend also logs an early graph access (and release lookup when offline).
    // Fail normally on any new console error, uncaught error, or Eclipse health report.
    expect(diagnostics.console.filter(entry => !startupConsoleError(entry))).toEqual([]);
    test.fail(diagnostics.console.length > 0, 'Known: clean startup logs console errors for optional resources');
    expect(diagnostics.console).toEqual([]);
});

test('Sound Studio opens with its tabs, and Settings shows the film switches and 18+ content off', async ({ page }) => {
    const diagnostics = await openEclipse(page);

    await nav(page, 'Sound Studio').click();
    const studio = page.getByRole('dialog', { name: 'Sound Studio', exact: true });
    await expect(studio).toBeVisible();
    await expect(button(studio, 'Set up sound effects')).toBeVisible();
    await studio.getByRole('tab', { name: 'Music', exact: true }).click();
    await expect(button(studio, 'Make music')).toBeVisible();
    await studio.getByRole('tab', { name: 'Library', exact: true }).click();
    await expect(studio.getByText('Nothing yet.', { exact: false })).toBeVisible();
    await studio.getByRole('tab', { name: 'Mix', exact: true }).click();
    await expect(button(studio, 'Open Edit')).toBeVisible();
    await shot(page, '07-sound-studio');
    await button(studio, '← Back').click();
    await expect(studio).toBeHidden();

    await nav(page, 'Settings').click();
    const settings = page.getByRole('dialog', { name: 'Eclipse settings' });
    await expect(settings).toBeVisible();
    await button(settings, 'Films & checks').click();
    await expect(settings.getByRole('checkbox', { name: 'Redraw faces that fall under the pass mark' })).toBeChecked();
    await expect(settings.getByRole('checkbox', { name: 'Score turned faces against side and three-quarter card pictures' })).not.toBeChecked();
    await button(settings, '18+ content').click();
    const allow = settings.getByRole('checkbox', { name: 'Allow 18+ content' });
    await expect(allow).not.toBeChecked();
    // The first press only asks; the switch stays off until it is pressed again.
    await allow.click();
    await expect(allow).not.toBeChecked();
    await expect(settings.getByText('Press again to confirm', { exact: false })).toBeVisible();
    await shot(page, '07-settings-18plus');

    expect(diagnostics.uncaught).toEqual([]);
});

test('paste a two-shot screenplay and finish it with a branded end card', async ({ page }) => {
    const { state } = await startFilm(page, 'E2E end card', true);
    expect(state.shots.map(s => s.id)).toEqual(shotIds);
    for (const s of state.shots) {
        expect(s.takes.find(t => t.take === s.chosen)).toMatchObject({ state: 'succeeded', library_id: expect.any(String) });
    }
    const output = state.outputs.at(-1);
    const joined = await inspectVideo(page, fileView('FreeVideo/' + output.library_id, 'video.mp4'));
    expect(joined.seconds).toBeGreaterThan(3.5);
    const branded = await inspectVideo(page, fileView('finished', leaf(output.finished)), { lastPixel: true });
    expect(branded.seconds).toBeGreaterThan(joined.seconds);
    const [r, g, b] = branded.pixel;
    expect(Math.min(r, b) - g).toBeGreaterThan(100);
    await shot(page, '04-branded-film');
});

test('move a shot up and down, then keep the new order in the next cut', async ({ page }) => {
    const { dialog, read, state } = await startFilm(page, 'E2E order');
    await button(dialog, 'Change the film').click();
    const up = button(dialog, 'Move up'), down = button(dialog, 'Move down');
    await expect(up).toHaveCount(2);
    await expect(dialog.getByText('Shot 2: departure')).toBeVisible();
    await up.nth(1).click();
    await expect(dialog.getByText(/^Shots moved\./)).toBeVisible();
    await down.nth(0).click(); // restore the original order
    await down.nth(0).click(); // move the first shot below the second
    await shot(page, '05-reordered-shots');
    const finished = page.waitForResponse(r => endpoint(r, '/finish', 'POST'));
    await button(dialog, 'Join the film again').click();
    await json(await finished);
    await expect.poll(async () => (await read()).outputs.length, { timeout: 60_000 }).toBe(state.outputs.length + 1);
    await expect(dialog.getByText('Your film is ready', { exact: true })).toBeVisible({ timeout: 60_000 });
    const after = await read();
    expect(after.order).toEqual([...shotIds].reverse());
    expect(after.outputs.at(-1).library_id).not.toBe(state.outputs.at(-1).library_id);
    await shot(page, '06-rejoined-film');
});

test('open the film as a two-shot edit, add a title and export a playable video', async ({ page }) => {
    const { dialog, state } = await startFilm(page, 'E2E titled edit');
    const output = state.outputs.at(-1);
    const opened = page.waitForResponse(r => endpoint(r, '/freevideo/editor/project')
        && new URL(r.url()).searchParams.get('work') === output.library_id);
    await button(dialog, 'Open in the editor').click();
    await expect(editor(page)).toBeVisible();
    const { project } = await json(await opened);
    expect(project.id).toBe(output.project_id);
    expect(project.tracks.find(t => t.kind === 'video').clips).toHaveLength(2);
    const tracks = editor(page).getByRole('region', { name: 'Editing tracks' });
    await expect(tracks.getByRole('button', { name: /^Video, clip [12],/ })).toHaveCount(2);
    await button(editor(page), 'Text').click();
    const content = editor(page).getByRole('textbox', { name: 'Content', exact: true }).and(page.locator(':focus'));
    await content.fill('A room in sunlight');
    await content.press('Escape');
    await expect(tracks.getByText('A room in sunlight', { exact: true })).toBeVisible();
    await shot(page, '07-editor-title');
    await button(editor(page), 'Export').click();
    const exportDialog = page.getByRole('dialog', { name: 'Export', exact: true });
    const queued = page.waitForResponse(r => endpoint(r, '/freevideo/editor/export', 'POST'));
    await button(exportDialog, 'Export').click();
    const { export: { id } } = await json(await queued);
    let result;
    await expect.poll(async () => {
        ({ export: result } = await json(await page.request.get('/api/freevideo/editor/export?id=' + id)));
        return result.state;
    }, { timeout: 60_000 }).toBe('done');
    expect(result.project_id).toBe(project.id);
    const video = await inspectVideo(page, '/api' + result.url);
    expect(video.seconds).toBeGreaterThan(3.5);
    const { project: saved } = await json(await page.request.get('/api/freevideo/editor/project?id=' + project.id));
    expect(saved.tracks.flatMap(t => t.clips).map(c => c.text)).toContain('A room in sunlight');
    await expect(button(editor(page), 'View')).toBeVisible();
    await shot(page, '08-export-ready');
});

test('make a delivery pack with four framed videos, a thumbnail and caption status', async ({ page }) => {
    test.setTimeout(240_000);
    const { dialog } = await startFilm(page, 'E2E delivery pack');
    const ready = page.waitForResponse(r => endpoint(r, '/freevideo/export-pack', 'POST'), { timeout: 150_000 });
    await button(dialog, 'Delivery pack').click();
    await expect(dialog.getByText(/^Making the delivery pack/)).toBeVisible();
    await shot(page, '09-delivery-pack-running');
    const response = await ready;
    const result = await response.json();
    if (!response.ok()) {
        await expect(dialog.getByText(result.error, { exact: true })).toBeVisible();
        await shot(page, '10-delivery-pack-result');
    }
    expect(response.ok(), JSON.stringify(result)).toBe(true);
    await expect(dialog.getByText(/^Saved in the output folder under finished\/pack:/)).toBeVisible();
    const videos = result.videos.map(leaf).map(name => [name, /-(\d+x\d+)\.mp4$/.exec(name)?.[1]]);
    expect(videos.map(([, shape]) => shape).sort()).toEqual(['16x9', '1x1', '4x5', '9x16']);
    for (const [name, shape] of videos) {
        const [w, h] = shape.split('x').map(Number);
        const video = await inspectVideo(page, fileView('finished/pack', name));
        expect(video.width / video.height).toBeCloseTo(w / h, 2);
        expect(video.seconds).toBeGreaterThan(3.5);
    }
    const thumbnail = result.files.map(leaf).find(name => name.endsWith('-thumbnail.jpg'));
    expect(thumbnail).toBeTruthy();
    const thumb = await page.request.get(fileView('finished/pack', thumbnail));
    expect(thumb.ok()).toBe(true);
    expect(thumb.headers()['content-type']).toContain('image/jpeg');
    const captions = result.files.map(leaf).find(name => name.endsWith('.srt'));
    if (captions) {
        const srt = await page.request.get(fileView('finished/pack', captions));
        expect(srt.ok()).toBe(true);
        expect(await srt.text()).toMatch(/\d\d:\d\d:\d\d,\d{3} --> /);
    } else {
        await expect(dialog.getByText(/No captions were made/)).toBeVisible();
    }
    await shot(page, '10-delivery-pack-result');
});

test('the Look picker offers the presets with None selected', async ({ page }) => {
    const dialog = await openFilm(page);
    const look = dialog.getByRole('combobox', { name: 'Look', exact: true });
    await expect(look).toHaveValue('');
    await expect(look.getByRole('option')).toHaveText([
        'None (as the script says)', 'Clean commercial', 'Premium night (low-key)', 'Luxury',
        'Warm lifestyle', 'Natural documentary', 'Social phone style', 'Classic film',
        'Black and white', 'Modern digital cinema (D brief)',
    ]);
    await shot(page, '11-look-presets');
});

test('The phone review page lists films without the main page', async ({ page }) => {
    await page.goto('/freevideo/review');
    await expect(page.getByRole('heading', { name: 'Review films' })).toBeVisible();
    await expect(page.getByText('Could not reach Eclipse', { exact: false })).toHaveCount(0);
    await expect(page.getByText('Loading…')).toHaveCount(0);
    await page.setViewportSize({ width: 390, height: 844 });
    await shot(page, '08-phone-review');
});
