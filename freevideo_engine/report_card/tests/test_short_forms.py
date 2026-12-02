import unittest

from freevideo_engine.agent import builtin_director
from freevideo_engine.report_card.speech import line_flags


def heard(text):
    return [dict(text=w, start=i * .3, end=i * .3 + .25) for i, w in enumerate(text.split())]


class ShortForms(unittest.TestCase):
    LINE = "You said nine o'clock. It is twenty past eleven, and you are still here."

    def test_contracted_speech_is_the_line(self):
        self.assertEqual(line_flags([self.LINE], heard("You said nine o'clock. It's twenty past eleven and you're still here.")), [])
        self.assertEqual(line_flags(["I would have waited until morning."], heard("I'd have waited until morning.")), [])

    def test_full_speech_of_a_contracted_line(self):
        self.assertEqual(line_flags(["I don't know."], heard('I do not know.')), [])

    def test_other_words_are_still_not_the_line(self):
        self.assertEqual([f['check'] for f in line_flags([self.LINE], heard('The weather is lovely today and I think we should go'))], ['line'])
        self.assertEqual([f['check'] for f in line_flags(['I would have waited until morning.'], heard('I waited'))], ['line'])


class LeastBad(unittest.TestCase):
    def take(self, number, *problems):
        return dict(take=number, qa=dict(ok=False, problems=list(problems), notes=[]))

    def test_wrong_person_loses_to_more_small_problems(self):
        wrong = self.take(1, "Scarlett's face 0.23, under 0.72")
        right = self.take(2, 'Line not heard clearly: "x"', 'Picture freezes at 3 s', "Scarlett's face 0.84")
        right['qa']['notes'] = ["Scarlett's face 0.84"]
        right['qa']['problems'] = right['qa']['problems'][:2]
        self.assertEqual(min([wrong, right], key=builtin_director._least_bad)['take'], 2)

    def test_fewest_problems_then_truest_face(self):
        a = self.take(1, "Ava's face 0.66, under 0.72", 'Picture freezes at 3 s')
        b = self.take(2, "Ava's face 0.61, under 0.72")
        c = self.take(3, "Ava's face 0.69, under 0.72")
        self.assertEqual(min([a, b, c], key=builtin_director._least_bad)['take'], 3)


if __name__ == '__main__':
    unittest.main()
