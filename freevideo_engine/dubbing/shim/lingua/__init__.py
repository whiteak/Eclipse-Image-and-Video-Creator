"""Stand-in for lingua; see ../README.txt. Eclipse never asks dots.tts to guess a language."""


class Language:
    @staticmethod
    def all():
        return ()


class LanguageDetectorBuilder:
    @staticmethod
    def from_languages(*languages):
        raise RuntimeError('language detection is not installed with Eclipse\'s dots.tts')
