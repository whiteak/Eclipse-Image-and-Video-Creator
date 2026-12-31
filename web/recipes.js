// Recipes (quality Medium at most: High and Max can need a data download first): a good starting prompt and the right shape, length and quality for a common kind of video, so a first video
// needs no knowledge of models or settings. The [bracketed] words are the parts to replace. Prompts name what is there
// (no "no …" phrases, which the model tends to draw) and keep hands and contact simple (prompt_check.py).

export const RECIPES = [
    {id: 'film', name: ['Paste a film (story to video)', '粘贴影片剧本'], film: true,
     ask: ['Make a short film from this story: [your story, or a film script from Claude or ChatGPT]', '把这个故事拍成短片：[你的故事，或 Claude / ChatGPT 写的剧本]'],
     use: ['Tell Claude or ChatGPT your story, paste its film script here, and Eclipse makes every shot', '把故事告诉 Claude 或 ChatGPT，把它写的剧本粘贴到这里，Eclipse 会生成每个镜头']},
    {id: 'promo', name: ['Promo with a spoken line', '带台词的宣传片'],
     ask: ['Make a 10-second vertical promo: [who] in [where] looks into the camera and says "[your line]", then add my end card', '做一条 10 秒竖屏宣传片：[谁] 在 [哪里] 看着镜头说“[你的台词]”，然后加上我的片尾'],
     use: ['A person in a place says one line to camera; then Finish & share adds your end card', '一个人在场景中对镜头说一句话；之后用“成片与分享”加片尾'],
     example: {assets: [], settings: {width: 832, height: 1472, seconds: 10, quality: 'Medium'}, prompt: [
         'Medium shot, waist up. [Who: an adult woman in a black evening dress] stands in [where: a dark marble hotel lobby] at night, soft light from wall lamps. '
         + 'She looks into the camera and says clearly and slowly: "[Your line, with numbers written as words]." Then she smiles. Steady camera, slow push in.',
         '中景，半身。[谁：一位穿黑色晚礼服的成年女性] 站在 [哪里：夜晚的深色大理石酒店大堂]，壁灯柔光。她看着镜头，清楚而缓慢地说："[你的台词，数字写成文字]。" 然后微笑。镜头平稳，缓慢推近。']}},
    {id: 'product', name: ['Product shot', '产品镜头'],
     ask: ['Make a 6-second square product shot of [your product] turning slowly in soft studio light', '做一段 6 秒方形产品镜头：[你的产品] 在柔和影棚光中缓缓转动'],
     use: ['Your product turning slowly in soft studio light', '产品在柔和的影棚光中缓缓转动'],
     example: {assets: [], settings: {width: 1024, height: 1024, seconds: 6, quality: 'Medium'}, prompt: [
         'Close-up product shot of [your product: a black leather handbag with gold clasps] on an empty matte black tabletop, soft studio light sweeping slowly across it, '
         + 'the product turning slowly to show its sides, sharp detail on every edge and texture. Calm, premium, steady camera.',
         '[你的产品：一只带金扣的黑色皮包] 的产品特写，放在空的哑光黑桌面上，柔和的影棚光缓缓扫过，产品慢慢转动展示各个侧面，每条边和纹理都清晰锐利。沉稳、高级，镜头平稳。']}},
    {id: 'two-people', name: ['Two people in one shot', '两人同框'], ensemble: true,
     ask: ['Make a 10-second shot of [Name 1] and [Name 2] together in [where]; [Name 1] says "[a short line]"', '做一段 10 秒镜头：[角色1] 和 [角色2] 一起在 [哪里]；[角色1] 说“[一句短台词]”'],
     use: ['Two of your cast characters together, both faces held (an Ensemble shot)', '两个角色同框，保持两张脸（多人镜头）'],
     prompt: ['[Name 1] stands on the left and [Name 2] stands on the right in [where: a modern apartment at night], soft light. Medium two-shot, waist up. '
         + 'Both stay turned three-quarters toward the camera, so both faces are clearly seen. They smile; then [Name 1] says clearly: "[A short line]." Steady camera.',
         '[角色1] 站在左边，[角色2] 站在右边，在 [哪里：夜晚的现代公寓]，柔和光线。中景双人，半身。两人始终以四分之三侧面朝向镜头，两张脸都清楚可见。'
         + '两人微笑；然后 [角色1] 清楚地说："[一句短台词]。" 镜头平稳。']},
    {id: 'scenery', name: ['Scenery (b-roll)', '空镜'],
     ask: ['Make an 8-second wide shot of [where] with a slow camera glide, for an opening', '做一段 8 秒大全景：[哪里]，镜头缓慢滑行，用作开场'],
     use: ['A place with a slow camera move, for openings and cutaways', '缓慢运镜的场景镜头，用于开场和插入镜头'],
     example: {assets: [], settings: {width: 1280, height: 720, seconds: 8, quality: 'Medium'}, prompt: [
         'Wide establishing shot of [where: a city skyline at dusk], [weather and light: clear sky, soft evening light on the glass towers]. '
         + 'The camera glides slowly forward. Calm, gentle ambient sound.',
         '[哪里：黄昏的城市天际线] 的大全景，[天气和光线：晴空，玻璃大楼上柔和的傍晚光线]。镜头缓慢向前滑行。平静，轻柔的环境声。']}},
];

