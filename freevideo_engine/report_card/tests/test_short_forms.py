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


class Numbers(unittest.TestCase):
    LINE = "You said nine o'clock. It is twenty past eleven, and you are still here."

    def flags(self, text):
        words = [dict(text=w.strip(' .,!?;:"'), start=i * .3, end=i * .3 + .25) for i, w in enumerate(text.split())]
        return [f['check'] for f in line_flags([self.LINE], words)]

    def test_digits_are_the_spelled_numbers(self):
        # What the hearing wrote for three correct takes that failed (2 Dec 2026).
        self.assertEqual(self.flags("You said 9 o 'clock. It is 20 past 11, and you are still here."), [])
        self.assertEqual(self.flags("You said 9 o 'clock it is 20 past 11 and you are still here"), [])

    def test_words_besides_the_line_are_a_problem(self):
        self.assertEqual(self.flags("You said, Line not heard clearly. You said nine o 'clock. It is twenty past eleven and you are still here."), ['speech'])
        self.assertEqual(self.flags("You said 9 o 'clock. You said 9 o 'clock. It is 20 past 11 and you are still here."), ['speech'])

    def test_the_line_alone_passes(self):
        self.assertEqual(self.flags(self.LINE), [])

    def test_take_check_counts_digits_too(self):
        from freevideo_engine.agent import take_qa
        self.assertEqual(take_qa._words("It's 20 past 11"), take_qa._words('It is twenty past eleven'))


class ReshootNote(unittest.TestCase):
    def test_no_line_reaches_the_prompt(self):
        from freevideo_engine.agent.production import unspoken
        note = unspoken('Problems last time: Line not heard clearly: "You said nine o\'clock. It is twenty past eleven."; '
                        'line not heard: You said nine o\'clock; Scarlett\'s face 0.23, under 0.72')
        self.assertNotIn('"', note)
        self.assertNotIn('nine', note)
        self.assertNotIn('Line not heard clearly', note)
        self.assertNotIn('0.23', note)
        self.assertIn("Scarlett's face matches the reference exactly", note)

    def test_a_cut_off_quote_is_removed(self):
        from freevideo_engine.agent.production import unspoken
        self.assertNotIn('nine', unspoken('Line not heard clearly: "You said nine o\'clock. It is twenty past el'))

    def test_any_other_quotation_is_removed(self):
        from freevideo_engine.agent.production import unspoken
        self.assertEqual(unspoken('She should say "hello there" warmly.'), 'She should say warmly.')


class StretchedWord(unittest.TestCase):
    def test_a_first_word_spread_over_silence_rejoins_its_line(self):
        from freevideo_engine.report_card.speech import settled
        # As heard on two takes of "To being late." that failed the line check.
        words = [dict(text='to', start=1.10, end=2.48), dict(text='being', start=6.80, end=7.02), dict(text='late.', start=7.02, end=7.32)]
        fixed = settled(words)
        self.assertAlmostEqual(fixed[0]['end'], 6.80)
        self.assertGreater(fixed[0]['start'], 6.4)
        self.assertEqual(words[0]['start'], 1.10)   # the input is left alone
        self.assertEqual(line_flags(['To being late.'], [dict(w, text=w['text'].strip('.')) for w in fixed]), [])

    def test_ordinary_words_and_real_pauses_stay(self):
        from freevideo_engine.report_card.speech import settled
        words = [dict(text='Wait.', start=1.0, end=1.4), dict(text='Come', start=4.0, end=4.3), dict(text='back.', start=4.3, end=4.7)]
        self.assertEqual(settled(words), words)
