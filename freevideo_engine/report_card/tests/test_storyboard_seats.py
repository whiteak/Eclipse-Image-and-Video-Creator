import unittest

from freevideo_engine import storyboard as sb


class Seats(unittest.TestCase):
    TABLE = ('Scarlett on the left and James on the right sit at the same side of the round table, both turned slightly '
             'toward each other. Scarlett rests her chin on her hand.')

    def test_people_the_words_seat_are_lower(self):
        sat = sb.placements('medium two-shot, waist up', self.TABLE, ['Scarlett', 'James'])
        stood = sb.placements('medium two-shot, waist up', 'Scarlett on the left and James on the right stand by the table.', ['Scarlett', 'James'])
        for a, b in zip(sat, stood):
            self.assertAlmostEqual(a[2], b[2] * sb.SEATED_CROPPED)
            self.assertEqual(a[0], b[0])

    def test_only_the_person_named_as_sitting_sits(self):
        spots = sb.placements('wide', 'James sits at the table. Scarlett stands in the doorway on the right.', ['James', 'Scarlett'])
        self.assertLess(spots[0][2], spots[1][2])
        self.assertTrue(sb.seated('James sits at the table. Scarlett stands.', 'James'))
        self.assertFalse(sb.seated('James sits at the table. Scarlett stands.', 'Scarlett'))

    def test_a_drawn_person_keeps_their_side(self):
        action = ('The waiter stands beside the table on the right, holding a closed leather menu. '
                  'Scarlett and James sit at the table on the left looking up at him.')
        spots = sb.placements('medium shot, waist up', action, ['Scarlett', 'James'], others=['waiter'])
        self.assertTrue(all(x < .6 for x, *_ in spots))
        self.assertGreater(abs(spots[0][0] - spots[1][0]), .15)
        left = sb.placements('medium shot, waist up', action.replace('on the right', 'on the LEFT').replace('on the left looking', 'looking'),
                             ['Scarlett', 'James'], others=['waiter'])
        self.assertTrue(all(x > .4 for x, *_ in left))

    def test_without_others_nothing_moves(self):
        self.assertEqual(sb.placements('medium', 'Ava and Ben stand.', ['Ava', 'Ben']), sb.placements('medium', 'Ava and Ben stand.', ['Ava', 'Ben'], others=()))


if __name__ == '__main__':
    unittest.main()
