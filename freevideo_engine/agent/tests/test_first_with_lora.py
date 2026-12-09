"""A chest-up start picture goes in as a hard first frame with the card's LoRA and no reference pictures (7 Dec 2026:
beside her face picture it was only a soft guide and the take opened hips-up)."""
import json
from types import SimpleNamespace

from freevideo_engine.agent.productions import Productions


def run(tmp_path, link):
    (tmp_path / 'lora-studio').mkdir()
    (tmp_path / 'lora-studio' / 'links.json').write_text(json.dumps({'ann': link} if link else {}), encoding='utf-8')
    me = SimpleNamespace(jobs=SimpleNamespace(port=SimpleNamespace(input_root=tmp_path)))
    item = dict(prompt='integrated_multimodal_description: [Shot 1] medium close-up. Ann sits.',
                media=dict(first=dict(file='freevideo/storyboard/p.png'), references=[dict(file='f.png')]))
    resolved = dict(people=[dict(card='ann')], subjects=[dict(name='Ann', description='long dark hair')])
    return Productions._first_with_lora(me, item, resolved), item


def test_hard_first_frame_and_lora(tmp_path):
    done, item = run(tmp_path, dict(lora='lora-studio/ann.safetensors', strength=.9, trigger_words='nnwmn',
                                    prompt_suffix='Wearing a black dress, over-knee boots'))
    assert done
    assert item['media'] == dict(first=dict(file='freevideo/storyboard/p.png'))
    assert item['loras'] == [dict(name='lora-studio/ann.safetensors', strength=.9)]
    assert item['prompt'].startswith('integrated_multimodal_description: Ann, a nnwmn, is long dark hair. Wearing a black dress bodice.')
    assert 'boots' not in item['prompt'] and 'chest-up' in item['prompt'] and item['prompt'].endswith('Ann sits.')


def test_no_link_changes_nothing(tmp_path):
    done, item = run(tmp_path, None)
    assert not done and 'references' in item['media'] and 'loras' not in item


def test_the_trigger_is_never_a_sentence_of_its_own(tmp_path):
    # Alone it was read out as speech ("SCRL TV woman"), 8 Dec 2026.
    done, item = run(tmp_path, dict(lora='lora-studio/ann.safetensors', trigger_words='nnwmn woman.'))
    assert done and 'Ann, a nnwmn woman, is long dark hair.' in item['prompt']
    assert 'nnwmn woman.' not in item['prompt']


def test_saved_trigger_words_go_into_the_subject_definition():
    from freevideo_engine.lora_triggers import prepend_words
    one = 'subject_definitions: <Subject 1> is Ann: long dark hair. <Picture 1> shows its appearance. summary: Ann sits.'
    assert prepend_words(one, 'nnwmn woman').startswith(
        'subject_definitions: <Subject 1> is Ann, a nnwmn woman: long dark hair.')
    two = 'subject_definitions: <Subject 1> is Ann: a. <Subject 2> is Bo: b. summary: x'
    assert prepend_words(two, 'nnwmn').startswith('subject_definitions: The look is nnwmn. <Subject 1>')
    assert prepend_words('a cat', 'sks') == 'sks, a cat'
    assert prepend_words(prepend_words(one, 'nnwmn woman'), 'nnwmn woman') == prepend_words(one, 'nnwmn woman')


def test_waist_up_keeps_the_waist_words_and_says_waist_up(tmp_path):
    # 10 Dec 2026: waist-up from words alone came out mid-thigh 5 of 5 times; with a picture it takes this route too.
    (tmp_path / 'lora-studio').mkdir()
    (tmp_path / 'lora-studio' / 'links.json').write_text(json.dumps({'ann': dict(
        lora='lora-studio/ann.safetensors', prompt_suffix='Wearing a black mini dress, over-knee boots')}), encoding='utf-8')
    me = SimpleNamespace(jobs=SimpleNamespace(port=SimpleNamespace(input_root=tmp_path)))
    item = dict(prompt='integrated_multimodal_description: [Shot 1] medium shot, waist-up. Ann sits.',
                media=dict(first=dict(file='freevideo/storyboard/p.png'), references=[dict(file='f.png')]))
    resolved = dict(people=[dict(card='ann')], waist=True,
                    subjects=[dict(name='Ann', description='Long dark hair, black coat, over-knee boots')])
    assert Productions._first_with_lora(me, item, resolved)
    assert item['media'] == dict(first=dict(file='freevideo/storyboard/p.png'))
    assert 'Ann is Long dark hair, black coat.' in item['prompt'] and 'boots' not in item['prompt']
    assert 'Wearing a black dress.' in item['prompt'] and 'chest-up' not in item['prompt']
    from freevideo_engine.agent import drama
    assert drama.SHOT_SIZES['medium_waist']['hold'] in item['prompt']
