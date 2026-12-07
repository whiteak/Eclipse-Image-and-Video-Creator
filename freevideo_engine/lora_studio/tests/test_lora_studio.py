"""LoRA Studio checks that run without ComfyUI, a GPU or the models: python -m unittest freevideo_engine.lora_studio.tests.test_lora_studio"""
import io
import json
import shutil
import tempfile
import unittest
from unittest import mock
import zipfile
from pathlib import Path

from PIL import Image, ImageDraw

from freevideo_engine.lora_studio import captions, cast_loras, export, images, plans, store, training
from freevideo_engine.lora_studio.routes import Context


def picture(seed=0, size=(800, 1000), bars=0):
    image = Image.new('RGB', size, (30 + seed * 20 % 200, 90, 160))
    draw = ImageDraw.Draw(image)
    for i in range(12):
        x = (seed * 37 + i * 71) % size[0]
        draw.ellipse((x, i * 70, x + 120, i * 70 + 90), fill=((seed * 53 + i * 29) % 255, (i * 41) % 255, (seed * 17) % 255))
    if bars:
        canvas = Image.new('RGB', (size[0], size[1] + 2 * bars), (0, 0, 0))
        canvas.paste(image, (0, bars))
        image = canvas
    buffer = io.BytesIO()
    image.save(buffer, format='PNG')
    return buffer.getvalue()


class Folders:
    def __init__(self, root):
        self.root = Path(root)
        for name in ('input', 'output', 'models/loras'):
            (self.root / name).mkdir(parents=True, exist_ok=True)

    def get_input_directory(self):
        return str(self.root / 'input')

    def get_output_directory(self):
        return str(self.root / 'output')

    def get_folder_paths(self, kind):
        return [str(self.root / 'models' / kind)]

    def get_filename_list(self, kind):
        base = self.root / 'models' / kind
        return sorted(str(p.relative_to(base)).replace('\\', '/') for p in base.rglob('*.safetensors'))

    def get_full_path_or_raise(self, kind, name):
        path = self.root / 'models' / kind / name
        if not path.is_file():
            raise FileNotFoundError(name)
        return str(path)


class ImageTests(unittest.TestCase):
    def test_trim_and_hash(self):
        image, notes = images.prepare(picture(1, bars=120), 'object')
        self.assertIn('trimmed', notes)
        self.assertEqual(image.size, (800, 1000))
        self.assertEqual(images.dhash(image), images.dhash(images.open_image(picture(1))))

    def test_duplicates(self):
        a = images.dhash(images.open_image(picture(1)))
        small = images.open_image(picture(1)).resize((400, 500))
        b, c = images.dhash(small), images.dhash(images.open_image(picture(7)))
        self.assertEqual(images.duplicates([('a', a), ('b', b), ('c', c)]), ['b'])

    def test_subject_box_and_fit(self):
        self.assertIsNone(images.subject_box(1000, 1000, [400, 300, 600, 550]))
        box = images.subject_box(4000, 3000, [1900, 400, 2000, 520])
        self.assertTrue(box[0] < 1900 < 2000 < box[2] and box[1] < 400)
        self.assertEqual(max(images.fit(Image.new('RGB', (5000, 2500))).size), images.MAX_SIDE)

    def test_face_crops(self):
        picture = Image.new('RGB', (1600, 2400), (200, 200, 200))
        crops = dict(images.face_crops(picture, [700, 300, 900, 550]))
        self.assertEqual(set(crops), {'face', 'half'})
        self.assertGreaterEqual(min(crops['face'].size), images.MIN_SIDE)
        self.assertEqual(images.face_crops(picture, [790, 300, 830, 350]), [])  # too small to be worth a crop

    def test_cutout(self):
        image = Image.new('RGB', (400, 400), (255, 0, 0))
        mask = Image.new('L', (400, 400), 0)
        ImageDraw.Draw(mask).rectangle((150, 150, 250, 250), fill=255)
        out = images.cutout(image, mask)
        self.assertLess(out.width, 200)
        self.assertEqual(out.getpixel((2, 2)), images.BACKDROP)
        with self.assertRaises(ValueError):
            images.cutout(image, Image.new('L', (400, 400), 0))


class PlanAndCaptionTests(unittest.TestCase):
    def test_plans(self):
        for kind in plans.PLANS:
            rows = plans.page_plan(kind)
            self.assertGreaterEqual(len(rows), 15)
            self.assertEqual(len({r['id'] for r in rows}), len(rows))
            prompt = plans.slot_prompt(kind, plans.find(kind, rows[0]['id']), 'a red mug')
            self.assertIn('<Picture 1>', prompt)
        self.assertNotIn('same clothes', plans.slot_prompt('character', plans.find('character', 'new_outfit')))
        self.assertEqual(len(plans.regularisation_prompts('character', 'woman', 10)), 10)

    def test_crop_framing(self):
        self.assertEqual(captions.fix_framing('Full body, woman standing, plain grey backdrop', 'face'),
                         'Close-up portrait, head and shoulders, woman standing, plain grey backdrop')
        self.assertTrue(captions.fix_framing('woman smiling, soft light', 'half').startswith('Medium shot from the waist up, woman'))
        self.assertEqual(captions.fix_framing('Full body, woman', None), 'Full body, woman')
        self.assertEqual(captions.fix_framing('Three-quarter view, full body, woman standing', 'half'),
                         'Medium shot from the waist up, three-quarter view, woman standing')
        self.assertEqual(captions.fix_framing('Three-quarter view close-up of the woman, smiling', 'face'),
                         'Close-up portrait, head and shoulders, three-quarter view of the woman, smiling')
        once = captions.fix_framing('Full body, woman standing', 'half')
        self.assertEqual(captions.fix_framing(once, 'half'), once)

    def test_captions(self):
        self.assertEqual(captions.with_trigger('"The woman walking in a park."', 'mya', 'woman'), 'mya woman walking in a park')
        self.assertEqual(captions.with_trigger('Caption: close-up, soft light', 'mya', 'woman'), 'mya woman, close-up, soft light')
        self.assertEqual(captions.with_trigger('a city at night', 'inkw', '', 'style', 'style'), 'inkw, a city at night')
        self.assertEqual(captions.parse_drift({'json': {'score': 8, 'differences': 'none'}})['score'], 8.0)
        self.assertEqual(captions.parse_drift({'text': '```json\n{"score": 3, "differences": "different nose"}\n```'})['score'], 3.0)
        self.assertNotIn('hair', captions.caption_question('object', 'subject', 'mug'))
        self.assertIn('Do NOT describe the clothes', captions.caption_question('character', 'subject', 'woman'))
        self.assertIn('the clothes, the background', captions.caption_question('character', 'subject', 'woman', True))
        self.assertTrue(captions.suggest_trigger('Maya Lopez').isalpha())


