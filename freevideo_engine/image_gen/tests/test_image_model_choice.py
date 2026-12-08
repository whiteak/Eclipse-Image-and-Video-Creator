"""A request that names no picture model never falls to Qwen-Image 2.1 (non-commercial) while another is ready."""
import unittest

from freevideo_engine.image_gen import image_model


def info(*ready):
    return dict(models=[dict(id=model, ready=True) for model in ready])


class ChooseTest(unittest.TestCase):
    def test_remembered_qwen_is_not_carried_over_when_h3_is_ready(self):
        self.assertEqual(image_model.choose(info(image_model.QWEN, image_model.H3), image_model.QWEN), image_model.H3)

    def test_remembered_qwen_falls_to_moss_without_h3(self):
        self.assertEqual(image_model.choose(info(image_model.QWEN, image_model.MOSS), image_model.QWEN), image_model.MOSS)

    def test_remembered_safe_model_is_kept(self):
        self.assertEqual(image_model.choose(info(image_model.QWEN, image_model.H3, image_model.MOSS), image_model.MOSS),
                         image_model.MOSS)

    def test_qwen_alone_is_still_used(self):
        self.assertEqual(image_model.choose(info(image_model.QWEN), image_model.QWEN), image_model.QWEN)
        self.assertEqual(image_model.choose(info()), image_model.QWEN)


if __name__ == '__main__':
    unittest.main()
