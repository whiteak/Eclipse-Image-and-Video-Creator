"""One "Match a video" sound, run as its own process in the foley Python (fork addition, 11 Dec 2026).

HunyuanVideo-Foley (Tencent Hunyuan Community License): the clip's picture and optional words in, 48 kHz sound out, in
time with the picture. foley.py starts this file with the Python its set-up made; it imports nothing from Eclipse.

stdin:  {"video", "prompt", "negative", "seconds", "seed", "steps", "guidance", "output": a .wav path,
         "model_dir", "code_dir", "hf_home"}
stdout: its last line is {"ok": true, "rate", "seconds"} or {"ok": false, "why"} ("out_of_memory" on its own)

The 16 GB card can't hold every part at once (the XXL model alone is 10 GB), so the parts take turns: the picture and
word readers run first and go back to the processor, then the sound model and its decoder run. The model's own code
loads all parts onto one device, so everything is loaded on the processor and moved part by part here.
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
    # Never fetch at run time: the helpers were fetched into hf_home by the set-up.
    os.environ['HF_HOME'] = job['hf_home']
    os.environ['HF_HUB_CACHE'] = os.path.join(job['hf_home'], 'hub')
    os.environ['HF_HUB_OFFLINE'] = '1'
    os.environ['TRANSFORMERS_OFFLINE'] = '1'
    sys.path.insert(0, job['code_dir'])
    try:
        import torch
        from hunyuanvideo_foley.utils.model_utils import load_model, denoise_process
        from hunyuanvideo_foley.utils.feature_utils import feature_process
    except Exception as error:   # noqa: BLE001 - said in plain words on the page
        print(json.dumps(dict(ok=False, why='a package is missing (%s)' % error)))
        return 0
    if not torch.cuda.is_available():
        print(json.dumps(dict(ok=False, why='no NVIDIA graphics card was found')))
        return 0
    gpu, cpu = torch.device('cuda'), torch.device('cpu')
    try:
        torch.manual_seed(int(job.get('seed') or 0))
        models, cfg = load_model(job['model_dir'], os.path.join(job['model_dir'], 'config.yaml'), cpu)
        readers = ('siglip2_model', 'clap_model', 'syncformer_model')
        for name in readers:
            models[name] = models[name].to(gpu)
        models['device'] = gpu
        visual, text, seconds = feature_process(job['video'], job.get('prompt') or '', models, cfg,
                                                neg_prompt=job.get('negative') or None)
        seconds = min(float(seconds), float(job.get('seconds') or seconds))
        for name in readers:
            models[name] = models[name].to(cpu)
        torch.cuda.empty_cache()
        models['foley_model'] = models['foley_model'].to(gpu)
        models['dac_model'] = models['dac_model'].to(gpu)
        audio, rate = denoise_process(visual, text, seconds, models, cfg, guidance_scale=float(job.get('guidance') or 4.5),
                                      num_inference_steps=int(job.get('steps') or 50))
        wave = audio[0].detach().float().cpu()
        if wave.dim() == 1:
            wave = wave.unsqueeze(0)
        save_wav(job['output'], wave, int(rate))
    except Exception as error:   # noqa: BLE001
        memory = 'out of memory' in str(error).lower()
        print(json.dumps(dict(ok=False, why='out_of_memory' if memory else str(error)[:300] or type(error).__name__)))
        return 0
    print(json.dumps(dict(ok=True, rate=int(rate), seconds=wave.shape[-1] / float(rate))))
    return 0


if __name__ == '__main__':
    sys.exit(main())
