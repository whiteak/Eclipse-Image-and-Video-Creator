// Prompt checker (plan 6.5): a quiet line under the prompt naming what the model often gets wrong, with what to write
// instead. It reads the prompt a moment after typing stops; it never changes or blocks anything.
import { api } from '../../scripts/api.js';

const KIND = {negative: ['Named "no …"', '写了"没有…"'], digits: ['Digits in speech', '台词里有数字'],
    physics: ['Hard action', '难的动作'], framing: ['Framing clash', '景别冲突']};

export function attachPromptCheck(prompt, host, t = (en) => en) {
    const box = document.createElement('details'); box.className = 'fv-prompt-check'; box.hidden = true;
    box.style.cssText = 'margin:4px 0 0;font-size:12px;opacity:.85';
    const summary = document.createElement('summary'); summary.style.cursor = 'pointer';
    const list = document.createElement('ul'); list.style.cssText = 'margin:4px 0 0 16px;padding:0';
    box.append(summary, list); host.append(box);
    let timer = 0, asked = '';
    const read = async () => {
        const text = prompt.value;
        if (text === asked) return;
        asked = text;
        if (!text.trim()) { box.hidden = true; return; }
        try {
            const response = await api.fetchApi('/freevideo/prompt-check', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({text})});
            if (!response.ok || prompt.value !== text) return;
            const {flags = []} = await response.json();
            box.hidden = !flags.length;
            summary.textContent = t('{count} things the model often gets wrong', '{count} 处模型容易出错的地方', {count: flags.length});
            list.replaceChildren(...flags.map(flag => {
                const item = document.createElement('li'); item.style.margin = '2px 0';
                const name = document.createElement('b'); name.textContent = `${t(...(KIND[flag.kind] || [flag.kind, flag.kind]))}: `;
                item.append(name, `${flag.text}. ${flag.hint}`); return item;
            }));
        } catch { /* An engine without the checker, or offline: nothing is shown. */ }
    };
    prompt.addEventListener('input', () => { clearTimeout(timer); timer = setTimeout(read, 900); });
    setTimeout(read, 1500);
    return {read};
}
