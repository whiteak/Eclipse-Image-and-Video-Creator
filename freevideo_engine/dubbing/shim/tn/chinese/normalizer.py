"""Stand-in normalizer; see ../../README.txt. Eclipse never asks dots.tts to normalise text."""


class Normalizer:
    def __init__(self, *args, **kwargs):
        pass

    def normalize(self, text):
        raise RuntimeError('text normalisation is not installed with Eclipse\'s dots.tts')
