"""Agent jobs: one durable record per request, dependencies, GPU turn-taking and status.

Generation uses the studio's durable chain runner. Jobs keeps Agent chains in
FIFO order until the runner is free. Local image and VLM jobs (prompt enhancement and questions) only
start when that queue is empty, and video generation waits while either runs. Jobs
may read other jobs' results (a frame, a clip, an enhanced prompt); such a job
waits until those finish and fails with dependency_failed if one does not.
"""
import asyncio
import atexit
import hashlib
from copy import deepcopy
import json
import logging
import math
import os
import re
import secrets
import shutil
import stat
from pathlib import Path
import threading
import time
import uuid
from urllib.parse import parse_qs, urlsplit

from . import spec as specs
from . import schema, errors, assets
from .length import single_frame_limit
from ..system import windows

# Keep the original import surface for callers of this module.
from .jobs_support import (
    _continued_part_problem, _KEPT, _ReceiptWrites, _Warmed, ACTIVE, CAST_AGAIN, chain_error,
    continuation_problems, continuation_unavailable, cut_problems, DONE, forget_record, GPU_KINDS,
    IMAGE_ERRORS, image_reference, IMAGE_WAIT_ERRORS, IMAGE_WAIT_NOTICES, iso, JobError, length_problem,
    library_id, library_view, ManagedByProduction, middle_problems, now, original_audio_problems,
    part_prompt_problems, parts_problems, PEOPLE_NEED_QWEN, RECORD_RETENTION, replace, result_view,
    single_block, USER_STOP_NEXT, user_stop_notice, VLM_ERRORS,
)
from .jobs_records import _RecordsMixin
from .jobs_requests import _RequestsMixin
from .jobs_status import _StatusMixin
from .jobs_scheduler import _SchedulerMixin
from .jobs_generation import _GenerationMixin
from .jobs_media import _MediaMixin


class Jobs(_RecordsMixin, _RequestsMixin, _StatusMixin, _SchedulerMixin, _GenerationMixin, _MediaMixin):
    def __init__(self, port, directory, *, clock=now):
        self.port = port
        self.ticks = 0
        self.directory = Path(directory)
        self.clock = clock
        self.jobs = {}
        self.unreadable = 0
        self.lock = threading.RLock()
        self._receipts = _ReceiptWrites(self.directory) if windows() else None
        self.cpu = threading.Semaphore(1)
        # Optional executor hook: called as parent_allowed(row['parent']) before a
        # child with a parent may start. A False answer records the job as cancelled.
        self.parent_allowed = None
        # Optional: called as session_open(sid) while work for a conversation is committed; raises if it is gone.
        self.session_open = None
        from .projects import Projects
        # The page keeps its projects under ComfyUI's output folder; loading may already poll project jobs.
        self.projects = Projects(port.output_root)
        from .images import Images
        self.images = Images(self, self.directory.parent / 'images')
        from .whitebox import Whitebox
        self.whitebox = Whitebox(self.directory.parent / 'whitebox', port.output_root)
        self.load()
        from .productions import Productions
        self.productions = Productions(self)
        from .cast import Cast
        self.cast = Cast(self)
        films = self.parent_allowed
        # A card's reference pictures are its own children; everything else belongs to a film.
        self.parent_allowed = lambda parent: (self.cast.allows(parent) if 'cast' in parent
                                              else films(parent) if films is not None else True)
