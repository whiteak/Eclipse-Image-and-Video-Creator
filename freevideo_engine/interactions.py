"""Interaction templates (fork addition, plan 6.2): contact between two cast members written the way the video model
handles best, as timed beats added to an ensemble shot's prompt. Each beat is one slow action with the hands in view
and named (right hand), which is where these shots usually go wrong.

{A} is the first chosen character, {B} the second. Times are shares of the shot, so a template fits 6 to 15 s.
"""

# Side-on faces lose their likeness: "stand facing each other" put a handshake test fully in profile (faces 0.35 and
# 0.54, and a sentence asking for three-quarters did not undo it), so every template starts with both facing the camera.
FACES = 'Throughout, both stay turned three-quarters toward the camera, so both faces are clearly seen.'

TEMPLATES = {
    'handshake': dict(name='Handshake', beats=[
        (0, '{A} and {B} stand close together at a slight angle to each other, both facing the camera, hands relaxed at their sides.'),
        (.25, '{B} slowly reaches across with an open right hand, palm sideways; {A} raises a right hand and takes it.'),
        (.4, 'They shake hands slowly, two firm pumps, smiling, their faces still toward the camera.'),
        (.65, 'They let go and lower their right hands to their sides.')]),
    'hand_on_back': dict(name='Hand on the back', beats=[
        (0, '{A} stands beside {B}, both facing the camera, hands relaxed.'),
        (.25, '{B} lifts a right hand and rests the open palm lightly on the middle of {A}\'s back, fingers together.'),
        (.5, 'With {B}\'s hand still on {A}\'s back, they take two slow steps forward together.'),
        (.8, 'They stop; {B}\'s hand stays resting on {A}\'s back.')]),
    'pass_glass': dict(name='Passing a glass', beats=[
        (0, '{A} holds one champagne flute upright by its stem in the right hand, at chest height; {B} stands close beside {A}, both facing the camera.'),
        (.25, '{A} slowly extends the flute toward {B}, keeping it upright.'),
        (.45, '{B} takes the flute by the stem with the right hand; for a moment both hold it.'),
        (.6, '{A} lets go and lowers that hand; {B} brings the flute up to chest height and smiles.')]),
    'cheers': dict(name='Toast (cheers)', beats=[
        (0, '{A} and {B} stand close together, both facing the camera, each holding one champagne flute upright by the stem in the right hand.'),
        (.3, 'They slowly raise their flutes and touch the rims together once, gently.'),
        (.55, 'They lower the flutes a little and smile toward the camera.')]),
    'walk_together': dict(name='Walking side by side', beats=[
        (0, '{A} and {B} stand side by side, a small gap between them, facing the camera.'),
        (.15, 'They walk slowly toward the camera together, in step, arms relaxed at their sides.'),
        (.85, 'They stop together and look into the camera.')]),
}


def beats(template, a, b, seconds):
    """The template's beats as timed lines ("0:02 ...") for a shot `seconds` long, with the two names filled in."""
    spec = TEMPLATES.get(template)
    if spec is None:
        raise ValueError('Unknown interaction: %s' % template)
    lines = []
    for index, (share, text) in enumerate(spec['beats']):
        at = share * float(seconds)
        text = text.format(A=a, B=b) + (' ' + FACES if index == 0 else '')
        lines.append('%d:%02d.%d %s' % (at // 60, at % 60, round(at * 10) % 10, text))
    return '\n'.join(lines)


def catalog():
    return [dict(id=key, name=spec['name']) for key, spec in TEMPLATES.items()]
