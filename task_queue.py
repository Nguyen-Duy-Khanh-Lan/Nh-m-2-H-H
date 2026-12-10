"""V7 - Hàng đợi FIFO thread-safe và worker pool cho tác vụ phân tích video.

Điều phối trong MỘT tiến trình Flask. Không thay thế Redis/Celery cho nhiều máy chủ.
"""
from collections import deque
from threading import Condition, Thread


class JobScheduler:
    def __init__(self, worker, max_workers=2, max_queue=20,
                 policy='fifo', start_paused=False):
        self.worker = worker
        self.max_workers = max(1, min(4, int(max_workers)))
        self.active_limit = self.max_workers
        self.max_queue = max(1, min(100, int(max_queue)))
        if policy not in ('fifo', 'priority', 'sjf'):
            raise ValueError('Unsupported scheduling policy')
        self.policy = policy
        self._paused = bool(start_paused)
        self._stopping = False
        self._metadata = {}
        self._condition = Condition()
        self._waiting = deque()
        self._running = set()
        self._threads = []
        self._started = False

    def _start_locked(self):
        if not self._started:
            self._started = True
            for index in range(self.max_workers):
                thread = Thread(target=self._worker_loop, name=f"video-worker-{index+1}", daemon=True)
                self._threads.append(thread)
                thread.start()

    def start(self):
        """Open a staged batch so priority/SJF can order all submitted jobs."""
        with self._condition:
            if self._stopping:
                return
            self._paused = False
            self._start_locked()
            self._condition.notify_all()

    def shutdown(self):
        """Release idle daemon workers when an OS Lab batch completes."""
        with self._condition:
            self._stopping = True
            self._condition.notify_all()

    def enqueue(self, job_id, *, priority=0, expected_cost=None):
        """Return (accepted, reason); repeat submissions do not duplicate jobs."""
        with self._condition:
            if self._stopping:
                return False, "stopped"
            if job_id in self._waiting or job_id in self._running:
                return False, "duplicate"
            if len(self._waiting) >= self.max_queue:
                return False, "full"
            self._waiting.append(job_id)
            self._metadata[job_id] = (int(priority), float(expected_cost) if expected_cost is not None else float('inf'))
            if not self._paused:
                self._start_locked()
                self._condition.notify()
            return True, "queued"

    def configure(self, *, policy=None, worker_limit=None):
        """Dynamically tune future dispatches; never stop or preempt active jobs."""
        with self._condition:
            if policy is not None:
                if policy not in ('fifo', 'priority', 'sjf'):
                    raise ValueError('Unsupported scheduling policy')
                self.policy = policy
            if worker_limit is not None:
                if type(worker_limit) is not int or not 1 <= worker_limit <= self.max_workers:
                    raise ValueError('Worker limit is outside pool capacity')
                self.active_limit = worker_limit
            self._condition.notify_all()
            return self.snapshot()

    def cancel(self, job_id):
        """Only cancel tasks that have not begun processing."""
        with self._condition:
            if job_id in self._running:
                return False
            try:
                self._waiting.remove(job_id)
            except ValueError:
                return False
            self._metadata.pop(job_id,None)
            return True

    def _pop_next_locked(self):
        if self.policy == 'fifo':
            job_id = self._waiting.popleft()
        else:
            candidates = list(self._waiting)
            if self.policy == 'priority':
                job_id = max(candidates, key=lambda job: self._metadata.get(job,(0,float('inf')))[0])
            else:
                job_id = min(candidates, key=lambda job: self._metadata.get(job,(0,float('inf')))[1])
            self._waiting.remove(job_id)
        self._metadata.pop(job_id,None)
        return job_id

    def snapshot(self):
        with self._condition:
            return {
                "queued": len(self._waiting),
                "running": len(self._running),
                "worker_limit": self.active_limit,
                "worker_capacity": self.max_workers,
                "queue_limit": self.max_queue,
                "policy": self.policy,
                "waiting_ids": list(self._waiting),
                "running_ids": sorted(self._running),
                "thread_ids": [{"name":t.name,"native_id":getattr(t,"native_id",None)} for t in self._threads],
            }

    def _worker_loop(self):
        while True:
            with self._condition:
                while (not self._waiting or self._paused or len(self._running) >= self.active_limit) and not self._stopping:
                    self._condition.wait()
                if self._stopping and not self._waiting:
                    return
                if self._stopping and self._paused:
                    return
                job_id = self._pop_next_locked()
                self._running.add(job_id)
            try:
                self.worker(job_id)
            except Exception:
                # An error in one job must never terminate the worker loop.
                import logging
                logging.exception("Unexpected background job exception: %s", job_id)
            finally:
                with self._condition:
                    self._running.discard(job_id)
                    self._condition.notify_all()
