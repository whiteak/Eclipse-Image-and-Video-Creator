"""Durable execution of the pure production machine, sharing Jobs' queue and lock.

State, operation replies, rejected submissions and cancellation tombstones share
one atomic receipt. Persist intent before dispatch; Jobs persists parent.ref in
its own submission transaction, so a crash between the two writes cannot repeat
an accepted child. No director loop or model calls are started here.
"""
import asyncio
from copy import deepcopy
from datetime import datetime
import hashlib
import json
import logging
import math
import os
from pathlib import Path
import re
from statistics import median
import tempfile
import threading
import time
import uuid

from . import drama, production, schema, spec, errors, operation_receipts, take_qa
from .jobs import DONE, JobError, iso, parts_problems
from .forecast import generation_estimate
from .length import WAIT_SECONDS, capability_table, single_frame_limit
from .. import chain_plan

# Keep the original import surface for callers of this module.
from .productions_support import (
    _beats, _detail, _domain, _GOT, _JobDirectorAdapter, _JobTools, _NAME, _on_frames, _POINTER, _quoted,
    _ROW_KEYS, _rows, _safe_error, _safe_row, DEFAULT_MASTER, DirectorAdapter, ensemble_shot, failure,
    FILM_STOPPED_NEXT, INSERT_DISSOLVE, join_finish, laid_ids, LAID_SECONDS, MASTER_WAIT, MASTERS,
    MaterialRejected, MAX_CHILDREN, MAX_GENERATION, MAX_WAIT, MAX_WAITERS, overlays, pictures_each,
    ProductionFailure, READY_SECONDS, REQUEST_ID, SCORE_EXTRA, score_words, screen_source, SHEET_LEAST,
    SHEET_MOST, SPARE_DAYS, spare_days, written_lines,
)
from .productions_board import _BoardMixin
from .productions_planning import _PlanningMixin
from .productions_director import _DirectorMixin
from .productions_finish import _FinishMixin
from .productions_review import _ReviewMixin
from .productions_shots import _ShotsMixin


class Productions(_BoardMixin, _PlanningMixin, _DirectorMixin, _FinishMixin, _ReviewMixin, _ShotsMixin):
    def __init__(self, jobs):
        self.jobs = jobs
        self.directory = jobs.directory / 'productions'
        self.records = {}
        self.changed = threading.Condition(jobs.lock)
        self._waiters = {}
        self._waiter_lock = threading.Lock()
        # gate(action, *, by, estimate_seconds, refs, question, shape, beats) raises when the user must approve first.
        self.gate = None
        # transcribe(path) -> heard text; a machine without a speech model gets a note instead of a comparison.
        self.transcribe = take_qa.recognise
        self._inspecting = set()
        self._branding = set()
        self._mastering = set()
        self._clearing = set()   # films whose spare takes are being deleted
        self._scoring = set()
        self._looking = set()
        self._continuing = set()   # (film, join) whose continuity check runs (productions_finish._continuity)
        # note(session, event) writes what the built-in director did into the film's conversation.
        self.note = None
        # The built-in director of each film runs on its own thread: {id: (thread, revision it stopped at or None)}.
        self._directors = {}
        self._closed = threading.Event()
        self.load()
        jobs.parent_allowed = self.allows
