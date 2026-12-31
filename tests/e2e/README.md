# Eclipse browser tests

With Python 3.12 and Node 22 on Linux, run from the checkout:

```sh
cd tests/e2e && npm ci && npm run local
```

This installs Playwright's Chromium, caches the pinned ComfyUI checkout and its CPU Python environment in `.cache/`, then starts Eclipse at 127.0.0.1:8188. Leave that port free. No GPU or models are needed. Each run has temporary input, output and user directories and uses `ECLIPSE_FAKE_TAKES=1`. If Chromium is already installed, use `ECLIPSE_E2E_CHROMIUM=/path/to/chromium npm test` after `npm ci` to use it.

The tests cover:

1. Home, Video, Pictures, Films, Cast, Edit, Creations and Settings, including browser errors and Eclipse's page-health reports.
2. Pasting a two-shot screenplay, following its takes, and checking the joined video and branded end-card pixels.
3. Moving shots up and down and checking the saved order and new cut.
4. Opening the film's two-shot edit, adding a title, and decoding the exported MP4.
5. Making a delivery pack, checking its four frame shapes and thumbnail, and checking captions or the reason they are absent.
6. Opening the Look picker and checking its presets and None default.
7. Building a scene with nobody, one person, a picture and two people, and what each sends (`scene.spec.mjs`).

The navigation test records a known failure only for the startup console errors listed in the test: optional Eclipse and ComfyUI requests and an early graph access. A new console error, an uncaught exception, an Eclipse health problem or a screen that fails to open still fails the job.

The job uploads the 1280×800 screenshots, ComfyUI log and any failure traces as `eclipse-e2e-screens-and-log`. Locally these are in `screenshots/`, `comfyui.log` and `test-results/`.
