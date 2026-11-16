from collections import OrderedDict
from contextvars import ContextVar
import copy
from functools import wraps
from itertools import islice
import json
import re
import threading
import time

from .request_context import RequestCancelled, checkpoint


_active = ContextVar('sfx_progress', default=None)
FIELDS = frozenset(('id', 'libraryId', 'path', 'fileName', 'extension', 'parentPath', 'sizeBytes',
                    'durationMs', 'sampleRate', 'channels', 'description', 'ucsCatid', 'ucsCategory',
                    'ucsSubcategory', 'ucsConfidence', 'vendor', 'collection', 'favorite', 'available',
                    'score', 'keywordScore', 'semanticScore'))


class ProgressRegistry:
    def __init__(self, capacity=8, ttl=300, clock=time.monotonic):
        if type(capacity) is not int or capacity < 1 or not 0 < ttl <= 3600:
            raise ValueError('Invalid progress capacity or lifetime')
        self.capacity, self.ttl, self.clock = capacity, ttl, clock
        self.lock = threading.Lock()
        self.entries = OrderedDict()

    @staticmethod
    def validate(token):
        if not isinstance(token, str) or re.fullmatch(r'[A-Za-z0-9_-]{1,128}', token) is None:
            raise ValueError('Invalid search progress token')

    def _prune(self):
        expired = self.clock() - self.ttl
        for token, entry in list(self.entries.items()):
            if entry['updated'] < expired:
                del self.entries[token]

    def begin(self, token):
        self.validate(token)
        with self.lock:
            self._prune()
            if token in self.entries:
                raise ValueError('Search progress token already used')
            if len(self.entries) >= self.capacity:
                retired = next((key for key, entry in self.entries.items()
                                if entry['payload']['state'] in ('complete', 'cancelled', 'failed')), None)
                if retired is None:
                    return None
                del self.entries[retired]
            lease = token, object()
            self.entries[token] = {'lease': lease, 'updated': self.clock(), 'payload': {
                'version': 1, 'state': 'running', 'revision': 0, 'stage': 'preparing',
                'results': [], 'approximate': False, 'total': None}}
            return lease

    def publish(self, lease, records, *, approximate, stage):
        checkpoint()
        if lease is None:
            return False
        bounded = []
        for record in islice(records, 200):
            bounded.append({key: (value[:1000] if key == 'description' else value[:4096])
                            if isinstance(value, str) else value for key, value in record.items() if key in FIELDS})
        while bounded and len(json.dumps(bounded, ensure_ascii=True, allow_nan=False).encode('utf8')) > 512 * 1024:
            bounded = bounded[:len(bounded) // 2]
        with self.lock:
            checkpoint()
            self._prune()
            entry = self.entries.get(lease[0])
            if entry is None or entry['lease'] is not lease or entry['payload']['state'] not in ('running', 'provisional'):
                return False
            entry['payload'].update(state='provisional', stage=stage, results=bounded,
                                    approximate=bool(approximate), revision=entry['payload']['revision'] + 1)
            entry['updated'] = self.clock()
            return True

    def finish(self, lease, state):
        if lease is None:
            return
        with self.lock:
            entry = self.entries.get(lease[0])
            if entry is not None and entry['lease'] is lease:
                entry['payload'].update(state=state, stage=state, results=[], revision=entry['payload']['revision'] + 1)
                entry['updated'] = self.clock()

    def status(self, token):
        self.validate(token)
        with self.lock:
            self._prune()
            entry = self.entries.get(token)
            return copy.deepcopy(entry['payload']) if entry else {
                'version': 1, 'state': 'missing', 'revision': 0, 'stage': 'pending',
                'results': [], 'approximate': False, 'total': None}

    def clear(self):
        with self.lock:
            self.entries.clear()


def preview_requested():
    active = _active.get()
    return active is not None and active[1] is not None


def publish_preview(records, *, approximate, stage='candidates'):
    active = _active.get()
    return active[0].publish(active[1], records, approximate=approximate, stage=stage) if active else False


def progressive_search(function):
    @wraps(function)
    def wrapped(self, *args, **kwargs):
        identifier = kwargs.pop('progress_id', None)
        if identifier is None:
            return function(self, *args, **kwargs)
        if kwargs.get('session_id') is not None or kwargs.get('tree_node_id') is not None:
            raise ValueError('Progress is only available for new searches')
        registry = self.search_progress_store
        lease = registry.begin(identifier)
        token = _active.set((registry, lease))
        state = 'failed'
        try:
            result = function(self, *args, **kwargs)
            state = 'complete'
            return result
        except RequestCancelled:
            state = 'cancelled'
            raise
        finally:
            _active.reset(token)
            registry.finish(lease, state)
    return wrapped
