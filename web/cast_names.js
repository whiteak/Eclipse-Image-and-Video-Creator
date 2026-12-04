// Learns once which LoRA trigger words belong to which cast card, so creation names read "Scarlett" rather than the
// made-up trigger word the LoRA was trained with (prompt_text.js readablePrompt).
import { agentGet } from './agent_session.js';
import { setCastNames } from './prompt_text.js';

let learned = null;
export function learnCastNames(api) {
    learned ??= Promise.all([
        api.fetchApi('/freevideo/lora-studio/api/links', {cache: 'no-store'}).then(r => r.ok ? r.json() : {}).catch(() => ({})),
        agentGet(api, '/freevideo/agent/cast?kind=character&limit=200').then(r => r.ok ? r.json() : null).then(d => d?.cards || []).catch(() => []),
    ]).then(([links, cards]) => setCastNames(links, cards)).catch(() => {});
    return learned;
}
