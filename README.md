<div align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="web/assets/freevideo.svg">
    <img alt="Eclipse Image and Video Creator" src="web/assets/freevideo-light.svg" width="65%">
  </picture>
</div>

<p align="center"><b>Eclipse Image and Video Creator</b> makes pictures, videos and whole films on your own computer: write or paste a story, and Eclipse storyboards it, films every shot, checks each take, reshoots weak ones, joins them and adds your end card.</p>

<p align="center">Eclipse is built on <a href="https://github.com/FlashML-org/FreeVideo">FreeVideo</a> by FlashML (Apache-2.0). The original licence, notices and credits are kept below and in <a href="NOTICE">NOTICE</a>.</p>

## What it does

- **Films from a story.** A chatbot writes the script, you paste it into **Films**, and Eclipse draws a storyboard, films each shot, judges every take and joins the film with sound evened out and your brand's end card.
- **Cast cards.** Save each character's pictures, outfit, height and voice once, so they look the same in every shot. Put people in a prompt with `@Name`.
- **Every take is checked.** The Report Card scores each face against its cast card, listens for the spoken line, and checks loudness, cuts, hands, clothes and the set. Weak takes are reshot, and faces just under the bar are redrawn from the cast card photos.
- **Pictures.** H3 Image and Qwen-Image for stills, posters and starting frames, with a face check against your cast.
- **LoRA Studio.** Train your own character, vehicle, product or style LoRA on this computer. See the [LoRA Studio guide](docs/LoRA-Studio.md).
- **Editing and finishing.** A timeline editor, film looks, brand end cards in wide and tall, captions, upscaling and 60 fps.
- **Sound Studio.** Sound effects and music made on this computer, with a library that feeds the editor.
- **Runs locally.** MiniMax H3 video on NVIDIA cards from 8 GB of video memory and 16 GB of RAM, using FreeVideo's low-memory engine.

## Requirements