class TrainingConfigTests(unittest.TestCase):
    def test_offload(self):
        # A 16 GB card holds neither the 21 GB int8 DiT nor it beside the 5 GB VAE: 0.53 still ran out of memory.
        self.assertEqual(training.offload_share(15.9), .8)
        self.assertEqual(training.offload_share(48), 0.)
        self.assertEqual(training.offload_share(15.9, .8), .8)
        self.assertGreater(training.offload_share(15.9, None, 768), training.offload_share(15.9))
        dataset = dict(id='d1', name='Scarlett', kind='character', trigger='scrlttv', class_word='woman')
        config = training.ai_toolkit_config(dataset, 'C:/i', '', {}, output_dir='C:/o', vram_gb=15.9)
        self.assertIn('layer_offloading: true', config)
        self.assertIn(training.H3_TRAINING_ADAPTER, config)
        self.assertNotIn('layer_offloading', training.ai_toolkit_config(dataset, 'C:/i', '', {}, output_dir='C:/o', vram_gb=80))


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.folders = Folders(self.tmp)
        self.context = Context(self.folders)
        self.store = self.context.store
        starting = mock.patch.object(self.context.autocheck, 'start')   # nothing is filmed in a test
        starting.start()
        self.addCleanup(starting.stop)

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def add(self, dataset, seed, **kwargs):
        image, notes = images.prepare(picture(seed), dataset['kind'])
        return self.store.add_image(dataset['id'], image, notes=notes, **kwargs)

    def test_own_pictures_only(self):
        dataset = self.store.create(dict(name='Pack', kind='character', trigger='pckv', class_word='woman'))
        for seed in range(3):
            self.add(dataset, 100 + seed, source='generated', dedupe=False)
        for seed in range(7):
            self.add(dataset, seed, dedupe=False)
        self.assertEqual(len(self.store.training_items(dataset['id'])[1]), 10)  # 7 own: generated ones still train
        self.add(dataset, 50, dedupe=False)
        self.assertEqual(len(self.store.training_items(dataset['id'])[1]), 8)  # 8 own: the pack is the training data
        self.store.update(dataset['id'], dict(settings=dict(pictures='all')))
        self.assertEqual(len(self.store.training_items(dataset['id'])[1]), 11)

    def test_runs_keep_their_own_folder_and_version(self):
        dataset = self.store.create(dict(name='Scarlett', kind='character', trigger='scrlttv', class_word='woman'))
        names = []
        for run_id in ('r1', 'r2'):
            folder = Path(self.tmp) / 'output' / 'lora-studio' / 'Scarlett-ai-toolkit' / 'output' / run_id / 'Scarlett_scrlttv'
            folder.mkdir(parents=True)
            (folder / 'Scarlett_scrlttv.safetensors').write_bytes(b'x')
            (folder / 'Scarlett_scrlttv_000000250.safetensors').write_bytes(b'x')
            self.store.record(dataset['id'], 'runs', dict(id=run_id, phase='running', output=str(folder.parent)))
            result = self.context.finished(dict(id=run_id, dataset=dataset['id'], phase='complete', output=str(folder.parent), steps=1500))
            names.append(result['lora']['name'])
        self.assertEqual(names, ['lora-studio/Scarlett_scrlttv.safetensors', 'lora-studio/Scarlett_scrlttv_v2.safetensors'])
        listed = self.context.checkpoint_list(dict(dataset=dataset['id']))['checkpoints']
        self.assertEqual(len(listed), 2)  # the latest run's files only
        promoted = self.context.promote(dict(dataset=dataset['id'], checkpoint='Scarlett_scrlttv_000000250.safetensors'))
        self.assertEqual(promoted['lora']['name'], 'lora-studio/Scarlett_scrlttv_v2_step250.safetensors')

    def test_dataset_flow(self):
        ds = self.store.create(dict(name='Maya', kind='character', class_word='woman'))
        self.assertTrue(ds['trigger'])
        first = self.add(ds, 1)
        self.assertEqual(first['dataset']['reference'], first['item']['id'])
        self.assertIn('duplicate_of', self.add(ds, 1))
        second = self.add(ds, 5, source='generated', slot='smile')
        third = self.add(ds, 9, source='generated', slot='smile', dedupe=False)
        got = self.store.get(ds['id'])
        smile = [r for r in got['items'] if r['slot'] == 'smile']
        self.assertEqual([r['excluded'] for r in smile], [True, False])
        self.store.update_item(ds['id'], third['item']['id'], dict(caption='smiling at the camera'))
        self.store.update_item(ds['id'], first['item']['id'], dict(drift=dict(score=9, differences='none')))
        reg = self.add(ds, 13, source='reg')
        self.store.update(ds['id'], dict(settings=dict(use_regularisation=True, steps=800)))
        with self.assertRaises(ValueError):
            self.store.update(ds['id'], dict(settings=dict(steps=5)))
        with self.assertRaises(ValueError):
            self.store.update(ds['id'], dict(trigger='bad/trigger'))

        # Exports
        for layout in export.LAYOUTS:
            result = self.context.export_folder(dict(dataset=ds['id'], layout=layout))
            folder = Path(result['path'])
            txt = sorted(folder.rglob('*.txt'))
            self.assertTrue(any('smiling at the camera' in p.read_text() for p in txt))
            self.assertTrue(any(p.parent.name.startswith('1_') or p.parent.name == 'reg' for p in folder.rglob('reg_*.png')))
        self.assertTrue((Path(self.folders.get_output_directory()) / 'lora-studio' / 'Maya-ai-toolkit' / 'config.yaml').is_file())
        kohya = list((Path(self.folders.get_output_directory()) / 'lora-studio' / 'Maya-kohya' / 'img').iterdir())
        self.assertEqual(kohya[0].name, '10_%s woman' % ds['trigger'])
        data, name = export.zip_bytes(self.store, ds['id'], 'musubi')
        names = zipfile.ZipFile(io.BytesIO(data)).namelist()
        self.assertIn('dataset.toml', names)
        self.assertIn('train.cmd', names)
        self.assertTrue(name.endswith('-musubi.zip'))

        # Plan, link, install and @Name
        plan = self.context.train_plan(dict(dataset=ds['id']))
        self.assertIn('arch: "minimax_h3"', plan['config'])
        self.assertIn('is_reg: true', plan['config'])
        source = Path(self.tmp) / 'trained.safetensors'
        source.write_bytes(b'fake')
        lora = self.context.install(ds['id'], str(source), None)
        self.assertEqual(lora['name'], 'lora-studio/%s.safetensors' % training.run_name(got))
        self.context.link(dict(dataset=ds['id'], cast_id='c123', strength=0.8))
        self.assertEqual(self.store.links()['c123']['strength'], 0.8)
        text, loras = cast_loras.extend('<Picture 1> walks', {'references': [{'path': 'x', 'cast': 'c123'}]}, None, folders=self.folders)
        self.assertEqual(len(loras), 1)
        self.assertAlmostEqual(loras[0]['strength'], 0.8)
        same = cast_loras.extend('x', {'references': [{'cast': 'c123'}]}, loras, folders=self.folders)[1]
        self.assertEqual(len(same), 1)
        self.assertEqual(cast_loras.extend('x', {'references': [{'cast': 'other'}]}, None, folders=self.folders), ('x', None))
        # A step checkpoint carries no trigger words: the words linked with the card are used.
        bare = Path(self.tmp) / 'models' / 'loras' / 'bare_000000625.safetensors'
        bare.write_bytes(b'fake')
        self.store.link('c999', dict(lora='bare_000000625.safetensors', strength=1.0, trigger='scrlttv', trigger_words='scrlttv woman'))
        text = cast_loras.extend('she smiles', {'references': [{'cast': 'c999'}]}, None, folders=self.folders)[0]
        self.assertTrue(text.startswith('scrlttv woman'), text)
        # The card's recipe: first-frame stills by shot, size and words after the prompt.
        pictures = [row for row in self.store.get(ds['id'])['items'] if row.get('source') != 'reg']
        self.context.save_recipe(dict(dataset=ds['id'], prompt_suffix='ruby drop earrings, no sunglasses', size=[832, 1472],
                                      first_frames=dict(default=pictures[0]['id'], close=pictures[1]['id'])))
        media = {'references': [{'path': 'x', 'cast': 'c123'}]}
        text, got_media, width, height = cast_loras.recipe('She talks to the camera', media, 720, 1280, folders=self.folders)
        self.assertTrue(text.endswith('ruby drop earrings, no sunglasses'))
        self.assertEqual((width, height), (832, 1472))
        self.assertTrue(got_media['first'].endswith(pictures[1]['file'].split('/')[-1]))  # the close-up still
        walking = cast_loras.recipe('She walks away', media, 720, 1280, folders=self.folders)[1]
        self.assertTrue(walking['first'].endswith(pictures[0]['file'].split('/')[-1]))  # no waist still: the default
        # A wide request keeps its size and gets no portrait still, but still gets the card's words.
        text, wide, width, height = cast_loras.recipe('She talks to the camera', media, 1280, 720, folders=self.folders)
        self.assertEqual((width, height, 'first' in wide), (1280, 720, False))
        self.assertTrue(text.endswith('ruby drop earrings, no sunglasses'))
        # ...unless the card has wide stills: then a wide request starts from one, at its own size.
        links = cast_loras.read_links(self.folders.get_input_directory())
        links['c123']['first_frames_wide'] = dict(default=links['c123']['first_frames']['default'])
        (Path(self.folders.get_input_directory()) / 'lora-studio' / 'links.json').write_text(json.dumps(links), encoding='utf-8')
        _, wide, width, height = cast_loras.recipe('She talks', media, 1280, 720, folders=self.folders)
        self.assertEqual((width, height), (1280, 720))
        self.assertTrue(wide['first'].endswith(pictures[0]['file'].split('/')[-1]))
        # A film shot with cards and trigger words in front starts from no still (7 Sins promo opened every carded shot on it).
        carded = 'scrlttv woman, subject_definitions: <Subject 1> is Ava.\n\nsummary: x\n\ndetailed_description:\n[Shot 1] She talks.'
        self.assertNotIn('first', cast_loras.recipe(carded, media, 720, 1280, folders=self.folders)[1])
        own =cast_loras.recipe('x', dict(media, first='/given.png'), 720, 1280, folders=self.folders)[1]
        self.assertEqual(own['first'], '/given.png')  # a request's own first frame stays
        self.assertEqual(cast_loras.recipe('x', {'references': [{'cast': 'other'}]}, 1, 2, folders=self.folders), ('x', {'references': [{'cast': 'other'}]}, 1, 2))
        graph = self.context.test_graph(dict(dataset=ds['id'], strength=0.8, seed=5))
        self.assertEqual(graph['prompt']['2']['class_type'], 'FreeVideoLoRAStack')
        self.assertNotIn('loras', self.context.test_graph(dict(dataset=ds['id'], strength=0))['prompt']['1']['inputs'])

        # Delete
        self.store.delete_item(ds['id'], second['item']['id'])
        self.store.delete(ds['id'])
        self.assertEqual(self.store.list(), [])
        self.assertNotIn('c123', self.store.links())

    def test_vehicle_and_building_sets(self):
        car = self.store.create(dict(name='Coupe', kind='object', shape='vehicle'))
        self.assertEqual((car['shape'], car['class_word']), ('vehicle', 'car'))
        self.assertEqual(plans.plan_key(car), 'vehicle')
        side = self.context.slot_prompt(dict(dataset=car['id'], slot='side'))['prompt']
        self.assertIn('vehicle in <Picture 1>', side)
        self.assertIn('paint colour', side)
        self.assertNotIn('hand', side)
        self.assertIn('car', self.context.reg_prompts(dict(dataset=car['id'], count=2))['prompts'][0])
        self.assertIn('driving', training.default_test_prompt(car))
        bar = self.store.create(dict(name='Corner bar', kind='object', shape='building', class_word='bar'))
        self.assertIn('building in <Picture 1>', self.context.slot_prompt(dict(dataset=bar['id'], slot='dusk'))['prompt'])
        self.assertIn('bar', self.context.reg_prompts(dict(dataset=bar['id'], count=1))['prompts'][0])
        self.assertEqual(self.store.list()[0]['shape'] in ('vehicle', 'building'), True)
        mug = self.store.create(dict(name='Mug', kind='object'))
        self.assertEqual((mug['shape'], plans.plan_key(mug)), ('product', 'object'))
        info = self.context.info()
        self.assertTrue({'vehicle', 'building', 'object'} <= set(info['plans']))
        self.assertEqual(info['trial_shapes'], [])
        # Lettering is written into every caption and the test prompt, never left for the trigger word to learn.
        sign = self.store.create(dict(name='Bistro', kind='object', shape='building', lettering='LUNA'))
        self.assertEqual(sign['lettering'], 'LUNA')
        line = captions.with_trigger('front view from across the street, daylight', sign['trigger'], 'building', 'object', 'subject', 'LUNA')
        self.assertTrue(line.startswith(sign['trigger'] + ' building'))
        self.assertIn('the lettering reading "LUNA"', line)
        self.assertEqual(captions.with_trigger('the sign reading LUNA, dusk', 't', 'building', 'object', 'subject', 'LUNA').count('LUNA'), 1)
        self.assertIn('reads "LUNA"', training.default_test_prompt(sign))
        # Only a caption that writes the lettering out as the sign's words counts: a bare or partial word does not.
        for caption, written in (('the sign reading LUNA, dusk', True), ('a sign that says "luna" over the door', True),
                                 ('signage with the words Luna above the door', True), ('lettering: LUNA', True),
                                 ('Luna Park rides in the background', False), ('a lunar eclipse above the roof', False),
                                 ('', False)):
            self.assertEqual(captions.names_lettering(caption, 'LUNA'), written, caption)
        for caption, written in (('a bar with stools by the window', False), ('a sign above a bar with stools', False), ('a steel barrier at the kerb', False),
                                 ('the sign reading BAR 14', True), ('neon sign reading "BAR" in red', True)):
            self.assertEqual(captions.names_lettering(caption, 'BAR'), written, caption)
        self.assertIn('the lettering reading "BAR"', captions.with_trigger('a bar with stools, night', 't', 'building', 'object', 'subject', 'BAR'))
        self.assertTrue(captions.names_lettering('the sign reading Table  14', 'TABLE 14'))
        self.assertEqual(self.store.update(sign['id'], dict(lettering=''))['lettering'], '')
        self.assertNotIn('lettering', self.store.create(dict(name='Ann', kind='character', lettering='X')))
        for bad in (dict(kind='character', shape='vehicle'), dict(kind='object', shape='boat')):
            with self.assertRaises(ValueError):
                self.store.create(dict(name='x', **bad))

    def test_building_plan_and_same_view_flag(self):
        ids = [row['id'] for row in plans.BUILDING]
        self.assertNotIn('corner_left', ids)
        self.assertNotIn('corner_right', ids)
        self.assertIn('outside the frame', plans.find('building', 'entrance')['prompt'])
        bar = self.store.create(dict(name='Bar', kind='object', shape='building'))
        from PIL import Image as _I
        ref = _I.open(io.BytesIO(picture(3)))
        self.store.add_image(bar['id'], ref, source='import')
        near = self.store.add_image(bar['id'], ref.resize((790, 990)), source='generated', slot='window', dedupe=False)
        self.assertIn('same_view', near['item']['notes'])
        far = self.store.add_image(bar['id'], _I.open(io.BytesIO(picture(9))), source='generated', slot='dusk', dedupe=False)
        self.assertNotIn('same_view', far['item']['notes'])

    def test_adopt_and_stage(self):
        ds = self.store.create(dict(name='Mug', kind='object'))
        made = Path(self.folders.get_input_directory()) / 'freevideo-image'
        made.mkdir()
        (made / 'out.png').write_bytes(picture(3))
        result = self.context.adopt(dict(dataset=ds['id'], file='freevideo-image/out.png', slot='front', prompt='p', seed=1))
        staged = self.context.stage(dict(dataset=ds['id'], item=result['item']['id']))['file']
        self.assertTrue((Path(self.folders.get_input_directory()) / staged).is_file())
        for bad in ('../x.png', 'other/out.png', 'freevideo-image/../../x.png'):
            with self.assertRaises(ValueError):
                self.context.adopt(dict(dataset=ds['id'], file=bad))
        with self.assertRaises(ValueError):
            self.store.get('../../etc')


