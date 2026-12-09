"""One sound effect from words, run as its own process in the Sound Studio's Python (fork addition, 9 Dec 2026).

MOSS-SoundEffect v2.0 (OpenMOSS, Apache 2.0): text to sound, up to 30 s at 48 kHz. It needs packages Eclipse's own
Python does not carry, so sound_studio.py starts this file with the Python it set up; it imports nothing from Eclipse.

stdin:  {"prompt", "seconds", "seed", "steps", "output": a .wav path, "model": a folder or a Hugging Face repo id}
stdout: its last line is {"ok": true, "rate", "seconds"} or {"ok": false, "why"}
"""
import json
import os
import sys


def save_wav(path, wave, rate):
    """16-bit PCM with the standard library: torchaudio.save needs TorchCodec and FFmpeg DLLs a fresh Windows PC lacks."""
    import wave as wav
    samples = (wave.clamp(-1, 1) * 32767).round().short()                 # [channels, frames]
    with wav.open(str(path), 'wb') as out:
        out.setnchannels(samples.shape[0])
        out.setsampwidth(2)
        out.setframerate(rate)
        out.writeframes(samples.T.contiguous().numpy().tobytes())


def main():
    job = json.load(sys.stdin)
    # The model's compile step needs a C compiler and minutes on the first sound; without it the sound is the same.
    os.environ.setdefault('TORCHDYNAMO_DISABLE', '1')
    try:
        import torch
        from moss_soundeffect_v2 import MossSoundEffectPipeline
    except Exception as error:   # noqa: BLE001 - said in plain words on the page
        print(json.dumps(dict(ok=False, why='a package is missing (%s)' % error)))
        return 0
    device = 'cuda' if torch.cuda.is_available() else 'cpu'
    try:
        pipe = MossSoundEffectPipeline.from_pretrained(job['model'], device=device,
                                                       torch_dtype=torch.bfloat16 if device == 'cuda' else torch.float32)
        audio = pipe(prompt=job['prompt'], seconds=float(job['seconds']), num_inference_steps=int(job.get('steps') or 100),
                     cfg_scale=4.0, sigma_shift=5.0, seed=int(job.get('seed') or 0))
        wave = audio[0].detach().float().cpu()
        save_wav(job['output'], wave, int(pipe.sample_rate))
    except Exception as error:   # noqa: BLE001
        memory = 'out of memory' in str(error).lower()
        print(json.dumps(dict(ok=False, why='out_of_memory' if memory else str(error)[:300] or type(error).__name__)))
        return 0
    print(json.dumps(dict(ok=True, rate=int(pipe.sample_rate), seconds=wave.shape[-1] / float(pipe.sample_rate))))
    return 0


if __name__ == '__main__':
    sys.exit(main())
