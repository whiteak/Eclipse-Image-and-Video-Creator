"""Soften skin shine: bright highlights on skin come down; whites and other colours stay as filmed (7 Dec 2026)."""
import numpy as np

from freevideo_engine import film_look


def picture():
    img = np.zeros((240, 240, 3), np.uint8)
    img[:, :120] = (205, 150, 120)          # skin
    img[90:150, 30:90] = (250, 225, 210)   # a shine on the skin
    img[:, 120:] = (40, 60, 120)           # a blue wall
    img[90:150, 150:210] = (250, 250, 250)  # a white lamp
    return img


def test_shine_on_skin_comes_down_and_the_rest_stays():
    img = picture()
    out = film_look.skin_shine(img)
    assert out[120, 60].mean() < img[120, 60].mean() - 10       # the shine
    assert abs(int(out[10, 10].mean()) - int(img[10, 10].mean())) <= 3   # plain skin
    assert (out[120, 180] == img[120, 180]).all()                # the lamp
    assert (out[10, 200] == img[10, 200]).all()                  # the wall


def test_no_skin_no_change():
    img = np.full((64, 64, 3), (30, 80, 160), np.uint8)
    assert film_look.skin_shine(img) is img
