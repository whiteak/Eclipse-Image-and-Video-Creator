# PC test queue

Runs a night's PC tests back to back, with Eclipse already started and nothing else rendering.

    python scripts\pc_queue.py tests\pc-queue\tonight.json --out C:\Projects\eclipse-tests\queue --set output=<ComfyUI output folder> --set input=<ComfyUI input folder>

- A failed step does not stop the rest. `results.md` in the out folder says what passed, failed or is left to do by hand.
- Running the same command again carries on from where it stopped and gives failed steps another go. `--again` starts over.
- `--only id,id` runs just those steps. An empty file named `STOP` in the out folder stops the queue between steps.
- Step types and their fields are described at the top of `scripts/pc_queue.py`.

`tonight.json` is the list for 9 Dec 2026. It downloads two models on first use: the stronger prompt model (17.5 GB) and
the Sound Studio effects model (about 14 GB).

## Standard test film

The same short film (3 shots, fixed seeds) after every big update, set against the run before:

    python scripts\pc_queue.py tests\pc-queue\standard.json --again --out C:\Projects\eclipse-tests\standard --set history=C:\Projects\eclipse-tests\standard-history --set label=<commit>

The second step fails when something got worse: the film did not finish, a shot needed more takes, a new problem
appeared, a cast face dropped by more than 0.03, or the film took over 20% longer. `standard-history\latest.md` says
what changed in words. Do not edit `standard-film.json`: a changed film cannot be compared with earlier runs.
