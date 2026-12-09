"""A film's child job limit grows with its shots, so a long film with best-of takes and reshoots doesn't stop part way."""
import unittest

from freevideo_engine.agent.productions_support import child_limit, MAX_CHILDREN


class ChildLimit(unittest.TestCase):
    def test_short_films_keep_the_old_limit(self):
        self.assertEqual(child_limit(dict(shots=[{}] * 3)), MAX_CHILDREN)
        self.assertEqual(child_limit({}), MAX_CHILDREN)

    def test_long_films_get_room_for_best_of_three_and_reshoots(self):
        # 13 shots x (3 takes + 4 reshoots + a face pass) and the joins
        self.assertGreaterEqual(child_limit(dict(shots=[{}] * 13)), 13 * 8 + 4)


if __name__ == '__main__':
    unittest.main()
