import unittest

from freevideo_engine.agent import schema, spec
from freevideo_engine.agent.cast import Cast


class CastHeight(unittest.TestCase):
    def test_schema_takes_a_height(self):
        schema.validate(schema.cast_schema('create'), dict(name='James', height_cm=185))
        schema.validate(schema.cast_schema('update'), dict(height_cm=None, revision=1))
        with self.assertRaises(spec.SpecError):
            schema.validate(schema.cast_schema('update'), dict(height_cm=500, revision=1))

    def test_height_is_a_change_on_an_older_card(self):
        store = Cast.__new__(Cast)
        card = dict(name='James', description=None, images=[], candidates=[], voice=None)
        self.assertEqual(store._changes(card, dict(height_cm=185), 'user'), dict(height_cm=185))
        self.assertEqual(store._changes(card, dict(height_cm=None), 'user'), {})
        self.assertEqual(store._changes(dict(card, height_cm=185), dict(height_cm=185), 'user'), {})


if __name__ == '__main__':
    unittest.main()
