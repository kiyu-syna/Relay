"""Runtime admission shared by project jobs and standalone media jobs.

There is deliberately no waiting queue: a rejected request creates no worker.
Cancellation signals a lease but never releases it before its owner finishes.
"""
from __future__ import annotations

import threading
import time


class JobCapacityError(RuntimeError):
    pass


class JobLease:
    def __init__(self, dispatcher, owner, lane):
        self.dispatcher, self.owner, self.lane = dispatcher, owner, lane
        self.cancel = threading.Event()
        self.released = False

    def release(self):
        with self.dispatcher._condition:
            if self.released:
                return
            self.released = True
            self.dispatcher._active.pop(self.owner, None)
            self.dispatcher._condition.notify_all()


class JobDispatcher:
    def __init__(self):
        self._condition = threading.Condition()
        self._active = {}
        self._closing = False
        # 'network' is for jobs that only wait on a remote service (translation, speaker roles),
        # so they may overlap with one local heavy job.
        # 'voice' is loading the voice model. The app loads it as it opens; holding the one heavy place for that (5 s to a
        # minute on a cold machine) kept an export or a text scan waiting, so it has a place of its own.
        # 'scan' (subtitle detection and reading), 'dub' (making the voice) and 'render' (the export) are the three kinds of heavy
        # project work. Each needs a different part of the machine and a model of its own that serves one video at a time, so
        # one of each runs side by side (a video exports while the next is read or voiced). 'heavy' is what is left: the
        # voice preview and the warm-up of the models. A limit may be a function, asked at every admission: the exports allowed
        # at once follow the memory that is free then.
        self._limits = {'heavy': 1, 'preprocess': 1, 'network': 3, 'voice': 1, 'scan': 1, 'dub': 1, 'render': 1}

    def set_limit(self, lane: str, limit) -> None:
        with self._condition:
            if lane not in self._limits:
                raise ValueError('Unknown workload lane')
            self._limits[lane] = limit
            self._condition.notify_all()

    def load(self, lane: str) -> int:
        """How many jobs of a lane are running now."""
        with self._condition:
            return sum(lease.lane == lane for lease in self._active.values())

    def limit_of(self, lane: str) -> int:
        limit = self._limits[lane]
        try:
            return max(1, int(limit() if callable(limit) else limit))
        except Exception:
            return 1

    def reserve(self, owner: str, lane: str = 'heavy') -> JobLease:
        with self._condition:
            if lane not in self._limits:
                raise ValueError('Unknown workload lane')
            if self._closing:
                raise JobCapacityError('Ứng dụng đang đóng, không thể nhận tác vụ mới.')
            if owner in self._active or sum(lease.lane == lane for lease in self._active.values()) >= self.limit_of(lane):
                raise JobCapacityError('Đang xử lý tác vụ khác. Vui lòng thử lại sau giây lát.')
            lease = JobLease(self, owner, lane)
            self._active[owner] = lease
            return lease

    def close(self, timeout: float = 0) -> bool:
        """Stop admission; signal cancel; return whether all owners have exited."""
        with self._condition:
            self._closing = True
            for lease in self._active.values():
                lease.cancel.set()
            deadline = time.monotonic() + max(0, timeout)
            while self._active:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return False
                self._condition.wait(remaining)
            return True
