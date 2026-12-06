# Polish a finished film on a rented graphics card

Eclipse makes the film on the PC. A rented card with 80 GB or more then redraws each kept take's faces from the
cast card photos (bigger window, no quantising) and makes 4K copies. Nothing here is needed for normal use.

1. On the PC: `python -m freevideo_engine.polish_pack make <output> <input> <film id> polish-pack.zip`
   (kept takes, cast cards and their pictures, LoRA Studio links, finished film; about 1 to 2 GB).
2. Start a pod (RunPod RTX PRO 6000 96 GB or similar, PyTorch image, a storage volume for models).
   Clone this repository, run `./setup.sh`, put the H3 ensemble files in ComfyUI's models, and install the
   upscalers: SeedVR2 (ByteDance-Seed/SeedVR2-7B, Apache-2.0, ComfyUI SeedVR2 video upscaler node) and
   RelayVSR (Comfy-Org/RelayVSR, Apache-2.0, ComfyUI core nodes since 5 Nov 2026).
3. `python -m freevideo_engine.polish_pack unpack polish-pack.zip /workspace/polish` and start Eclipse with
   ComfyUI's output and input folders at `/workspace/polish/output` and `/workspace/polish/input`, with
   `FREEVIDEO_FACE_DETAIL_SIZE=1280x768` and `FREEVIDEO_FACE_MODEL=auraface` (same face check as the PC).
4. Save one ComfyUI API graph per upscaler (`seedvr2.json`, `relayvsr.json`) with `%INPUT%` as the clip and
   `%OUTPUT%` as the saved file prefix, then
   `python -I scripts/polish/pod_polish.py /workspace/polish --upscale seedvr2.json relayvsr.json`.
   It writes `polish-report.json`: face scores before and after each step, seconds taken, and any copy
   whose cast face fell by more than 0.02 (dropped).
5. `python -m freevideo_engine.polish_pack results /workspace/polish polish-back.zip polish-report.json`,
   copy it to the PC, then **stop and delete the pod** (billing runs until it is stopped).
6. On the PC: `python -m freevideo_engine.polish_pack restore <output> <input> polish-back.zip`. Takes that
   changed on the PC since the pack are left alone. A redrawn take keeps its original as
   `video.before-face.mp4` (Undo on the take puts it back).

Licences: the polish does not change the licence of the film it starts from (H3 output stays barred from the
US, EU, UK and South Korea). The upscalers above are Apache-2.0.
