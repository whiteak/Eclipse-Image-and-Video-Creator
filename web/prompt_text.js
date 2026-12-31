// A prompt as a person would read it: the machine parts the app or a script adds (the ensemble's subject_definitions
// header, <Picture 2>-style tags, [Shot 1] and "At 00:02.000," time marks) are left out, for names and labels only.
// A cast card's LoRA trigger words ("abcxyz woman") read as the card's name ("Scarlett") once cast_names.js has
// learned them; longest first, so the trigger with its class word goes before the bare trigger.
let castNames = [];
export function setCastNames(links = {}, cards = []) {
    const names = new Map(cards.filter(card => card?.id && card.name).map(card => [card.id, String(card.name).trim()]));
    const pairs = [];
    for (const [id, link] of Object.entries(links || {})) {
        const name = names.get(id); if (!name || !link) continue;
        for (const words of [link.trigger_words, link.trigger]) if (typeof words === 'string' && words.trim().length >= 3) pairs.push([words.trim(), name]);
    }
    pairs.sort((a, b) => b[0].length - a[0].length);
    const escape = text => text.replace(/[.*+?^${}()|[\]\\]/g, '\\$&').replace(/\s+/g, '\\s+');
    castNames = pairs.map(([words, name]) => [new RegExp(`(^|[^\\p{L}\\p{N}])${escape(words)}(?![\\p{L}\\p{N}])`, 'giu'), name]);
}
export function readablePrompt(text) {
    let value = String(text ?? '');
    for (const [pattern, name] of castNames) value = value.replace(pattern, (_, before) => before + name);
    // <Subject N> reads as the name its subject_definitions line gives (11 Dec 2026: Ensemble and Films prompts write
    // names as tags in the story, so a Library title lost who was in the shot).
    // The definition comes first; a later "<Subject 2> is on the right" names nobody.
    const subjects = new Map([...value.matchAll(/<Subject (\d+)> is ([^:(.,<]+?)\s*[:(.,]/g)].reverse().map(m => [m[1], m[2].trim()]));
    value = value.replace(/^\s*subject_definitions:[\s\S]*?\n\s*\n/i, '');          // the ensemble shot's header
    value = value.replace(/^\s*summary:[\s\S]*?\ndetailed_description:\s*/i, '');    // the reference layout's machine sections
    value = value.replace(/\n\s*\noverall_soundscape:[\s\S]*$/i, '');
    value = value.replace(/<Subject (\d+)>/g, (tag, n) => subjects.get(n) || '');
    value = value.replace(/<(?:Picture|Video|Audio|Subject) \d+>/g, '');
    value = value.replace(/\[Shot \d+\]\s*/g, '').replace(/\bAt \d{2,}:\d{2}\.\d{3},\s*/g, '');
    value = value.replace(/^\s*\d{1,3}:\d{2}(?:\.\d{1,3})?\s+/gm, '');                // "0:02.5 " beat times
    return value.replace(/\s+/g, ' ').trim();
}
