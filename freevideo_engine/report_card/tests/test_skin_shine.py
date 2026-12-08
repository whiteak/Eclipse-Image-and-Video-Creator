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


def test_shine_can_be_rolled_off_in_some_clips_only():
    """A film's chest-up close-ups keep their skin as filmed while wider shots are softened (8 Dec 2026)."""
    import tempfile
    from fractions import Fraction
    from pathlib import Path

    import av
    import pytest
    from freevideo_engine.agent import media

    def write(path):
        with av.open(str(path), 'w') as out:
            stream = out.add_stream('libx264', rate=24)
            stream.width, stream.height, stream.pix_fmt = 240, 240, 'yuv444p'
            stream.options = {'crf': '4'}
            for i in range(24):
                frame = av.VideoFrame.from_ndarray(picture(), format='rgb24')
                frame.pts, frame.time_base = i, Fraction(1, 24)
                for packet in stream.encode(frame):
                    out.mux(packet)
            for packet in stream.encode():
                out.mux(packet)

    with tempfile.TemporaryDirectory() as folder:
        folder = Path(folder)
        write(folder / 'a.mp4')
        write(folder / 'b.mp4')
        media.assemble([folder / 'a.mp4', folder / 'b.mp4'], folder / 'film.mp4', audio=False, skin_shine=[True, False])
        with av.open(str(folder / 'film.mp4')) as container:
            frames = [f.to_ndarray(format='rgb24') for f in container.decode(container.streams.video[0])]
        assert frames[12][120, 60].mean() < picture()[120, 60].mean() - 10    # first clip softened
        assert abs(frames[36][120, 60].mean() - picture()[120, 60].mean()) < 5  # second clip as filmed
        with pytest.raises(ValueError):
            media.assemble([folder / 'a.mp4', folder / 'b.mp4'], folder / 'bad.mp4', audio=False, skin_shine=[True])
        media.assemble([folder / 'a.mp4', folder / 'b.mp4'], folder / 'half.mp4', audio=False, skin_shine=[1., .5])
        with av.open(str(folder / 'half.mp4')) as container:
            halves = [f.to_ndarray(format='rgb24') for f in container.decode(container.streams.video[0])]
        full, half, filmed = halves[12][120, 60].mean(), halves[36][120, 60].mean(), picture()[120, 60].mean()
        assert full < half < filmed - 3                                         # a share softens less
        with pytest.raises(ValueError):
            media.assemble([folder / 'a.mp4', folder / 'b.mp4'], folder / 'bad.mp4', audio=False, skin_shine=[True, 2])