// Starting points for a picture (Images): a prompt with [parts to replace] and the shape that suits it.
export const PICTURE_RECIPES = [
    {id: 'portrait', name: ['Portrait', '人像'], ratio: '3:4',
     prompt: ['Photo portrait of [who: an adult woman with long dark wavy hair], [wearing: a black evening dress], in [where: a softly lit hotel lounge at night]. Eye level, 85 mm lens, shallow depth of field, natural skin texture, soft natural light.',
         '[谁：一位深色长卷发的成年女性] 的人像照片，[穿着：黑色晚礼服]，在 [哪里：夜晚灯光柔和的酒店休息厅]。平视，85 毫米镜头，浅景深，自然肤质，柔和自然光。']},
    {id: 'character', name: ['Character sheet', '角色设定图'], ratio: '16:9',
     prompt: ['Character sheet of [who: an adult man in a charcoal suit] on a plain light grey background: front view, three-quarter view and side view, full body, the same face, hair and outfit in every view, even studio light.',
         '[谁：一位穿深灰西装的成年男性] 的角色设定图，纯浅灰背景：正面、四分之三侧面、侧面，全身，每个角度脸、发型和服装都一致，均匀影棚光。']},
    {id: 'first-frame', name: ['Opening frame for a video', '视频开场画面'], ratio: '9:16',
     prompt: ['Photoreal video frame, [shot: medium shot], [who: a woman] stands in [where: a dark marble foyer] at night, [light: soft light from wall lamps], room around her clear and uncluttered, ready to move.',
         '写实视频画面，[景别：中景]，[谁：一位女性] 站在 [哪里：夜晚深色大理石门厅]，[光线：壁灯的柔光]，周围空间干净整洁，准备开始动作。']},
    {id: 'product-photo', name: ['Product photo', '产品照'], ratio: '1:1',
     prompt: ['Studio product photo of [your product: a black leather handbag with gold clasps] on [surface: a matte black plinth], soft key light and a gentle rim light, sharp detail, premium and minimal.',
         '[你的产品：一只带金扣的黑色皮包] 的影棚产品照，放在 [台面：哑光黑色展台] 上，柔和主光加轻微轮廓光，细节清晰，高级简洁。']},
    {id: 'poster', name: ['Poster or thumbnail', '海报或封面'], ratio: '16:9',
     prompt: ['Bold key art: [subject: a couple silhouetted against a city skyline at dusk], strong composition with empty space at [where the title goes: the top] for a title, rich contrast, clean modern finish.',
         '醒目的海报：[主体：黄昏城市天际线前的一对剪影]，构图有力，[标题位置：顶部] 留出放标题的空白，反差丰富，干净现代的质感。']},
];

// Each recipe's `ask` is the same starting point said as a request to Autopilot, so both views start from one list.

// The first [bracketed] part of a filled prompt, selected so typing replaces it.
export function selectFirstBlank(textarea) {
    const [start, end] = blanks(textarea.value)[0] || [-1, -1];
    if (start >= 0) { textarea.focus(); textarea.setSelectionRange(start, end); }
}

// Where the [bracketed] parts to replace are, as [start, end]. [Shot 2] and the language of a spoken line
// (<d>[English] ...) are H3's own marks, not blanks.
export function blanks(text) {
    return [...String(text || '').matchAll(/(<d>\s*)?\[([^\]\n]*)\]/g)].filter(hit => !hit[1] && !/^Shot \d+$/.test(hit[2]))
        .map(hit => [hit.index, hit.index + hit[0].length]);
}

