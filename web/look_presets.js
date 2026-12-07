// Look presets for films (Jason, 7 Dec 2026: "presets are fine, but they should be options not defaults"): picked per film
// on the Paste a film page as camera_look, never on by themselves. The words are the same as drama.LOOK_PRESETS (a test
// keeps them the same); the server adds them to every shot, and storyboard.js to every picture.
export const LOOK_PRESETS = {
    commercial: {name: "Clean commercial", words: "Clean modern commercial look: shot on a large-sensor digital cinema camera, crisp high-definition detail, bright soft light from large sources, neutral white balance, true-to-life colours and skin tones, clean controlled highlights.", music: "modern, bright and confident, light electronic pulse"},
    night: {name: "Premium night", words: "Premium night look: low-key lighting from the scene's own lamps, screens and city glow, deep true blacks with pools of shadow, controlled highlights, rich but natural colour, faces lit softly and clearly.", music: "sleek late-night electronic, deep bass, slow groove"},
    luxury: {name: "Luxury", words: "Luxury look: high-contrast, glossy image with rich deep blacks, a sculpted soft key light shaping the face from one side, polished reflective surfaces, a refined muted colour palette, immaculate detail.", music: "elegant and minimal, soft piano and strings, slow tempo"},
    lifestyle: {name: "Warm lifestyle", words: "Warm lifestyle look: soft golden natural daylight, warm and inviting colour, glowing true-to-life skin, gentle contrast, airy bright shadows, a relaxed and welcoming feel.", music: "warm acoustic guitar and light percussion, easy and upbeat"},
    documentary: {name: "Natural documentary", words: "Natural documentary look: available natural light, true-to-life colour and skin, gentle contrast, a slightly handheld camera with small natural movement, real and unpolished.", music: "soft ambient piano, understated and honest"},
    social: {name: "Social phone style", words: "Social phone look: a bright, clear image as if filmed on a modern smartphone, natural daylight or bright room light, vivid true colour, close and personal, casual and authentic.", music: "upbeat modern pop beat, punchy and short"},
    classic: {name: "Classic film", words: "Classic film look: shot on 35mm motion picture film, soft highlight roll-off, gentle fine grain, rich natural colour with a subtle warmth, a timeless feel.", music: "warm orchestral strings, emotional and timeless"},
    mono: {name: "Black and white", words: "Black and white look: a monochrome image with deep blacks, bright clean whites and a full range of greys, strong shaped light, timeless and dramatic.", music: "sparse solo piano, moody and dramatic"},
};

// A style that already says how the picture looks leaves the preset out (drama.LOOK_WORDS and NOT_LIVE).
const LOOK_WORDS = /\b(light\w*|lit|glow\w*|shadows?|colou?r\w*|grade[ds]?|grading|grain\w*|film|35 ?mm|16 ?mm|lens\w*|camera|contrast\w*|warm\w*|cool|golden|amber|teal|neon|moody|monochrome|black and white|b&w|sepia|saturat\w*|desaturat\w*|cinematic|glossy|matte|high[- ]key|low[- ]key|vintage|retro)\b/i;
const NOT_LIVE = /\b(anim\w*|cartoon|anime|illustrat\w*|2d|3d render|pixar|claymation|stop[- ]motion|watercolou?r|painted|sketch\w*|comic)\b/i;

// The preset words a film's pictures carry, or '' (no preset, or the style already sets the look).
export function presetWords(play) {
    const preset = LOOK_PRESETS[String(play?.camera_look || '').trim().toLowerCase()];
    const style = String(play?.style || '');
    return preset && !LOOK_WORDS.test(style) && !NOT_LIVE.test(style) ? preset.words : '';
}
