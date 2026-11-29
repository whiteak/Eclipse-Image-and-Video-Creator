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
         'Medium shot, waist up, cinematic film still. [Who: an adult woman in a black evening dress] stands in [where: a dark marble hotel lobby] at night, warm low light. '
         + 'She looks into the camera and says clearly and slowly: "[Your line, with numbers written as words]." Then she smiles. Steady camera, slow push in.',
         '中景，半身，电影感画面。[谁：一位穿黑色晚礼服的成年女性] 站在 [哪里：夜晚的深色大理石酒店大堂]，暖色低光。她看着镜头，清楚而缓慢地说："[你的台词，数字写成文字]。" 然后微笑。镜头平稳，缓慢推近。']}},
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
     prompt: ['Medium two-shot, waist up, in [where: a modern apartment at night], warm light. Both stand close together facing the camera. '
         + '[Name 1] and [Name 2] smile; then [Name 1] says clearly: "[A short line]." Steady camera.',
         '中景双人，半身，在 [哪里：夜晚的现代公寓]，暖光。两人靠近站着，面向镜头。[角色1] 和 [角色2] 微笑；然后 [角色1] 清楚地说："[一句短台词]。" 镜头平稳。']},
    {id: 'scenery', name: ['Scenery (b-roll)', '空镜'],
     ask: ['Make an 8-second wide shot of [where] with a slow camera glide, for an opening', '做一段 8 秒大全景：[哪里]，镜头缓慢滑行，用作开场'],
     use: ['A place with a slow camera move, for openings and cutaways', '缓慢运镜的场景镜头，用于开场和插入镜头'],
     example: {assets: [], settings: {width: 1280, height: 720, seconds: 8, quality: 'Medium'}, prompt: [
         'Wide establishing shot of [where: a city skyline at dusk], [weather and light: clear sky, warm orange glow on the glass towers]. '
         + 'The camera glides slowly forward. Calm, cinematic, gentle ambient sound.',
         '[哪里：黄昏的城市天际线] 的大全景，[天气和光线：晴空，玻璃大楼上暖橙色的光]。镜头缓慢向前滑行。平静、电影感，轻柔的环境声。']}},
];

// Each recipe's `ask` is the same starting point said as a request to Autopilot, so both views start from one list.

// The first [bracketed] part of a filled prompt, selected so typing replaces it.
export function selectFirstBlank(textarea) {
    const start = textarea.value.indexOf('[');
    const end = start < 0 ? -1 : textarea.value.indexOf(']', start);
    if (start >= 0 && end > start) { textarea.focus(); textarea.setSelectionRange(start, end + 1); }
}

export function recipeRow(t, onPick) {
    const row = document.createElement('div'); row.className = 'fv-recipes';
    row.style.cssText = 'display:flex;flex-wrap:wrap;gap:6px;align-items:center;margin:6px 0 0;font-size:12px';
    const label = document.createElement('span'); label.textContent = t('Start from:', '从这里开始：'); label.style.opacity = '.75';
    row.append(label);
    for (const recipe of RECIPES) {
        const chip = document.createElement('button'); chip.type = 'button'; chip.textContent = t(...recipe.name); chip.title = t(...recipe.use);
        chip.style.cssText = 'padding:3px 10px;border-radius:999px;border:1px solid var(--border-color,#555);background:transparent;color:inherit;cursor:pointer';
        chip.onclick = () => onPick(recipe);
        row.append(chip);
    }
    return row;
}
