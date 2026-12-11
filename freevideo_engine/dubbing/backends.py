"""Dubbing backends behind one interface, so a model can be replaced without touching the service.

A backend is built from its model folder, says a line in the voice of one reference recording and
frees its memory in `close`. `speed` above 1 makes the line shorter; `align.fit` uses it to reach a
target duration.
"""
import importlib

REGISTRY = {
    'cosyvoice3': 'freevideo_engine.dubbing.backends:CosyVoice3Backend',
    # 11 Dec 2026: the stronger voice, in a Python of its own (dots.py); the default once a PC listen test agrees.
    'dots': 'freevideo_engine.dubbing.backends:DotsBackend',
}
DEFAULT = 'cosyvoice3'
MAX_REFERENCE_SECONDS = 29.0


class Backend:
    name = ''
    sample_rate = 24000
    languages = ()
    # Whether the reference needs a transcript of what it says
    needs_reference_text = True
    supports_instruction = False

    def __init__(self, model_dir, device='cuda'):
        raise NotImplementedError

    def synth(self, text, reference, reference_text, speed=1.0, instruction=None):
        """Return (mono float32 samples, sample rate)."""
        raise NotImplementedError

    def close(self):
        pass


class CosyVoice3Backend(Backend):
    name = 'cosyvoice3'
    sample_rate = 24000
    languages = ('zh', 'en', 'ja', 'ko', 'de', 'es', 'fr', 'it', 'ru')
    supports_instruction = True

    def __init__(self, model_dir, device='cuda'):
        from .cosyvoice3.build import CosyVoice3
        self.model = CosyVoice3(model_dir, device=device)

    def synth(self, text, reference, reference_text, speed=1.0, instruction=None):
        if instruction:
            samples = self.model.instruct(text, instruction, reference, speed=speed)
        else:
            samples = self.model.zero_shot(text, reference_text, reference, speed=speed)
        return samples, self.sample_rate

    def close(self):
        self.model = None


class DotsBackend(Backend):
    """dots.tts-soar. The model has no speed setting, so a line is made once at its natural pace and `speed` is a
    pitch-kept tempo change of that take: the later passes of `align.fit` cost no new generation and keep one take."""
    name = 'dots'
    sample_rate = 48000
    languages = ('en',)

    def __init__(self, model_dir, device='cuda'):
        import sys
        from . import dots
        shim = str(dots.shim_folder())
        if shim not in sys.path:
            sys.path.append(shim)   # after the installed packages: a real tn or lingua would win
        from dots_tts.runtime import DotsTtsRuntime
        self.steps = dots.STEPS
        self.model = DotsTtsRuntime.from_pretrained(str(model_dir), precision='bfloat16')
        self.sample_rate = int(self.model.sample_rate)
        self.takes = {}

    def synth(self, text, reference, reference_text, speed=1.0, instruction=None):
        import numpy as np
        key = (text, str(reference), reference_text)
        if key not in self.takes:
            result = self.model.generate(text=text, prompt_audio_path=str(reference), prompt_text=reference_text,
                                         num_steps=self.steps)
            audio = result['audio'].float().cpu().numpy().reshape(-1).astype(np.float32)
            self.takes = {key: audio}   # one line at a time: the previous line's take is let go
        audio = self.takes[key]
        if abs(speed - 1.0) < 1e-3:
            return audio.copy(), self.sample_rate
        from .align import stretch
        return stretch(audio, self.sample_rate, speed), self.sample_rate

    def close(self):
        self.model = None
        self.takes = {}


def names():
    return sorted(REGISTRY)


def create(name, model_dir, device='cuda'):
    """Build the named backend; an unknown name raises KeyError."""
    module, _, cls = REGISTRY[name].partition(':')
    return getattr(importlib.import_module(module), cls)(model_dir, device=device)