// Tab moves to the next [bracketed] part still left in the box (Shift+Tab to the one before), selected so typing
// replaces it; with none left, Tab moves focus as usual. The key itself is handled by the window's Tab rules (a11y.js),
// which run first; this marks the box. Returns a function that unmarks it.
export function blankTab(textarea) {
    textarea.dataset.fvBlanks = '';
    return () => { delete textarea.dataset.fvBlanks; };
}

export function recipeRow(t, onPick) {
    const row = document.createElement('div'); row.className = 'fv-recipes';
    row.style.cssText = 'display:flex;flex-wrap:wrap;gap:6px;align-items:center;margin:6px 0 0;font-size:12px';
    const label = document.createElement('span'); label.textContent = t('Start from:', '从这里开始：'); label.style.opacity = '.75';
    row.append(label);
    for (const recipe of RECIPES) {
        const chip = document.createElement('button'); chip.type = 'button'; chip.textContent = t(...recipe.name); chip.title = t(...recipe.use);
        chip.style.cssText = 'padding:4px 12px;border-radius:999px;border:1px solid var(--fv-line,#555);background:rgb(var(--fv-solid2,30 30 36));color:var(--fv-fg2,inherit);cursor:pointer';
        chip.onclick = () => onPick(recipe);
        row.append(chip);
    }
    return row;
}

// The same starting points as cards for an empty stage: an icon, the name and what it makes.
const CARD_ICON = {
    film: '<rect x="3.5" y="4.5" width="17" height="15" rx="2"/><path d="M7.5 4.5v15M16.5 4.5v15M3.5 9.5h4M3.5 14.5h4M16.5 9.5h4M16.5 14.5h4"/>',
    promo: '<path d="M4 10v4a1 1 0 0 0 1 1h2l5 4V5L7 9H5a1 1 0 0 0-1 1z"/><path d="M16 9a4 4 0 0 1 0 6M18.5 6.5a7.5 7.5 0 0 1 0 11"/>',
    product: '<path d="M12 3l8 4.5v9L12 21l-8-4.5v-9z"/><path d="M4 7.5l8 4.5 8-4.5M12 12v9"/>',
    'two-people': '<circle cx="9" cy="9" r="3.5"/><path d="M3 19c.8-3.2 3.2-5 6-5s5.2 1.8 6 5"/><circle cx="17" cy="8" r="2.5"/><path d="M16 13.2c2.4.2 4.2 1.8 5 4.3"/>',
    scenery: '<path d="M3 18l5.5-7 4 5 3-3.5L21 18z"/><circle cx="16.5" cy="7.5" r="2"/>',
};
export function recipeCards(t, onPick) {
    const box = document.createElement('div'); box.className = 'fvs-starts'; box.hidden = true;
    const title = document.createElement('p'); title.className = 'fvs-starts-title'; title.textContent = t('Start from an idea', '从一个想法开始');
    const sub = document.createElement('p'); sub.className = 'fvs-starts-sub';
    sub.textContent = t('Pick one to fill in the prompt and settings, then change the [bracketed] words (Tab goes to the next one). Or just describe your own scene on the left.',
        '选一个，自动填好提示词和设置，再改掉[方括号]里的词（按 Tab 跳到下一个）。也可以直接在左边描述你自己的画面。');
    const grid = document.createElement('div'); grid.className = 'fvs-starts-grid';
    for (const recipe of RECIPES) {
        const card = document.createElement('button'); card.type = 'button'; card.className = 'fvs-start'; card.dataset.recipe = recipe.id;
        const art = document.createElementNS('http://www.w3.org/2000/svg', 'svg'); art.setAttribute('viewBox', '0 0 24 24'); art.setAttribute('aria-hidden', 'true');
        art.innerHTML = CARD_ICON[recipe.id] || CARD_ICON.scenery;
        const name = document.createElement('b'); name.textContent = t(...recipe.name);
        const use = document.createElement('span'); use.textContent = t(...recipe.use);
        card.append(art, name, use);
        card.onclick = () => onPick(recipe);
        grid.append(card);
    }
    box.append(title, sub, grid);
    return box;
}
