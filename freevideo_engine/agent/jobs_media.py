"""Image and VLM jobs and film assembly."""

import hashlib
import json
from pathlib import Path
from . import spec as specs
from . import assets

from .jobs_support import (
    IMAGE_ERRORS, image_reference, IMAGE_WAIT_ERRORS, iso, JobError, library_id, library_view,
    PEOPLE_NEED_QWEN, VLM_ERRORS,
)


class _MediaMixin:

    # Local image generation ----------------------------------------------------------------------------
    def resolve_image_cast(self, spec):
        """Pin character card pictures before saving the job, including across restarts/replays."""
        if spec['kind'] != 'image':
            return
        for i, person in enumerate(spec.get('people', [])):
            identity = person.get('cast')
            if identity is None:
                continue
            path = '/people/%d/cast' % i
            try:
                card = self.cast.get(identity)
            except JobError as error:
                if error.code != 'not_found':
                    raise
                specs.fail(path, 'an existing character card ID from GET /freevideo/agent/v1/cast')
            if card['kind'] != 'character':
                specs.fail(path, 'a character card, rather than a setting card')
            picture = next((row for row in card['images'] if row['label'] == 'front'), None)
            if picture is None:
                specs.fail(path, 'a character card with a front picture; add or generate one first')
            person.pop('cast')
            person['image'] = picture['media']['file']
            person.setdefault('name', card['name'][:40])

    def wait_image(self, row, code, *, waiting_for=None):
        if code not in IMAGE_WAIT_ERRORS:
            return False
        if row.get('_cancel'):
            self.finish(row, 'cancelled', error=dict(code='cancelled'))
            return True
        waiting_for = [waiting_for or ('video' if code == 'busy_video' else 'image')]
        row.pop('_image', None)
        if row['status'] != 'waiting' or row.get('waiting_for') != waiting_for:
            self.touch(row, status='waiting', started_at=None, waiting_for=waiting_for)
        return True

    def start_image(self, row):
        spec = row['spec']
        row['_phase'] = 'preparing images'
        value = {k: spec[k] for k in ('width', 'height', 'seed', 'loras') if k in spec}
        # Every request goes to the installed or chosen model, and a shape without width and height is sized for it
        # (H3 Image starts at 4 MP). Only the Qwen composer places people, and Qwen-Image 2.1 is for non-commercial
        # work: it is never picked over another installed model for that; a request names it to use it.
        model = self.port.image_model(spec.get('model'))
        if spec.get('people') and model != 'qwen-image-2.1-turbo':
            raise JobError('invalid_request', PEOPLE_NEED_QWEN)
        if model != 'qwen-image-2.1-turbo' or spec.get('model'):
            value['model'] = model
        from ..image_gen import image_model
        if 'aspect' in spec:
            value.update(zip(('width', 'height'), image_model.size(model, spec['aspect'], spec.get('tier', 'standard')) or
                             (spec['width'], spec['height'])))
        elif model == 'qwen-image-2.1-turbo' and max(value['width'], value['height']) > 2048:
            raise JobError('invalid_request', IMAGE_ERRORS['invalid_request'])
        else:
            value.update(zip(('width', 'height'), image_model.at_least_four_megapixels(model, value['width'], value['height'])))
        if spec.get('people'):
            # A first frame: the people's pictures at the asked places, in the scene shown or described.
            action = 'compose'
            value['people'] = [dict(person, image=image_reference(self.port, person['image'])) for person in spec['people']]
            if spec.get('scene_image'):
                value['scene_image'] = image_reference(self.port, spec['scene_image'])
            else:
                value['scene'] = spec['prompt']
        else:
            action = 'generate'
            value.update(prompt=spec['prompt'], images=[image_reference(self.port, name) for name in spec['images']])
            metadata = spec.get('metadata') or {}
            if metadata.get('cast_card') and metadata.get('cast_part') == 'back':
                value['cast_view'] = 'back'
        if row.get('_cancel'):
            raise JobError('cancelled', IMAGE_ERRORS['cancelled'])
        row['_image'] = self.port.image_start(action, value)
        row['_phase'] = 'starting'
        row.pop('waiting_for', None)
        self.touch(row, status='running', started_at=self.clock())
        if row.get('_cancel'):
            self.port.image_cancel(row['_image'])

    def poll_image(self, row):
        try:
            state = self.port.image_status(row['_image'])
        except ValueError:
            self.finish(row, 'failed', error=dict(code='unknown_job'))
            return
        phase = state.get('phase')
        if phase in ('queued', 'starting', 'progress', 'cancelling'):
            row['_phase'] = state.get('stage') if phase == 'progress' else phase
        elif phase == 'complete':
            from PIL import Image
            relative = state['file']
            with Image.open(self.port.input_path(relative)) as picture:
                width, height = picture.size
            result = dict(assets.view(relative, 'input'), width=width, height=height)
            result['thumbnail'] = result['url']
            seed = state.get('seed', row['spec'].get('seed'))
            if seed is not None:
                result['seed'] = seed
            self.finish(row, 'succeeded', result=result)
        elif phase == 'cancelled':
            self.finish(row, 'cancelled', error=dict(code='cancelled'))
        else:
            failure = state.get('error')
            code = failure.get('code') if isinstance(failure, dict) else failure
            code = code or 'generation_failed'
            if not self.wait_image(row, code):
                self.finish(row, 'failed', error=dict(code=code, report_id=state.get('report_id'), memory=state.get('memory'),
                                                     stage=state.get('stage'), other_usage=state.get('other_usage')))

    # Local VLM -----------------------------------------------------------------------------------------
    def start_vlm(self, row):
        spec = row['spec']
        self.touch(row, status='running', started_at=self.clock())
        row['_phase'] = 'preparing images'
        if row['kind'] == 'enhance':
            media = []
            for role in ('first', 'last'):
                if role in spec['media']:
                    media.append(dict(file=self.media_file(row, spec['media'][role], role), role=role))
            for i, item in enumerate(spec['media'].get('references', []), 1):
                media.append(dict(file=self.media_file(row, item, 'reference-%02d' % i), role='reference'))
            value, action = dict(text=spec['text'], seconds=spec['seconds'], media=media), 'rewrite'
        else:
            questions = []
            for q, item in enumerate(spec['questions'], 1):
                images = []
                for i, image in enumerate(item['images'], 1):
                    images.append(dict(file=self.media_file(row, image, 'q%d-image-%02d' % (q, i)),
                                       **({'label': image['label']} if image.get('label') else {})))
                if item.get('video'):
                    video = self.source_video(item['video'])
                    folder = 'freevideo/agent/%s/q%d-frames' % (row['id'], q)
                    frames = self.port.input_path(folder, create=True)
                    frames.mkdir(exist_ok=True)
                    for frame in self.port.sample_frames(video, frames, item['frames']):
                        name = Path(frame['path']).name
                        stamp = frame['seconds']
                        images.append(dict(file=folder + '/' + name, label='frame at %02d:%06.3f' % (
                            int(stamp // 60), stamp % 60)))
                questions.append(dict(text=item['text'], images=images))
            value = dict(questions=questions, format=spec['format'], max_tokens=spec['max_tokens'])
            if spec.get('system'):
                value['system'] = spec['system']
            action = 'ask'
        if row.get('_cancel'):
            raise JobError('cancelled', 'Cancelled before it started')
        row['_phase'] = 'starting'
        row['_vlm'] = self.port.vlm_start(action, value)

    def poll_vlm(self, row):
        try:
            state = self.port.vlm_status(row['_vlm'])
        except ValueError:
            self.finish(row, 'failed', error=dict(code='lost', message='The VLM result is no longer available'))
            return
        phase = state.get('phase')
        if phase in ('starting', 'loading', 'rewriting', 'answering', 'finishing', 'cancelling'):
            row['_phase'] = phase
            stage = (state.get('diagnostics') or {}).get('stage')
            row['_detail'] = stage
            return
        timings = {k: v for k, v in (state.get('diagnostics') or {}).items()
                   if k in ('load_seconds', 'rewrite_seconds', 'answer_seconds', 'worker_seconds', 'input_tokens',
                            'output_tokens', 'decode_tokens_per_second')}
        if phase == 'complete':
            if row['kind'] == 'enhance':
                result = dict(text=state.get('text'), timings=timings)
            else:
                result = dict(answers=state.get('answers') or [], timings=timings)
            self.finish(row, 'succeeded', result=result)
        elif phase == 'cancelled':
            self.finish(row, 'cancelled', error=dict(code='cancelled', message='Cancelled'))
        else:
            code = state.get('error') or 'vlm_failed'
            self.finish(row, 'failed', error=dict(code=code, message=VLM_ERRORS.get(code, 'The local VLM failed: ' + code),
                                                   retryable=code in ('busy', 'out_of_memory', 'timeout')))

    # Assembly ------------------------------------------------------------------------------------------
    def run_assemble(self, row):
        spec = row['spec']
        clips = []
        for item in spec['clips']:
            clips.append(dict(path=str(self.source_video(item)), start=item.get('start', 0.), end=item.get('end')))
        # Every sequence is saved as a library work, so it shows in My works and has a library link.
        # The identity comes from the job id, so it survives a process restart during assembly.
        run = hashlib.sha256(row['id'].encode()).hexdigest()[:32]
        relative = 'FreeVideo/%s/%s/video.mp4' % (iso(row['created_at'])[:10], run)
        out = self.port.output_path(relative, create=True)
        removed = None
        flags = spec.get('strip_music')
        if spec['audio'] and isinstance(flags, list) and len(flags) == len(clips) and any(flags):
            # Shots that asked for no music lose the score a video model added anyway (sound.clip_without_music).
            from .sound import clip_without_music
            removed, seen = [], {}
            talking = spec.get('speaking') if isinstance(spec.get('speaking'), list) and len(spec['speaking']) == len(clips) else [False] * len(clips)
            room = spec.get('room_tone') if isinstance(spec.get('room_tone'), list) and len(spec['room_tone']) == len(clips) else [False] * len(clips)
            for index, (clip, flag) in enumerate(zip(clips, flags)):
                if not flag:
                    continue
                row['_phase'] = 'checking music'
                row['_detail'] = json.dumps(dict(clip=index + 1, clips=len(clips)))
                if clip['path'] not in seen:
                    seen[clip['path']] = clip_without_music(self, row, clip['path'], speaking=bool(talking[index]),
                                                            certain=bool(room[index]))
                clip['path'], finding = str(seen[clip['path']][0]), seen[clip['path']][1]
                removed.append(dict(clip=index, **{k: v for k, v in finding.items() if k != 'take'}))
            row['_detail'] = None
        words = spec.get('speech_words')
        trims = []
        if spec['audio'] and isinstance(words, list) and len(words) == len(clips):
            # A shot with lines ends shortly after its last word, not where the video model stopped (media.speech_end).
            from .media import speech_end
            for index, (clip, count) in enumerate(zip(clips, words)):
                if not count:
                    continue
                cut = speech_end(clip['path'], count, start=clip.get('start') or 0, end=clip.get('end'))
                if cut is not None:
                    trims.append(dict(clip=index, end=cut, was=clip.get('end')))
                    clip['end'] = cut
        laid = []
        for item in spec.get('overlays') or ():
            source = item['source']
            laid.append(dict({k: v for k, v in item.items() if k != 'source'}, path=str(self.source_video(source)),
                             **{k: source[k] for k in ('start', 'end') if source.get(k) is not None}))
        row['_phase'] = 'assembling'
        def progress(value):
            row['_detail'] = value if isinstance(value, str) else json.dumps(value)[:200]
        with self.cpu:
            made = self.port.assemble(clips, out, transition=spec['transition'],
                                      transition_seconds=spec['transition_seconds'], transitions=spec.get('transitions'),
                                      look=spec.get('look') or 'none', letterbox=bool(spec.get('letterbox')),
                                      match_skin=bool(spec.get('match_skin')), master=bool(spec.get('master')),
                                      **({'match_groups': spec['match_groups']} if isinstance(spec.get('match_groups'), list)
                                         and len(spec['match_groups']) == len(clips) else {}),
                                      **({'skin_shine': [f if type(f) in (int, float) else bool(f) for f in spec['skin_shine_clips']]
                                          if isinstance(spec.get('skin_shine_clips'), list) and len(spec['skin_shine_clips']) == len(clips)
                                          else True} if spec.get('skin_shine') else {}),
                                      speaking=spec.get('speaking'),
                                      **({'overlays': laid} if laid else {}),
                                      width=spec.get('width'),
                                      height=spec.get('height'), audio=spec['audio'], progress=progress,
                                      cancelled=lambda: bool(row.get('_cancel')))
        if row.get('_cancel'):
            raise JobError('cancelled', 'Cancelled')
        manifest = dict(schema='freevideo.sequence', schema_version=1, job=row['id'], label=spec.get('label'), name=spec.get('name'),
                        project=spec.get('project'), created_at=iso(self.clock()),
                        clips=[dict(source={k: v for k, v in item.items() if k in ('from_job', 'library', 'file')},
                                    start=item.get('start', 0.), end=item.get('end')) for item in spec['clips']],
                        transition=spec['transition'], transition_seconds=spec['transition_seconds'],
                        transitions=made.get('transitions'), look=made.get('look', 'none'), letterbox=made.get('letterbox', False))
        if made.get('overlays'):
            manifest['overlays'] = made['overlays']
        if trims:
            manifest['speech_trims'] = trims
        # Always written, so a film whose shots kept their music says why: 'not_asked' (no clip was marked), or a row per clip.
        manifest['music_removed'] = removed if removed is not None else 'not_asked'
        out.with_suffix('.json').write_text(json.dumps(manifest, indent=1), encoding='utf-8')
        out.with_suffix('.request.json').write_text(json.dumps(dict(success=True, geometry={
            k: made.get(k) for k in ('seconds', 'frames', 'width', 'height')}, sequence=manifest)), encoding='utf-8')
        return dict(library_id=library_id(relative), video=library_view(self.port, relative),
                    **{k: made.get(k) for k in ('seconds', 'frames', 'width', 'height', 'has_audio', 'clips')})
