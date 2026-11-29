// Welcome (first-time guide): the first time Create opens, one card asks what to make and goes straight there:
// a video from a starting point, a film from a story, a picture, your characters, or Autopilot. It shows once per
// installation (an entry in the guide record) and stands in for the version tour that would otherwise open over it.
import {ensureStyle} from './report_card.js';
import {readGuideRecord, saveGuideRecord, guideRecord} from './first_run_guide.js';
import {tourKey, unseenCards} from './feature_tour_content.js';
import {wordmark} from './wordmark.js';

export const WELCOME = 'welcome:eclipse:1';

const css = `
.fv-welcome{max-width:760px;width:calc(100vw - 32px)}
.fv-welcome h2{margin:6px 0 2px;font-size:22px}
.fv-welcome .fv-welcome-sub{margin:0 0 16px;opacity:.75}
.fv-welcome .fv-welcome-mark{height:22px;display:block}
.fv-welcome .fv-welcome-mark svg,.fv-welcome .fv-welcome-mark img{height:22px;width:auto}
.fv-welcome-tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:10px}
.fv-welcome-tiles button{display:flex;flex-direction:column;align-items:flex-start;gap:4px;text-align:left;padding:14px 16px;border-radius:14px;
  border:1px solid var(--border-color,#3a3a3a);background:rgba(255,255,255,.04);color:inherit;cursor:pointer;font:inherit;min-height:88px}
.fv-welcome-tiles button:hover,.fv-welcome-tiles button:focus-visible{background:rgba(255,255,255,.09);border-color:#8a6a2a;outline:none}
.fv-welcome-tiles b{font-size:15px}
.fv-welcome-tiles span{font-size:12.5px;opacity:.75;line-height:1.35}
.fv-welcome-foot{display:flex;justify-content:space-between;align-items:center;gap:10px;margin-top:16px;flex-wrap:wrap}
.fv-welcome-foot button{background:transparent;border:0;color:inherit;opacity:.8;cursor:pointer;font:inherit;text-decoration:underline}`;
let styled = false;

// The tiles a person sees: `can` leaves out what this installation cannot do (no Autopilot, no video model).
export function welcomeTiles(t, can = {}) {
    return [
        can.video !== false && {id: 'video', name: t('A video', '一段视频'), use: t('Start from a ready-made prompt: a promo, a product shot, scenery', '从现成的提示词开始：宣传片、产品镜头、空镜')},
        can.video !== false && {id: 'film', name: t('A film from a story', '把故事拍成影片'), use: t('A chatbot writes the script; Eclipse storyboards and shoots every shot', '聊天机器人写剧本，Eclipse 画分镜并拍摄每个镜头')},
        {id: 'picture', name: t('A picture', '一张图片'), use: t('Photos, posters and starting frames for your videos', '照片、海报，以及视频的起始画面')},
        {id: 'cast', name: t('My characters', '我的角色'), use: t('Add the people who appear, so their faces stay the same in every shot', '添加出场人物，让他们在每个镜头里长得一样')},
        can.autopilot && {id: 'autopilot', name: t('Let Autopilot do it', '交给 AI 全自动'), use: t('Say what you want in a sentence; it plans, shoots and checks', '用一句话说想要什么，它会规划、拍摄并检查')},
    ].filter(Boolean);
}

// Home stands in for the card: the first time it opens it records the card (and this version's tour cards) as seen,
// so neither shows over it. Resolves true that first time.
export async function markWelcomed(api, version = null) {
    const loaded = await readGuideRecord(api);
    if (!loaded.ok || loaded.record?.seen.includes(WELCOME)) return false;
    const tour = version ? unseenCards(loaded.record, {version}).map(tourKey) : [];
    return saveGuideRecord(api, guideRecord(loaded.record, [WELCOME, ...tour]));
}

// Shown at most once: resolves true when the card was shown (the caller then skips the version tour this time).
export async function maybeWelcome({api, t, can = {}, actions = {}, version = null}) {
    const loaded = await readGuideRecord(api);
    if (!loaded.ok || loaded.record?.seen.includes(WELCOME)) return false;
    // Seen from the moment it opens, with this version's tour cards, so neither comes back over the other.
    const tour = version ? unseenCards(loaded.record, {version}).map(tourKey) : [];
    if (!await saveGuideRecord(api, guideRecord(loaded.record, [WELCOME, ...tour]))) return false;
    ensureStyle();
    if (!styled) { const s = document.createElement('style'); s.textContent = css; document.head.append(s); styled = true; }
    const dialog = document.createElement('dialog'); dialog.className = 'fv-report-card fv-welcome';
    const mark = document.createElement('div'); mark.className = 'fv-welcome-mark';
    try { mark.append(wordmark()); } catch { /* The words below say it all. */ }
    const title = document.createElement('h2'); title.textContent = t('What would you like to make?', '想做点什么？');
    const sub = document.createElement('p'); sub.className = 'fv-welcome-sub';
    sub.textContent = t('Pick one and Eclipse takes you there. You can do all of them later from the tabs at the top.', '选一个，Eclipse 带你过去。之后都可以从顶部的标签进入。');
    const tiles = document.createElement('div'); tiles.className = 'fv-welcome-tiles';
    for (const tile of welcomeTiles(t, can)) {
        const b = document.createElement('button'); b.type = 'button'; b.dataset.tile = tile.id;
        const name = document.createElement('b'); name.textContent = tile.name;
        const use = document.createElement('span'); use.textContent = tile.use;
        b.append(name, use);
        b.onclick = () => { dialog.close(); void actions[tile.id]?.(); };
        tiles.append(b);
    }
    const foot = document.createElement('div'); foot.className = 'fv-welcome-foot';
    const tourButton = document.createElement('button'); tourButton.type = 'button'; tourButton.textContent = t('Show me around first', '先带我看看');
    tourButton.onclick = () => { dialog.close(); void actions.tour?.(); };
    const skip = document.createElement('button'); skip.type = 'button'; skip.textContent = t('Skip', '跳过');
    skip.onclick = () => dialog.close();
    foot.append(tourButton, skip);
    dialog.append(mark, title, sub, tiles, foot);
    dialog.addEventListener('close', () => dialog.remove());
    document.body.append(dialog); dialog.showModal();
    tiles.querySelector('button')?.focus();
    return true;
}
