Stand-ins for two imports of dots.tts (dots_tts/utils/text.py) that its own Python leaves out: WeTextProcessing
("tn", needs pynini, which has no Windows build) and lingua (a language guesser of a few hundred MB). Eclipse calls
dots.tts with normalize_text=False and language=None, so neither is ever asked to do anything; if one is, it says so.
Put on sys.path only by the dots backend (backends.DotsBackend), never in Eclipse's own Python.
