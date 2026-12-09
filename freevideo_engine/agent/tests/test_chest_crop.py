"""The chest-up start picture is cut from what the picture model draws (7 Dec 2026: four tries came out hips- or thigh-up)."""
from PIL import Image

from freevideo_engine import storyboard


def test_chest_box_keeps_the_shape_and_centres_the_face():
    box = storyboard.chest_box((832, 1472), (366, 300, 466, 420))   # a 120 px face in a hips-up picture
    left, top, right, bottom = box
    assert abs((right - left) / (bottom - top) - 832 / 1472) < .01
    assert top < 300 and bottom > 420 + 1.5 * 120
    assert abs((left + right) / 2 - 416) <= 1


def test_a_picture_already_chest_up_is_left_alone():
    assert storyboard.chest_box((832, 1472), (266, 300, 566, 750)) is None


def test_the_box_stays_inside_the_picture():
    left, top, right, bottom = storyboard.chest_box((832, 1472), (0, 5, 80, 105))
    assert left >= 0 and top >= 0 and right <= 832 and bottom <= 1472


def test_keep_crops_the_film_frame_and_the_reference(tmp_path, monkeypatch):
    out, inp = tmp_path / 'out', tmp_path / 'in'
    (out / storyboard.FOLDER).mkdir(parents=True)
    picture = Image.new('RGB', (832, 1472), 'white')
    picture.paste((255, 0, 0), (366, 300, 466, 420))
    picture.save(out / storyboard.FOLDER / 'p.png')
    monkeypatch.setattr(storyboard, 'one_face', lambda path: (366, 300, 466, 420))
    kept = storyboard.keep(out, inp, storyboard.FOLDER + '/p.png', crop='chest')
    assert kept['cropped'] is True
    frame = Image.open(inp / kept['frame'])
    assert frame.size == (832, 1472)
    # The face fills far more of the frame than before.
    red = sum(1 for x in range(0, 832, 8) for y in range(0, 1472, 8) if frame.getpixel((x, y))[0] > 200 and frame.getpixel((x, y))[1] < 80)
    assert red * 64 > 3 * 100 * 120
    assert Image.open(inp / kept['reference']).size == (832, 1472)
    plain = storyboard.keep(out, inp, storyboard.FOLDER + '/p.png')
    assert 'cropped' not in plain


def test_waist_box_runs_to_the_natural_waist():
    face = (366, 300, 466, 420)   # a 120 px face in a thigh-up picture
    chest = storyboard.chest_box((832, 1472), face)
    left, top, right, bottom = storyboard.chest_box((832, 1472), face, 'waist')
    assert abs((right - left) / (bottom - top) - 832 / 1472) < .01
    assert bottom > chest[3] and bottom > 420 + 2.5 * 120
    # the face is about a quarter of the frame height, as in the 10 Dec 2026 test that held waist-up
    assert .2 < 120 / (bottom - top) < .26


def test_keep_crops_waist_up_and_refuses_unknown_crops(tmp_path, monkeypatch):
    out, inp = tmp_path / 'out', tmp_path / 'in'
    (out / storyboard.FOLDER).mkdir(parents=True)
    Image.new('RGB', (832, 1472), 'white').save(out / storyboard.FOLDER / 'p.png')
    monkeypatch.setattr(storyboard, 'one_face', lambda path: (366, 200, 466, 320))
    assert storyboard.keep(out, inp, storyboard.FOLDER + '/p.png', crop='waist')['cropped'] is True
    assert 'cropped' not in storyboard.keep(out, inp, storyboard.FOLDER + '/p.png', crop='knees')
