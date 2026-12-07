"""After a character LoRA trains, compare its checkpoints by itself and use the best one.

Each picked checkpoint films one short test shot through ComfyUI's own /prompt route (so it waits its turn in the
queue like any render), the face in it is scored against the card's pictures, and training.recommend chooses: the
earliest checkpoint that is as like the person as the best and holds the face steadily. Every cast LoRA so far was
compared and chosen by hand (Scarlett v4-v6c, James v1), often outside the studio; this does the same steps unattended.
The page shows the state while it runs and the test videos after.
"""
import json
import logging
import threading
import time
import urllib.request

from . import training

log = logging.getLogger(__name__)
MOST = 6              # checkpoints filmed: about 75 s each on a 16 GB card at 480x832, 3 s
SEED = 1234
CONFIRM_SEEDS = (42, 7)   # one shot's score swings 0.05-0.1 between seeds: the two front-runners film twice more
SECONDS = 3.0
WAIT_FOR_QUEUE = 6 * 3600   # a render someone is waiting on goes first


def pick(rows, most=MOST):
    """Up to `most` checkpoints spread over the run, always with the last ones, where the best usually sits."""
    if len(rows) <= most:
        return list(rows)
    chosen = [rows[round(i * (len(rows) - 1) / (most - 1))] for i in range(most)]
    return list({row['name']: row for row in chosen}.values())


def video_of(entry):
    found = []

    def walk(node):
        if isinstance(node, dict):
            name = node.get('filename')
            if isinstance(name, str) and name.lower().endswith(('.mp4', '.webm', '.mov')):
                found.append(node)
                return
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)
    walk((entry or {}).get('outputs'))
    return found[0] if found else None