class TrainingTests(unittest.TestCase):
    def test_progress(self):
        tmp = Path(tempfile.mkdtemp())
        try:
            log = tmp / 'log.txt'
            log.write_text('loading\nmy_lora:  10%|#  | 100/1000 [01:00<09:00, lr: 1.0e-04 loss: 3.1e-01]\r'
                           'my_lora:  12%|#  | 120/1000 [01:12<08:48, lr: 1.0e-04 loss: 2.9e-01]\r', encoding='utf-8')
            step, total, loss, tail = training.read_progress(log, 1000)
            self.assertEqual((step, total), (120, 1000))
            self.assertAlmostEqual(loss, 0.29)
            self.assertEqual(training.classify('torch.OutOfMemoryError: CUDA out of memory')[0], 'oom')
            (tmp / 'out' / 'x').mkdir(parents=True)
            for name in ('x_000000250.safetensors', 'x_000000500.safetensors', 'x.safetensors'):
                (tmp / 'out' / 'x' / name).write_bytes(b'1')
            rows = training.checkpoints(tmp / 'out')
            self.assertEqual([r['step'] for r in rows], [250, 500, None])
            self.assertTrue(rows[-1]['final'])
        finally:
            shutil.rmtree(tmp)

    def test_compare_finds_kept_step_saves_when_the_run_has_only_its_final(self):
        from freevideo_engine.lora_studio.routes import Context
        tmp = Path(tempfile.mkdtemp())
        try:
            run, kept = tmp / 'out' / 'run1', tmp / 'loras' / 'lora-studio' / 'james_v1_ckpt'
            run.mkdir(parents=True), kept.mkdir(parents=True)
            (run / 'James_jxm.safetensors').write_bytes(b'1')
            for name in ('James_jxm_000000375.safetensors', 'James_jxm_step875.safetensors'):
                (kept / name).write_bytes(b'1')
            (tmp / 'loras' / 'lora-studio' / 'other_ckpt').mkdir()
            context = Context.__new__(Context)
            context.folders = mock.Mock(get_folder_paths=lambda kind: [str(tmp / 'loras')],
                                        get_output_directory=lambda: str(tmp / 'none'))
            dataset = dict(id='d1', name='James', trigger='jxm', runs=[dict(output=str(run), lora='x')])
            context.store = mock.Mock(get=lambda identity: dataset)
            rows = context.checkpoint_list(dict(dataset='d1'))['checkpoints']
            self.assertEqual([r['step'] for r in rows], [375, 875, None])   # the steps kept elsewhere, then Final
            dataset['name'] = 'Scarlett'
            dataset['trigger'] = 'sxw'
            self.assertEqual([r['step'] for r in context.checkpoint_list(dict(dataset='d1'))['checkpoints']], [None])
        finally:
            shutil.rmtree(tmp)

    def test_runner_runs_a_process(self):
        import sys
        tmp = Path(tempfile.mkdtemp())
        try:
            runner = training.Runner()
            done = []
            run = dict(id='r1', dataset='d1', log=str(tmp / 'log.txt'), output=str(tmp), steps=10)
            runner.start(run, [sys.executable, '-c', 'print("x:  50%|# | 5/10 [00:01<00:01, loss: 0.5]")'], str(tmp), None,
                         lambda result: done.append(result) or result)
            for _ in range(100):
                if done:
                    break
                import time
                time.sleep(.05)
            import time
            time.sleep(.1)
            status = runner.status()
            self.assertEqual(status['phase'], 'complete')
            self.assertEqual(status['step'], 5)
        finally:
            shutil.rmtree(tmp)


