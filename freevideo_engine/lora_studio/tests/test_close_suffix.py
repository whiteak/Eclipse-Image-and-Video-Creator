import json

from freevideo_engine.lora_studio import cast_loras


class Folders:
    def __init__(self, root):
        self.root = root

    def get_input_directory(self):
        return str(self.root)


def run(tmp_path, text):
    (tmp_path / 'lora-studio').mkdir()
    (tmp_path / 'lora-studio' / 'links.json').write_text(json.dumps(
        {'ann': dict(prompt_suffix='Wearing a black mini dress, over-knee boots')}), encoding='utf-8')
    media = dict(references=[dict(file='a.png', cast='ann')])
    return cast_loras.recipe(text, media, 720, 1280, folders=Folders(tmp_path))[0]


FILM = 'summary: x\n\nretention_analysis:\n<Subject 1>: %s.\n\ndetailed_description:\nAnn sits.'


def test_chest_up_film_shot_drops_lower_outfit_words(tmp_path):
    text = run(tmp_path, FILM % 'face kept; the frame stays chest-up, nothing below the chest is seen')
    assert 'Wearing a black mini dress' in text and 'boots' not in text


def test_other_shots_keep_the_whole_suffix(tmp_path):
    assert 'over-knee boots' in run(tmp_path, FILM % 'clothing kept')
