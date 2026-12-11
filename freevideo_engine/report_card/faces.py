"""Face scores of a take against cast card pictures, run as its own process in any Python that has insightface.

The Report Card starts this file with the Python it finds (Eclipse's own when insightface is installed there, else
FREEVIDEO_FACE_PYTHON, else C:\\LocalAI\\facecheck), so ComfyUI's process never loads onnxruntime. It reads one JSON
object on stdin and writes one on stdout; it imports nothing from Eclipse.

stdin:  {"video": path, "refs": {name: [picture paths]}, "step": seconds, "mouth": optional [first, last] frame,
         "model": optional model pack name (buffalo_l), "root": optional folder holding models/<name>/ for it,
         "angles": optional {name: [pictures of the person turned: three-quarter, side]}}
stdout: {"fps", "frames", "width", "height", "refs": {name: pictures used}, "samples": [{"t", "faces": [...]}]}
Each face: {"name" (closest card, or null without cards), "score" (cosine, buffalo_l), "box": [x0, y0, x1, y1]}, and for a
face turned at least ANGLE_FROM with angled pictures of its card, "angle": its best score against one of them.
"""
import json
import sys

ANGLE_FROM = .3   # a face turned this far (turn(); about 0.5 is three-quarter) is also scored against the angled pictures


def turn(face):
    """Which way the face is turned across the screen, from its eyes and nose: 0 facing the camera, negative looking
    screen left, positive screen right (about +-0.5 three-quarters, +-2 or more in profile); None without landmarks."""
    kps = getattr(face, 'kps', None)
    if kps is None or len(kps) < 3:
        return None
    left, right, nose = kps[0], kps[1], kps[2]
    span = abs(float(right[0]) - float(left[0]))
    if span < 1:
        return None
    return round((float(nose[0]) - (float(left[0]) + float(right[0])) / 2) / span * 2, 3)


def main():
    import cv2
    import numpy as np
    from insightface.app import FaceAnalysis

    job = json.load(sys.stdin)
    pack = dict(name=job.get('model') or 'buffalo_l', providers=['CPUExecutionProvider'])
    if job.get('root'):
        pack['root'] = job['root']      # a pack Eclipse fetched itself (auraface) sits under <root>/models/<name>/
    app = FaceAnalysis(allowed_modules=['detection', 'recognition'], **pack)
    app.prepare(ctx_id=-1, det_size=(640, 640))

    refs, used = {}, {}
    for name, paths in (job.get('refs') or {}).items():
        vectors = []
        for path in paths:
            image = cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_COLOR)
            faces = app.get(image) if image is not None else []
            if faces:
                vectors.append(max(faces, key=lambda f: f.bbox[2] - f.bbox[0]).normed_embedding)
                used.setdefault(name, []).append(path)
        if vectors:
            mean = np.mean(vectors, 0)
            refs[name] = mean / np.linalg.norm(mean)

    # Angled pictures are kept one by one, not averaged: a three-quarter face is closest to one picture at its angle.
    angles = {}
    for name, paths in (job.get('angles') or {}).items():
        for path in paths:
            image = cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_COLOR)
            faces = app.get(image) if image is not None else []
            if faces:
                angles.setdefault(name, []).append(max(faces, key=lambda f: f.bbox[2] - f.bbox[0]).normed_embedding)

    capture = cv2.VideoCapture(job['video'])
    fps = capture.get(cv2.CAP_PROP_FPS) or 24.
    frames = int(capture.get(cv2.CAP_PROP_FRAME_COUNT))
    step = max(1, round(float(job.get('step') or 1.) * fps))
    samples, width, height = [], 0, 0
    still = None
    if str(job['video']).lower().endswith(('.png', '.jpg', '.jpeg', '.webp')):
        # A picture (a storyboard frame) is one sample at 0 s.
        still = cv2.imdecode(np.fromfile(job['video'], np.uint8), cv2.IMREAD_COLOR)
        fps, frames = 24., 1 if still is not None else 0
    for index in range(0, frames, step):
        if still is not None:
            ok, image = True, still
        else:
            capture.set(cv2.CAP_PROP_POS_FRAMES, index)
            ok, image = capture.read()
        if not ok:
            break
        height, width = image.shape[:2]
        row = []
        for face in app.get(image):
            scores = {name: float(face.normed_embedding @ vector) for name, vector in refs.items()}
            look = turn(face)
            angled = {}
            if look is not None and abs(look) >= ANGLE_FROM:
                angled = {name: max(float(face.normed_embedding @ vector) for vector in vectors)
                          for name, vectors in angles.items() if name in scores}
            # The closest card counts the angled pictures too, so a turned face is not given to the wrong person.
            name = max(scores, key=lambda key: max(scores[key], angled.get(key, -1.))) if scores else None
            entry = dict(name=name, score=round(scores[name], 3) if name else None,
                         box=[round(float(v)) for v in face.bbox], look=look)
            if name in angled:
                entry['angle'] = round(angled[name], 3)
            row.append(entry)
        samples.append(dict(t=round(index / fps, 3), faces=row))
    mouth, mouths = [], []
    if job.get('mouth'):   # [first, last] frame: lip opening of the biggest face on every frame, for the lip-sync check
        lips = FaceAnalysis(allowed_modules=['detection', 'landmark_2d_106'], **pack)
        lips.prepare(ctx_id=-1, det_size=(640, 640))
        first, last = job['mouth']
        capture.set(cv2.CAP_PROP_POS_FRAMES, first)
        for _ in range(first, last + 1):
            ok, image = capture.read()
            if not ok:
                break
            faces = lips.get(image)

            def opening(face):
                k = face.landmark_2d_106
                return round(float(np.linalg.norm(k[71] - k[53]) / np.linalg.norm(k[1] - k[17])), 4)
            # Every face's mouth too (11 Dec 2026), so a two-person take can tie each mouth to a name (report_card.lips).
            mouths.append([dict(box=[round(float(v)) for v in face.bbox], open=opening(face)) for face in faces])
            if not faces:
                mouth.append(None)
                continue
            mouth.append(opening(max(faces, key=lambda f: f.bbox[2] - f.bbox[0])))
    json.dump(dict(fps=fps, frames=frames, width=width, height=height, refs=used, samples=samples, mouth=mouth,
                   mouths=mouths), sys.stdout)


if __name__ == '__main__':
    main()