class OneStopTests(unittest.TestCase):
    """A character goes from its cast card to a trained, linked LoRA without leaving Eclipse (7 Dec 2026)."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.folders = Folders(self.tmp)
        self.context = Context(self.folders)
        self.store = self.context.store
        # No test films anything: the comparison after training is run by hand where a test wants it.
        starting = mock.patch.object(self.context.autocheck, 'start')
        starting.start()
        self.addCleanup(starting.stop)
        cast = Path(self.tmp) / 'output' / 'FreeVideo' / '.agent' / 'jobs' / 'cast'
        cast.mkdir(parents=True)
        pictures = Path(self.tmp) / 'input' / 'freevideo' / 'agent' / 'c0000000000a1'
        pictures.mkdir(parents=True)
        images_ = []
        for seed, label in enumerate(('front', 'face', 'side')):
            (pictures / ('%s.png' % label)).write_bytes(picture(seed * 7 + 3))
            images_.append(dict(label=label, media=dict(file='freevideo/agent/c0000000000a1/%s.png' % label)))
        images_.append(dict(label='back', media=dict(file='freevideo/agent/c0000000000a1/gone.png')))
        card = dict(id='c0000000000a1', kind='character', name='Maya', description='A woman in her thirties, red hair',
                    images=images_)
        (cast / 'c0000000000a1.json').write_text(json.dumps(dict(card=card)), encoding='utf-8')
        (cast / 'c0000000000b2.json').write_text(json.dumps(dict(card=dict(id='c0000000000b2', kind='setting', name='Bar'))), encoding='utf-8')

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def finish_run(self, dataset, name='Maya_mayav'):
        output = Path(self.tmp) / 'output' / 'run'
        output.mkdir(exist_ok=True)
        (output / ('%s_000000500.safetensors' % name)).write_bytes(b'1')
        (output / ('%s.safetensors' % name)).write_bytes(b'12')
        with mock.patch('freevideo_engine.lora_studio.routes.find_faces', return_value=None), \
                mock.patch.object(self.context.autocheck, 'start') as start:
            result = self.context.finished(dict(dataset=dataset['id'], id='r1', phase='complete', output=str(output), steps=1000))
        self.checked = start.called   # a character's checkpoints are compared next (that sends the notice)
        return result

    def test_a_card_becomes_a_set_tied_to_it(self):
        with mock.patch('freevideo_engine.lora_studio.routes.find_faces', return_value=None):
            result = self.context.from_card(dict(cast_id='c0000000000a1'))
        dataset = result['dataset']
        self.assertFalse(result['existing'])
        self.assertEqual((dataset['name'], dataset['kind'], dataset['class_word']), ('Maya', 'character', 'woman'))
        self.assertEqual((result['added'], result['missing']), (3, 1))
        self.assertEqual(dataset['lora'], dict(cast_id='c0000000000a1', strength=1.0, recipe={}))
        front = next(i for i in dataset['items'] if i['id'] == dataset['reference'])
        self.assertIn('from_card', front['notes'])
        # Character sets start on the settings that trained the working cast LoRAs.
        self.assertEqual({k: dataset['settings'][k] for k in ('rank', 'resolution', 'steps')}, dict(rank=32, resolution=768, steps=1000))
        # Asked again, the card's own set opens.
        again = self.context.from_card(dict(cast_id='c0000000000a1'))
        self.assertTrue(again['existing'])
        self.assertEqual(again['dataset']['id'], dataset['id'])
        place = self.context.from_card(dict(cast_id='c0000000000b2'))['dataset']   # a scene trains as a building
        self.assertEqual((place['kind'], place['shape'], place['lora']['cast_id']), ('object', 'building', 'c0000000000b2'))
        with self.assertRaises(ValueError):
            self.context.from_card(dict(cast_id='../x'))

    def test_lower_shine_tones_down_shiny_skin_and_can_be_undone(self):
        import numpy as np
        from freevideo_engine.lora_studio import deshine
        h, w = 1000, 800
        y, x = np.mgrid[0:h, 0:w].astype(np.float32)
        art = np.full((h, w, 3), 0.75, np.float32)
        face = ((x - 400) ** 2 / 180 ** 2 + (y - 380) ** 2 / 240 ** 2) < 1
        art[face] = np.array([0.85, 0.62, 0.50]) * (0.85 + 0.15 * np.sin(x / 80))[face][:, None]
        dress = y > 700
        art[dress] = (0.05, 0.05, 0.06)
        for cx, cy, r in ((400, 250, 30), (400, 400, 18), (320, 410, 15)):
            glow = np.exp(-((x - cx) ** 2 + (y - cy) ** 2) / (2 * r * r)) * face
            art += glow[..., None] * (1 - art) * 0.85
        shiny = Image.fromarray((art * 255).astype(np.uint8))
        lowered = deshine.matte(shiny)
        self.assertGreater(deshine.shine_share(shiny), 0.03)
        self.assertLess(deshine.shine_share(lowered), deshine.shine_share(shiny) / 2)
        before, after = np.asarray(shiny).astype(int), np.asarray(lowered).astype(int)
        self.assertLessEqual(np.abs(before - after)[~face].max(), 1)    # the wall and the dress stay as they were
        dataset = self.store.create(dict(name='Shine', kind='character', trigger='shnv', class_word='woman'))
        buffer = io.BytesIO()
        shiny.save(buffer, format='PNG')
        item = self.store.add_image(dataset['id'], shiny, source='import')['dataset']['items'][0]
        result = self.context.lower_shine(dict(dataset=dataset['id']))
        self.assertEqual(result['changed'], 1)
        row = result['dataset']['items'][0]
        self.assertIn('shine_lowered', row['notes'])
        self.assertTrue((self.store.root / dataset['id'] / 'originals' / ('%s.png' % item['id'])).is_file())
        self.assertEqual(self.context.lower_shine(dict(dataset=dataset['id']))['changed'], 0)   # never twice
        undone = self.context.lower_shine(dict(dataset=dataset['id'], undo=True))
        self.assertEqual(undone['restored'], 1)
        self.assertNotIn('shine_lowered', undone['dataset']['items'][0]['notes'])
        back = Image.open(self.store.item_path(dataset['id'], undone['dataset']['items'][0])).convert('RGB')
        self.assertEqual(np.abs(np.asarray(back).astype(int) - before).max(), 0)

    def test_a_new_version_counts_lettered_sets_and_outside_folders(self):
        with mock.patch('freevideo_engine.lora_studio.routes.find_faces', return_value=None):
            first = self.context.from_card(dict(cast_id='c0000000000a1'))['dataset']
        self.store.update(first['id'], dict(name='Maya v6c'))
        with mock.patch('freevideo_engine.lora_studio.routes.find_faces', return_value=None):
            self.assertEqual(self.context.from_card(dict(cast_id='c0000000000a1', new_version=True))['dataset']['name'], 'Maya v7')
        (self.context.output_root() / 'maya_v9-ai-toolkit').mkdir(parents=True)
        with mock.patch('freevideo_engine.lora_studio.routes.find_faces', return_value=None):
            self.assertEqual(self.context.from_card(dict(cast_id='c0000000000a1', new_version=True))['dataset']['name'], 'Maya v10')

    def test_training_links_the_card_and_a_new_version_takes_over(self):
        with mock.patch('freevideo_engine.lora_studio.routes.find_faces', return_value=None):
            first = self.context.from_card(dict(cast_id='c0000000000a1'))['dataset']
        with mock.patch('freevideo_engine.keeping.notify') as notify:
            result = self.finish_run(first, 'Maya_%s' % first['trigger'])
        self.assertEqual(result['phase'], 'complete')
        link = self.store.links()['c0000000000a1']
        self.assertEqual(link['dataset'], first['id'])
        self.assertTrue(self.checked)
        self.assertFalse(notify.called)
        shown = self.context.card_lora(dict(cast_id='c0000000000a1'))
        self.assertEqual(shown['link']['dataset'], first['id'])
        self.assertEqual([row['id'] for row in shown['sets']], [first['id']])
        self.assertEqual(len(shown['pictures']), 3)
        self.assertTrue(all(p.startswith('lora-studio/%s/img/' % first['id']) for p in shown['pictures']))
        # A new version: same trigger, the card keeps the first LoRA until the new one is installed.
        with mock.patch('freevideo_engine.lora_studio.routes.find_faces', return_value=None):
            second = self.context.from_card(dict(cast_id='c0000000000a1', new_version=True))['dataset']
        self.assertEqual(second['name'], 'Maya v2')
        self.store.link('c0000000000a1', dict(self.store.links()['c0000000000a1'], prompt_suffix='wearing a green parka',
                                              size=[832, 1472], first_frames={'close': 'refs/maya_close.png'}))
        with mock.patch('freevideo_engine.lora_studio.routes.find_faces', return_value=None):
            second = self.context.from_card(dict(cast_id='c0000000000a1', new_version=True))['dataset']   # Maya v3 carries the recipe

        self.assertEqual(second['trigger'], first['trigger'])
        self.assertEqual(self.store.links()['c0000000000a1']['dataset'], first['id'])
        with mock.patch('freevideo_engine.keeping.notify'):
            self.finish_run(second, 'Maya_%s' % second['trigger'])
        self.assertEqual(self.store.links()['c0000000000a1']['dataset'], second['id'])
        link = self.store.links()['c0000000000a1']
        self.assertEqual((link['prompt_suffix'], link['size'], link['first_frames']), ('wearing a green parka', [832, 1472], {'close': 'refs/maya_close.png'}))
        self.assertIsNone(self.store.get(first['id'])['lora']['cast_id'])   # the old set lets go of the card

    def test_a_run_cut_off_by_a_restart_is_settled(self):
        import os
        import time
        dataset = self.store.create(dict(name='Ann', kind='character'))
        output = Path(self.tmp) / 'out'
        for run_id, files in (('r1', ('Ann_x_000000500.safetensors', 'Ann_x.safetensors')), ('r2', ('Ann_x_000000250.safetensors',)), ('r3', ())):
            folder = output / run_id
            folder.mkdir(parents=True)
            for name in files:
                (folder / name).write_bytes(b'1')
            log = self.store.root / dataset['id'] / 'runs' / run_id
            log.mkdir(parents=True)
            (log / 'log.txt').write_text('x', encoding='utf-8')
            self.store.record(dataset['id'], 'runs', dict(id=run_id, phase='running', steps=1000, output=str(folder)))
        old = time.time() - 3600
        for run_id in ('r1', 'r2'):
            os.utime(self.store.root / dataset['id'] / 'runs' / run_id / 'log.txt', (old, old))
        with mock.patch('freevideo_engine.keeping.notify'):
            settled = self.context.reconcile()
        self.assertEqual(sorted(settled), [(dataset['id'], 'r1', 'complete'), (dataset['id'], 'r2', 'stopped')])
        runs = {r['id']: r for r in self.store.get(dataset['id'])['runs']}
        self.assertTrue(runs['r1']['lora'])                       # installed after the restart
        self.assertEqual((runs['r2']['phase'], runs['r2']['saves']), ('stopped', 1))
        self.assertEqual(runs['r3']['phase'], 'running')          # its log is fresh: still training outside Eclipse
        self.assertEqual(self.context.outside, (dataset['id'], 'r3'))   # so a second run is refused until it ends
        with mock.patch.object(self.context, 'trainer', return_value=dict(models_dir='', folder='', ready=False)), \
                mock.patch.object(self.context, 'vram_gb', return_value=16):
            self.store.record(dataset['id'], 'runs', dict(runs['r2']))
            warnings = self.context.train_plan(dict(dataset=dataset['id']))['warnings']
        self.assertTrue(any('stopped when Eclipse closed' in w for w in warnings))

    def test_a_training_folder_made_outside_a_set_comes_in_with_its_captions(self):
        folder = Path(self.tmp) / 'output' / 'lora-studio' / 'Maya_v6-ai-toolkit'
        (folder / 'images').mkdir(parents=True)
        for index in range(3):
            (folder / 'images' / ('%03d.png' % index)).write_bytes(picture(index * 5 + 1))
            (folder / 'images' / ('%03d.txt' % index)).write_text('myav woman, Full body, standing in a lobby %d' % index, encoding='utf-8')
        (folder / 'config.yaml').write_text('        linear: 32\n        linear_alpha: 32\n        steps: 1500\n          resolution: [768]\n', encoding='utf-8')
        (folder / 'output' / 'Maya_v6_myav').mkdir(parents=True)
        (folder / 'output' / 'Maya_v6_myav' / 'Maya_v6_myav.safetensors').write_bytes(b'1')
        listed = self.context.outside_folders()['folders']
        self.assertEqual([(r['name'], r['pictures'], r['captioned'], r['trained'], r['held']) for r in listed],
                         [('Maya_v6-ai-toolkit', 3, 3, True, False)])
        made = self.context.import_folder(dict(folder='Maya_v6-ai-toolkit', cast_id='c0000000000a1'))
        dataset = made['dataset']
        self.assertEqual((made['added'], dataset['name'], dataset['trigger'], dataset['class_word']), (3, 'Maya v6', 'myav', 'woman'))
        self.assertEqual(sorted(i['caption'] for i in dataset['items'])[0], 'Full body, standing in a lobby 0')
        self.assertEqual({k: dataset['settings'][k] for k in ('rank', 'alpha', 'steps', 'resolution')}, dict(rank=32, alpha=32, steps=1500, resolution=768))
        self.assertEqual(dataset['lora']['cast_id'], 'c0000000000a1')
        self.assertEqual([r['name'] for r in self.context.checkpoint_list(dict(dataset=dataset['id']))['checkpoints']], ['Maya_v6_myav.safetensors'])
        for bad in ('../input', 'a/b', '', None):
            with self.assertRaises(ValueError):
                self.context.import_folder(dict(folder=bad))

    def test_trainer_setup_and_login_are_guarded(self):
        import sys
        if sys.platform != 'win32':
            with self.assertRaises(ValueError) as caught:
                self.context.trainer_install({})
            self.assertEqual(str(caught.exception), 'setup_windows_only')
        self.assertEqual(self.context.trainer_install_status()['phase'], 'idle')
        for token in ('', 'abc', 'hf_short', 'hf_' + 'a' * 30 + '; rm'):
            with self.assertRaises(ValueError):
                self.context.hf_login(dict(token=token))

    def test_a_new_version_no_more_like_the_person_leaves_the_earlier_one_on_the_card(self):
        with mock.patch('freevideo_engine.lora_studio.routes.find_faces', return_value=None):
            dataset = self.context.from_card(dict(cast_id='c0000000000a1'))['dataset']
        earlier = dict(dataset=dataset['id'] + 'x', lora='Maya_v6c.safetensors', strength=1.0, trigger='mya', prompt_suffix='red coat')
        self.store.link('c0000000000a1', earlier)
        output = Path(self.tmp) / 'output' / 'run2'
        output.mkdir()
        name = 'Maya_%s' % dataset['trigger']
        for step in (500, 1000):
            (output / ('%s_%09d.safetensors' % (name, step))).write_bytes(b'%d' % step)
        (output / ('%s.safetensors' % name)).write_bytes(b'final')
        films = []

        def film(graph):
            films.append(graph)
            return dict(filename='t%d.mp4' % len(films), subfolder='', type='output')

        def score(body):
            graph = films[int(body['video']['filename'][1:-4]) - 1]
            adapters = json.loads(graph['2']['inputs']['adapters'])
            return dict(score=0.70 if adapters[0]['name'] == 'Maya_v6c.safetensors' else 0.60, worst=0.55)
        with mock.patch('freevideo_engine.keeping.notify'), mock.patch.object(self.context.autocheck, 'start') as start:
            result = self.context.finished(dict(dataset=dataset['id'], id='r2', phase='complete', output=str(output), steps=1000))
        previous = start.call_args.kwargs['previous']
        self.assertEqual(previous['lora'], 'Maya_v6c.safetensors')
        self.assertNotEqual(self.store.links()['c0000000000a1']['lora'], 'Maya_v6c.safetensors')   # the final file went on first
        with mock.patch.object(self.context.autocheck, '_film', film), mock.patch.object(self.context, 'test_score', score), \
                mock.patch('freevideo_engine.keeping.notify') as notify:
            self.context.autocheck._run(dataset['id'], previous)
        state = self.context.autocheck.state(dataset['id'])
        self.assertEqual(state['kept'], 'Maya_v6c.safetensors', state)
        self.assertEqual(self.store.links()['c0000000000a1'], {k: v for k, v in earlier.items()})
        lora = self.store.get(dataset['id'])['lora']
        self.assertIsNone(lora['cast_id'])
        self.assertEqual(lora['held_card'], 'c0000000000a1')
        self.assertIn('keeps Maya_v6c', notify.call_args[0][1])
        # Putting the new one on by hand still links the card.
        self.context.promote(dict(dataset=dataset['id'], checkpoint=self.context.checkpoint_rows(self.store.get(dataset['id']))[0][-1]['name']))
        self.assertNotEqual(self.store.links()['c0000000000a1']['lora'], 'Maya_v6c.safetensors')
        self.assertTrue(result['lora'])

    def test_after_training_the_best_checkpoint_is_found_and_used(self):
        from freevideo_engine.lora_studio import autocheck
        with mock.patch('freevideo_engine.lora_studio.routes.find_faces', return_value=None):
            dataset = self.context.from_card(dict(cast_id='c0000000000a1'))['dataset']
        output = Path(self.tmp) / 'output' / 'run'
        output.mkdir()
        name = 'Maya_%s' % dataset['trigger']
        for step in (250, 500, 750):
            (output / ('%s_%09d.safetensors' % (name, step))).write_bytes(b'%d' % step)
        (output / ('%s.safetensors' % name)).write_bytes(b'final')
        scores = {250: (0.50, 0.45), 500: (0.71, 0.66), 750: (0.72, 0.40), None: (0.70, 0.64)}
        films = []

        def film(graph):
            films.append(graph)
            return dict(filename='test_%d.mp4' % len(films), subfolder='', type='output')

        def score(body):
            step = order[int(body['video']['filename'][5:-4]) - 1]
            return dict(score=scores[step][0], worst=scores[step][1])
        # Six first-pass shots, then 500 (recommended) and 750 (best score) twice more each with other seeds.
        order = [250, 500, 750, None, 500, 500, 750, 750]
        with mock.patch('freevideo_engine.keeping.notify'):
            result = self.context.finished(dict(dataset=dataset['id'], id='r1', phase='complete', output=str(output), steps=1000))
        self.assertTrue(self.context.auto_check_wanted(dataset['id'], result))
        with mock.patch.object(self.context.autocheck, '_film', film), mock.patch.object(self.context, 'test_score', score), \
                mock.patch('freevideo_engine.keeping.notify') as notify:
            self.context.autocheck._run(dataset['id'])
        state = self.context.autocheck.state(dataset['id'])
        self.assertEqual(state['phase'], 'done', state)
        self.assertEqual(len(films), 8)
        self.assertEqual([c.get('seeds') for c in state['cells']], [None, 3, 3, None])
        self.assertEqual(state['chosen']['step'], 500)        # 750 scores higher but loses the face at its worst
        self.assertEqual(self.store.get(dataset['id'])['lora']['step'], 500)
        self.assertEqual(self.store.links()['c0000000000a1']['lora'].rsplit('_', 1)[-1], 'step500.safetensors')
        self.assertIn('step 500', notify.call_args[0][1])
        self.assertEqual(self.store.get(dataset['id'])['tests'][-1]['chosen'], state['chosen']['name'])
        self.assertEqual([r['name'] for r in autocheck.pick([dict(name=str(i)) for i in range(12)])], ['0', '2', '4', '7', '9', '11'])

    def test_practice_pictures_stay_natural(self):
        words = ' '.join(row['prompt'] for row in plans.CHARACTER).lower()
        for exaggerated in ('mouth wide open', 'teeth clenched', 'furious', 'neon', 'big warm smile showing the teeth'):
            self.assertNotIn(exaggerated, words)
        self.assertEqual(store.KIND_SETTINGS['character']['steps'], 1000)
        self.assertNotIn('object', store.KIND_SETTINGS)


if __name__ == '__main__':
    unittest.main()


class CheckpointChoiceTests(unittest.TestCase):
    def test_likeness_is_the_median_of_each_seconds_best_face(self):
        samples = [dict(faces=[dict(score=.7), dict(score=.2)]), dict(faces=[dict(score=.8)]), dict(faces=[]), dict(faces=[dict(score=.6)])]
        self.assertEqual(training.likeness(samples), dict(score=.7, worst=.6, seconds=3))
        self.assertIsNone(training.likeness([dict(faces=[])]))

    def test_earliest_checkpoint_as_good_as_the_best_is_recommended(self):
        rows = [dict(name='a_0500', step=500, score=.61), dict(name='a_0750', step=750, score=.77),
                dict(name='a_1000', step=1000, score=.78), dict(name='a', step=None, score=.785)]
        self.assertEqual(training.recommend(rows), 'a_0750')
        self.assertIsNone(training.recommend([dict(name='a', step=None, score=None)]))
        james = [dict(name='s625', step=625, score=.47, worst=.10), dict(name='s875', step=875, score=.46, worst=.40)]
        self.assertEqual(training.recommend(james), 's875')   # the face that comes and goes is passed over


class HabitTests(unittest.TestCase):
    def rows(self, *captions_):
        return [dict(caption=text) for text in captions_]

    def test_too_many_seated_pictures_warn(self):
        rows = self.rows(*['scv woman sitting on a chair, full body'] * 4, *['scv woman standing in a street, full body'] * 6)
        found = captions.habits(rows)
        self.assertEqual(len(found), 1)
        self.assertIn('4 of 10 pictures show them sitting', found[0])

    def test_a_varied_set_has_no_warning(self):
        rows = self.rows('scv woman sitting on a chair, full body', *['scv woman standing, full body'] * 5,
                         *['scv woman, close-up portrait, serious'] * 3, 'scv woman walking, medium shot')
        self.assertEqual(captions.habits(rows), [])

    def test_all_close_ups_warn(self):
        self.assertIn('close-ups', captions.habits(self.rows(*['scv woman, close-up portrait'] * 8))[0])

    def test_small_or_uncaptioned_sets_are_left_alone(self):
        self.assertEqual(captions.habits(self.rows(*['sitting'] * 4)), [])
        self.assertEqual(captions.habits([dict(caption='')] * 10), [])
