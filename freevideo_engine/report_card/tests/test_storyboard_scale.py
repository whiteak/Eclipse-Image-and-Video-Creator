"""People placed in one storyboard picture share one scale, whatever photo each is cut from (2 Dec 2026: a seated
James came out nearly twice the size of a standing Scarlett)."""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from PIL import Image, ImageDraw

from freevideo_engine import storyboard

SKIN = (224, 172, 140)


def photo(path, size, body, face):
    """A plain-backdrop photo: a dark body box with a skin-coloured face box at its top."""
    picture = Image.new('RGB', size, (240, 240, 240))
    draw = ImageDraw.Draw(picture)
    draw.rectangle(body, fill=(30, 40, 90))
    draw.rectangle(face, fill=SKIN)
    picture.save(path)
    return path


def faces(picture):
    """(top, bottom) rows of each skin-coloured run of columns, left to right."""
    rgb = picture.convert('RGB')
    found = {}
    for x in range(0, rgb.width, 2):
        rows = [y for y in range(rgb.height) if all(abs(a - b) < 40 for a, b in zip(rgb.getpixel((x, y)), SKIN))]
        if len(rows) > 8:
            found[x] = (rows[0], rows[-1])
    runs, last = [], None
    for x in sorted(found):
        if last is None or x - last > 20:
            runs.append([])
        runs[-1].append(found[x])
        last = x
    return [(min(t for t, _ in run), max(b for _, b in run)) for run in runs]


class OneScale(unittest.TestCase):
    def place(self, framing_crop, feet, low_for_second):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            Image.new('RGB', (1280, 720), (90, 120, 90)).save(folder / 'set.png')
            # Standing, whole: 900 tall with a 100 face. Seated: 600 tall, with a much larger 160 face.
            standing = photo(folder / 'a.png', (600, 1000), (200, 50, 400, 950), (250, 50, 350, 150))
            seated = photo(folder / 'b.png', (800, 800), (200, 100, 600, 700), (320, 100, 480, 260))
            sizes = {str(standing): 100., str(seated): 160.}
            people = [(standing, .3, feet, .64, framing_crop, 1., framing_crop, 1.),
                      (seated, .7, feet, .64 * low_for_second, framing_crop, 1., framing_crop, low_for_second)]
            with mock.patch.object(storyboard, 'face_height', lambda path: sizes[str(path)]), \
                    mock.patch.object(storyboard, 'depth_silhouette', return_value=None):
                storyboard.composite(folder / 'set.png', people, folder / 'out.png')
            return faces(Image.open(folder / 'out.png'))

    def test_waist_up_faces_match_and_the_seated_head_is_lower(self):
        (top_a, bottom_a), (top_b, bottom_b) = self.place(.52, 1., storyboard.SEATED_CROPPED)
        self.assertAlmostEqual(bottom_a - top_a, bottom_b - top_b, delta=8)
        self.assertGreater(top_b, top_a + 20)
        self.assertGreater(top_a, 0)

    def test_whole_figures_share_a_scale_and_stand_on_the_floor(self):
        (top_a, bottom_a), (top_b, bottom_b) = self.place(1., .95, storyboard.SEATED_WHOLE)
        self.assertAlmostEqual(bottom_a - top_a, bottom_b - top_b, delta=6)
        self.assertGreater(top_b, top_a + 20)

    def test_without_a_face_finder_the_figure_sets_the_size(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            Image.new('RGB', (1280, 720), (90, 120, 90)).save(folder / 'set.png')
            standing = photo(folder / 'a.png', (600, 1000), (200, 50, 400, 950), (250, 50, 350, 150))
            with mock.patch.object(storyboard, 'face_height', lambda path: None), \
                    mock.patch.object(storyboard, 'depth_silhouette', return_value=None):
                storyboard.composite(folder / 'set.png', [(standing, .5, .95, .66, 1.)], folder / 'out.png')
            (top, bottom), = faces(Image.open(folder / 'out.png'))
            self.assertAlmostEqual(bottom - top, 720 * .66 / 9, delta=6)


if __name__ == '__main__':
    unittest.main()


class Sides(unittest.TestCase):
    def test_people_keep_the_sides_of_the_picture_before(self):
        first = storyboard.placements('waist-up', 'James and Scarlett laugh.', ['James', 'Scarlett'])
        kept = storyboard.placements('waist-up', 'James and Scarlett laugh.', ['James', 'Scarlett'], given={'James': .66, 'Scarlett': .34})
        self.assertLess(first[0][0], first[1][0])
        self.assertGreater(kept[0][0], kept[1][0])

    def test_words_that_give_a_side_win(self):
        spots = storyboard.placements('waist-up', 'James on the left, Scarlett on the right.', ['James', 'Scarlett'],
                                      given={'James': .66, 'Scarlett': .34})
        self.assertLess(spots[0][0], spots[1][0])

    def test_close_neighbours_are_made_smaller_together(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            Image.new('RGB', (1280, 720), (90, 120, 90)).save(folder / 'set.png')
            a = photo(folder / 'a.png', (600, 1000), (100, 50, 500, 950), (250, 50, 350, 150))
            b = photo(folder / 'b.png', (600, 1000), (100, 50, 500, 950), (250, 50, 350, 150))
            def run(xs):
                people = [(path, x, 1., .64, .52, 1., .52, 1.) for path, x in zip((a, b), xs)]
                with mock.patch.object(storyboard, 'face_height', lambda path: 100.), \
                        mock.patch.object(storyboard, 'depth_silhouette', return_value=None):
                    storyboard.composite(folder / 'set.png', people, folder / 'out.png')
                return [bottom - top for top, bottom in faces(Image.open(folder / 'out.png'))]
            apart, close = run((.3, .7)), run((.2, .4))
            self.assertEqual(len(close), 2)
            self.assertLess(close[0], apart[0] - 10)
            self.assertAlmostEqual(close[0], close[1], delta=4)

    def test_two_cast_beside_a_drawn_person_use_the_width_of_their_part(self):
        spots = storyboard.placements('medium', 'The waiter stands on the right. James and Scarlett sit at the table.',
                                      ['James', 'Scarlett'], others=['waiter'])
        self.assertGreater(spots[1][0] - spots[0][0], .3)
        self.assertLess(spots[1][0], .55)

    def test_the_face_stands_at_the_given_place_whatever_the_arms_do(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            Image.new('RGB', (1280, 720), (90, 120, 90)).save(folder / 'set.png')
            # The body reaches far to the right of the face (an arm held out).
            a = photo(folder / 'a.png', (900, 1000), (100, 50, 800, 950), (150, 50, 250, 150))
            with mock.patch.object(storyboard, 'face_height', lambda path: 100.), \
                    mock.patch.object(storyboard, 'face_middle', lambda path: 200.), \
                    mock.patch.object(storyboard, 'depth_silhouette', return_value=None):
                storyboard.composite(folder / 'set.png', [(a, .5, 1., .64, .52, 1., .52, 1.)], folder / 'out.png')
            rgb = Image.open(folder / 'out.png').convert('RGB')
            columns = [x for x in range(rgb.width) if any(all(abs(c - d) < 40 for c, d in zip(rgb.getpixel((x, y)), SKIN)) for y in range(0, rgb.height, 4))]
            self.assertAlmostEqual((columns[0] + columns[-1]) / 2, 640, delta=12)