class AutoCheck:
    def __init__(self, context, url, *, poll=4.0, sleep=time.sleep):
        # url: ComfyUI's own address, or a function giving it (the port is known only once the server listens)
        self.context, self._url, self.poll, self.sleep = context, url, poll, sleep
        self.lock = threading.Lock()
        self.states = {}   # dataset id -> state dict

    def state(self, dataset_id):
        with self.lock:
            return dict(self.states.get(dataset_id) or dict(phase='idle'))

    def _set(self, dataset_id, **values):
        with self.lock:
            self.states[dataset_id] = dict(self.states.get(dataset_id) or {}, **values)

    def start(self, dataset_id, previous=None):
        current = self.state(dataset_id)
        if current.get('phase') == 'running':
            return current
        self._set(dataset_id, phase='running', done=0, total=0, cells=[], chosen=None, message='', started=time.time())
        threading.Thread(target=self._run, args=(dataset_id, previous), name='freevideo-lora-autocheck', daemon=True).start()
        return self.state(dataset_id)

    @property
    def url(self):
        return self._url() if callable(self._url) else self._url

    def _post(self, graph):
        request = urllib.request.Request(self.url + '/prompt', method='POST', data=json.dumps(dict(prompt=graph)).encode(),
                                         headers={'Content-Type': 'application/json'})
        with urllib.request.urlopen(request, timeout=60) as response:
            return json.loads(response.read())['prompt_id']

    def _history(self, prompt_id):
        with urllib.request.urlopen(self.url + '/history/' + prompt_id, timeout=60) as response:
            return json.loads(response.read()).get(prompt_id)

    def _film(self, graph):
        """The test video of one graph (its file row), or raises with why."""
        waited = 0.
        while self.context.gpu_busy() and waited < WAIT_FOR_QUEUE:
            self.sleep(self.poll * 5)
            waited += self.poll * 5
        prompt_id = self._post(graph)
        while True:
            self.sleep(self.poll)
            entry = self._history(prompt_id)
            if not entry:
                continue
            video = video_of(entry)
            if video:
                return video
            status = entry.get('status') or {}
            if status.get('status_str') == 'error':
                raise RuntimeError('the test shot failed')
            if status.get('completed'):
                raise RuntimeError('no video came back')

    @staticmethod
    def leaders(cells, count=2):
        """The checkpoints worth a second look: the recommended one and the best-scoring other one."""
        scored = [c for c in cells if isinstance(c.get('score'), (int, float)) and isinstance(c.get('worst'), (int, float))]
        first = training.recommend([dict(name=c['name'], step=c['step'], score=c['score'], worst=c['worst']) for c in scored])
        chosen = [c for c in scored if c['name'] == first]
        others = sorted((c for c in scored if c['name'] != first), key=lambda c: -c['score'])
        return (chosen + others)[:count]

    def _run(self, dataset_id, previous=None):
        context = self.context
        try:
            dataset = context.store.get(dataset_id)
            rows = context.checkpoint_list(dict(dataset=dataset_id))['checkpoints']
            picked = pick(rows)
            if len(picked) < 2:
                self._set(dataset_id, phase='skipped', message='Only one checkpoint: nothing to compare.')
                return
            strength = float((dataset.get('lora') or {}).get('strength') or 1.0)
            cells = [dict(name=row['name'], step=None if row['final'] else row['step']) for row in picked]
            self._set(dataset_id, total=len(cells), cells=cells)
            for index, cell in enumerate(cells):
                try:
                    graph = context.test_graph(dict(dataset=dataset_id, checkpoint=cell['name'], strength=strength, seed=SEED,
                                                    seconds=SECONDS, portrait=True))
                    video = self._film(graph['prompt'])
                    cell['video'] = dict(filename=video['filename'], subfolder=video.get('subfolder') or '', type=video.get('type') or 'output')
                    found = context.test_score(dict(dataset=dataset_id, video=cell['video']))
                    cell.update(score=found.get('score'), worst=found.get('worst'), unscored=found.get('unscored'))
                except Exception as error:  # noqa: BLE001 - one failed shot leaves the others to compare
                    cell['error'] = str(error)[:200]
                    log.info('[Eclipse] LoRA auto-check: %s failed: %s', cell['name'], error)
                self._set(dataset_id, done=index + 1, cells=cells)
            rows = lambda: [dict(name=c['name'], step=c['step'], score=c.get('score'), worst=c.get('worst')) for c in cells]
            # On James's saves one seed put step 625 first (7 Dec 2026) where the day before another seed preferred 875:
            # the two front-runners are filmed with two more seeds and judged on all three.
            leaders = self.leaders(cells)
            if len(leaders) > 1:
                self._set(dataset_id, total=len(cells) + len(leaders) * len(CONFIRM_SEEDS), confirming=[c['name'] for c in leaders])
                for cell in leaders:
                    scores, worsts = [cell['score']], [cell['worst']]
                    for seed in CONFIRM_SEEDS:
                        try:
                            graph = context.test_graph(dict(dataset=dataset_id, checkpoint=cell['name'], strength=strength, seed=seed,
                                                            seconds=SECONDS, portrait=True))
                            video = self._film(graph['prompt'])
                            found = context.test_score(dict(dataset=dataset_id, video=dict(filename=video['filename'], subfolder=video.get('subfolder') or '', type=video.get('type') or 'output')))
                            if isinstance(found.get('score'), (int, float)):
                                scores.append(found['score'])
                                worsts.append(found['worst'])
                        except Exception as error:  # noqa: BLE001
                            log.info('[Eclipse] LoRA auto-check: %s seed %d failed: %s', cell['name'], seed, error)
                        self._set(dataset_id, done=(self.state(dataset_id).get('done') or 0) + 1, cells=cells)
                    cell.update(score=round(sorted(scores)[len(scores) // 2], 3), worst=round(min(worsts), 3), seeds=len(scores))
            best = training.recommend(rows())
            context.store.record(dataset_id, 'tests', dict(id='auto-%d' % int(time.time()), kind='checkpoints', strength=strength,
                                                           seed=SEED, cells=cells, chosen=best, at=training_now()), limit=10)
            if best is None:
                self._set(dataset_id, phase='done', chosen=None, message='No face could be scored: judge the test videos by eye on Use & test.')
                context.tell_auto(dataset_id, None, cells)
                return
            chosen = next(c for c in cells if c['name'] == best)
            if previous and previous.get('lora') and isinstance(chosen.get('score'), (int, float)):
                # A new version only replaces the card's earlier one when it is at least as like the person on the same
                # test shots (Scarlett v7-v7d scored 0.58-0.60 here and none was better than v6c, 8 Dec 2026).
                before = self._score_lora(dataset_id, previous)
                chosen['previous'] = dict(name=previous['lora'], score=before)
                if isinstance(before, (int, float)) and chosen['score'] < before - training.CLOSE:
                    context.keep_previous(dataset_id, previous)
                    context.store.record(dataset_id, 'tests', dict(id='auto-%d' % int(time.time()), kind='checkpoints', strength=strength,
                                                                   seed=SEED, cells=cells, chosen=None, kept=previous['lora'], at=training_now()), limit=10)
                    self._set(dataset_id, phase='done', chosen=None, kept=previous['lora'],
                              message='Kept the earlier LoRA on the card: likeness %.2f against %.2f for this one. Use & test can still switch.' % (before, chosen['score']))
                    context.tell_auto(dataset_id, None, cells, kept=(previous['lora'], before, chosen['score']))
                    return
            context.promote(dict(dataset=dataset_id, checkpoint=best))
            self._set(dataset_id, phase='done', chosen=chosen,
                      message='Using %s (likeness %.2f).' % ('the final file' if chosen['step'] is None else 'step %d' % chosen['step'], chosen['score']))
            context.tell_auto(dataset_id, chosen, cells)
        except Exception as error:  # noqa: BLE001 - the LoRA stays installed as it was
            log.exception('[Eclipse] LoRA auto-check failed')
            self._set(dataset_id, phase='failed', message=str(error)[:300])


    def _score_lora(self, dataset_id, previous):
        """The median likeness of the card's earlier LoRA over the same seeds the new one was judged on, or None."""
        scores = []
        strength = float(previous.get('strength') or 1.0)
        for seed in (SEED,) + CONFIRM_SEEDS:
            try:
                graph = self.context.test_graph(dict(dataset=dataset_id, lora=previous['lora'], strength=strength, seed=seed,
                                                     seconds=SECONDS, portrait=True))
                video = self._film(graph['prompt'])
                found = self.context.test_score(dict(dataset=dataset_id, video=dict(filename=video['filename'], subfolder=video.get('subfolder') or '', type=video.get('type') or 'output')))
                if isinstance(found.get('score'), (int, float)):
                    scores.append(found['score'])
            except Exception as error:  # noqa: BLE001 - without a score the new one is used as before
                log.info('[Eclipse] LoRA auto-check: earlier LoRA seed %d failed: %s', seed, error)
        return round(sorted(scores)[len(scores) // 2], 3) if scores else None


def training_now():
    from .store import now
    return now()