- Windows 10 or 11 (64-bit) or Linux, with an NVIDIA graphics card of compute capability 8.0 or newer (RTX 30 series or later).
- 16 GB of RAM at least; more helps with films.
- Plenty of free disk space: the video, picture and voice models together take well over 100 GB.
- [Git](https://git-scm.com/downloads).
- The face and speech checkers are set up from inside Eclipse (see [After installing](#after-installing)). Without them, films still work but faces and spoken lines are not scored. Read [Licences](#licences) before selling videos.

## Install

There is no installer download for Eclipse yet. Install it from this repository.

### Windows

```bat
git clone https://github.com/whiteak/Eclipse-Image-and-Video-Creator.git Eclipse
cd Eclipse
setup.cmd
```

Setup installs ComfyUI, the runtime and the models, then opens Eclipse in the browser. Afterwards, run `freevideo.cmd` to open it again.

### Into an existing ComfyUI

```bash
cd ComfyUI/custom_nodes
git clone https://github.com/whiteak/Eclipse-Image-and-Video-Creator.git FreeVideo
```

Restart ComfyUI and open `http://127.0.0.1:8188/?freevideo=launch`. Finish the model setup in Eclipse **Settings › Models**.

### Linux

```bash
git clone https://github.com/whiteak/Eclipse-Image-and-Video-Creator.git Eclipse && cd Eclipse
./setup.sh
```

Afterwards, type `freevideo` to open it again. See the [Linux guide](docs/Linux.md).

### After installing

1. Open **Settings › Models** and press **Check and install** for the video and picture models.
2. Open **Settings › Page check › Film checks** and press **Set up** for the face check and the speech check. Each gets its own Python under your home folder (`~/.eclipse/checkers`), so nothing on the computer needs to be set up by hand.
3. Add your characters in **Cast** and your brand in **Settings › Brand**. To move cast cards, LoRAs and brands to another computer, see [Second PC](#second-pc).

## Using Eclipse

The side menu has a room for each job: **Home**, **Video**, **Pictures**, **Films**, **Cast**, **Edit**, **Sound Studio**, **Creations** and **Settings**. The three below are the ones that need a word of explanation.

### Paste a film

A film is made from a script that a chatbot writes for you. You do not write the script code yourself.

1. Make a cast card in **Cast** for every character who must look the same across shots.
2. Open **Films** in the side menu (the same page is called **Paste a film** elsewhere in Eclipse). The steps along the top are Script, Check, Storyboard and Shoot.
3. Press **Copy instructions for the chatbot** and paste them into Claude, ChatGPT or any chatbot, with your story at the end. The instructions already name your cast cards.
4. Paste the chatbot's whole reply into the box and press **Check**. Eclipse lists every shot in plain words and warns about anything it cannot film: a name with no cast card, a missing voice, a full disk.
5. Press **Storyboard first (recommended)** to see and correct a picture of each shot before any video is made, or **Make the film now** to skip that.
6. Eclipse films every shot, scores each take, films weak ones again, keeps the best take and joins the film with your end card. A long film takes hours; the page can be closed and the film carries on.

With an **End card** picked under the script, three more choices appear: **Captions** (the words on the picture as they are said, in the brand's colour, for people watching with the sound off), **End card motion** (the logo settling into focus with a sweep of light, or uncovered by a line of light) and **App line** (a small button on the card, such as "Download the app"). A brand can set its own defaults in its `brand.json`: `"captions": {"style": "box"}`, `"reveal": "sweep"`, `"app_line": "..."`.

When it is finished:

- **Open the film** plays it. **Change the film** lets you move shots, pick another take, film one shot again with a note, and join it again.
- **Open in the editor** puts the shots on a timeline in **Edit**.
- **Delivery pack** makes wide, tall and square versions, a thumbnail and captions.
- On a phone, open `/freevideo/review` (see [Phone](#phone)) to watch each shot with its scores and press **Keep it** or **Film it again**.

**Settings › Films & checks** holds the switches that change how films are judged and finished. They take effect after a restart.

### Edit

**Edit** is a timeline editor for anything made in Eclipse or imported from disk.

- **Media** on the left holds your creations and imported files. Drag one onto a track, or press **Import**.
- On the timeline: **Split**, **Cut**, **Ripple delete**, **Remove gaps**, **Speed**, **Reverse**, **Fade in**, **Fade out**, and **Crossfade** or another **Transition** between two clips.
- **Adjust** changes a clip's picture: frame size, scale, rotation, **Colour** (with scopes and **LUT** files), sharpen and effects.
- **Text** adds titles. **Subtitles** can be typed or made with **Auto subtitles**.
- Sound: **Voice** and **Narration** speak typed lines in a cast voice, **Record** takes your microphone, **Replace audio** and **Detach audio** change a clip's own sound, **Mixer** sets each track's level, and **Separate tracks** splits a clip into speech, music and effects.
- A gap on the timeline can be filled with a new shot: select it, write a **Prompt** and press **Generate**.
- **Export** saves the finished video. Edits save themselves and are part of the backup.

### Sound Studio

- **Sound effects.** Press **Set up sound effects** once. It downloads about 14 GB and needs 20 GB free. Then describe a sound ("heavy rain on a tin roof with distant thunder"), choose its length and press **Make sound**. The model is cleared for videos you sell. A video render always goes first: a sound that is being made waits and is made again afterwards.
- **Music.** Describe the music, or pick a style and mood, and press **Make music**.
- **Library.** Everything made here, to play, download or delete. **Send to editor** puts a sound under **Imported** in **Edit**.
- **Voices.** Each character's voice lives on its cast card, so this tab sends you to **Cast**.
- **Mix.** Mixing is done on the editor's tracks; **Open Edit** takes you there.

### Phone

Press **Phone** at the top of the page, switch **Phone access** on and set a password. With the phone on the same Wi-Fi, scan the code or use **Copy link**. The phone gets a simple page for making videos and following films. For the shot-by-shot review page, change the end of that address to `/freevideo/review`. The computer must stay on, and the phone must stay on the same network.

### 18+ content

Off unless you turn it on in **Settings › 18+ content**, which also downloads the add-ons. Every person in a prompt must be an adult, and the cast must be fictional characters or people who have agreed. Turning it off removes the add-ons from every list. A backup never carries this switch to another computer.

### Keeping your work safe

In **Settings › Storage**, type a **Backup folder** on another drive and press **Back up now**. A backup holds cast cards, film scripts and records, brands, LoRAs, edits, finished films, and the sounds and music you made. It does not hold single takes.

## Second PC

Make a backup from Eclipse on your first PC and copy the **whole folder** containing
`last-backup.json` to the second PC. Close Eclipse and ComfyUI on the second PC.
In the Eclipse checkout, double-click **second-pc.cmd** and give it the backup folder
when asked, or run:

```bat
second-pc.cmd --backup "path to your backup folder"
```

The helper checks the PC and model files, opens normal Eclipse setup for review if
needed, sets up the Apache 2.0 AuraFace checker, and restores the backup without
deleting files or replacing newer copies. It saves the backup location and prints
the path to its log. A backup includes film scripts and records, edits and finished
films, but not single takes. Copy those videos separately if you want them on the second PC.
The second PC needs its own one-time set-ups after the restore: **Settings › Models**,
the film checks, and **Set up sound effects** in Sound Studio. 18+ content stays off there
until it is switched on on that PC.
Recreate any additional ComfyUI LoRA folder mappings before restoring.

Use `--check-only` to inspect without installing, restoring, or writing a log.
Use `--yes` to skip prompts on a PC that already has Eclipse. For unattended first
setup, also pass `--accept-model-license` **only after** reviewing the existing
installer's plan and accepting its licenses. The helper does not fetch optional
studio model packs. Review their licenses and install the ones you need from Eclipse.

## Update

Close Eclipse, run `git pull` in the Eclipse folder (or in `custom_nodes/FreeVideo`), and start it again. A change to the page only needs a browser refresh; a change to the engine needs a restart.

Eclipse does not take FreeVideo's releases automatically. `update-fork.cmd` brings in new FreeVideo changes only when you run it, and asks before merging.

## Support

Report bugs in [GitHub Issues](https://github.com/whiteak/Eclipse-Image-and-Video-Creator/issues). Eclipse's **Report a problem** button opens the same page with the details filled in.

## Licences

The code is released under the [Apache License 2.0](LICENSE). The models have their own licences, which matter if you sell what you make:

- **MiniMax H3 video and H3 Image** ([H3 licence](https://huggingface.co/OpenVDN/vdn-minimax-h3-edge/blob/main/LICENSE), [H3 Image licence](https://huggingface.co/MiniMaxAI/MiniMax-H3-Image/blob/main/LICENSE)): outputs may be sold, but not used, shown or distributed in the United States, the European Union, the United Kingdom or South Korea; content shared publicly must say it is machine-generated; and outputs may not train other AI models. Large companies need MiniMax's permission (over US$20 million a year for H3, US$1 million for H3 Image).
- **Not for work you sell:** Qwen-Image 2.1 (Qwen Research License), the older Bandit sound separator (CC BY-NC 4.0; only used when `FREEVIDEO_STEMS=bandit` is set, since the sound splitter is now MRX, MIT licensed), and insightface `buffalo_l` (non-commercial research). Faces are scored with AuraFace (Apache 2.0) by default; `buffalo_l` is only used when `FREEVIDEO_FACE_MODEL=buffalo_l` is set. Pictures that place people only use Qwen-Image 2.1 when it is picked by name.

This is a summary, not legal advice. See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) for every component.

## Credits

Eclipse keeps FreeVideo's credits below.

### Citation

FreeVideo and Eclipse are based on VDN-H3. If you use it in your research, please cite the [Video DeltaNet paper](https://arxiv.org/abs/2609.20744):

```bibtex
@article{xi2026videodeltanet,
  title={Video DeltaNet: A Video-Native Hybrid Attention for Livestream Video Generation},
  author={Xi, Haocheng and Xie, Yiming and Zhao, Hexu and Zhang, Yiwen and Liu, Michael and Creavin, Thomas and Keutzer, Kurt and Li, Xiuyu and Lv, Zhaoyang and Xu, Chenfeng and Feng, Haiwen},
  journal={arXiv preprint arXiv:2609.20744},
  year={2026}
}
```

### FreeVideo team

#### Project team

[Bowen Xue](https://github.com/KBRASK) · [Shuo Yang](https://github.com/andy-yang-1) · [Haocheng Xi](https://github.com/haochengxi) · [Xiaoze Fan](https://github.com/jason-fxz) · [Chenfeng Xu](https://github.com/chenfengxu714)

#### Special thanks

Special thanks to [**AIwood爱屋研究室**](https://space.bilibili.com/503934057) and [**T8star-Aix**](https://space.bilibili.com/385085361) for testing the project and providing valuable feedback.

*Listed in chronological order of participation.*

### Acknowledgment

We thank [OpenVDN](https://github.com/OpenVDN) for [Video DeltaNet / VDN-H3](https://github.com/OpenVDN/vdn-minimax-h3) and its open-source model weights, training code and inference implementation.

We thank Impossible Research for providing computation resources.

We also thank [MiniMax H3](https://huggingface.co/MiniMaxAI/MiniMax-H3) for the base model and the following projects:
[ComfyUI](https://github.com/Comfy-Org/ComfyUI),
[Diffusers](https://github.com/huggingface/diffusers),
[SageAttention](https://github.com/thu-ml/SageAttention),
the [MiniMax H3 latent upscaler](https://huggingface.co/LBH-123-AI/Minimax_h3_latent_Upscaler),
the [H3 text encoder for ComfyUI](https://huggingface.co/t8star/Vdn-Minimax-H3-Comfy) and
[Qt for Python](https://doc.qt.io/qtforpython-6/).
