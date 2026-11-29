// A prompt as a person would read it: the machine parts the app or a script adds (the ensemble's subject_definitions
// header, <Picture 2>-style tags, [Shot 1] and "At 00:02.000," time marks) are left out, for names and labels only.
export function readablePrompt(text) {
    let value = String(text ?? '');
    value = value.replace(/^\s*subject_definitions:[\s\S]*?\n\s*\n/i, '');          // the ensemble shot's header
    value = value.replace(/<(?:Picture|Video|Audio|Subject) \d+>/g, '');
    value = value.replace(/\[Shot \d+\]\s*/g, '').replace(/\bAt \d{2,}:\d{2}\.\d{3},\s*/g, '');
    value = value.replace(/^\s*\d{1,3}:\d{2}(?:\.\d{1,3})?\s+/gm, '');                // "0:02.5 " beat times
    return value.replace(/\s+/g, ' ').trim();
}
