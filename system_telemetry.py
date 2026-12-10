"""Independent low-overhead, real telemetry sampler for the local System Monitor.

Samples in a daemon thread, not in a request handler.  Missing device counters
remain None. CPU readings are measured (never extrapolated or made up).
"""
from __future__ import annotations
from collections import deque
from datetime import datetime, timezone
from threading import Event, RLock, Thread
import os
import time
import psutil
from gpu_v10 import snapshot as gpu_snapshot

MB = 1024 ** 2


def _attr(obj, name):
    value = getattr(obj, name, None) if obj is not None else None
    return None if value is None else int(value)


def _rate(current, previous, duration):
    if current is None or previous is None or duration <= 0:
        return None
    return round(max(0, current - previous) / duration / MB, 3)


class LiveTelemetry:
    def __init__(self, seconds=1.0, capacity=150, autostart=True):
        self.seconds = max(0.25, float(seconds))
        self.capacity = max(5, int(capacity))
        self._mutex = RLock()
        self._history = deque(maxlen=self.capacity)
        self._stop = Event()
        self._process = psutil.Process(os.getpid())
        self._cores = max(1, psutil.cpu_count(logical=True) or 1)
        self._prev = None
        self._last_error = None
        self._thread = None
        if autostart:
            self.start()

    def start(self):
        if self._thread and self._thread.is_alive():
            return
        self._thread = Thread(target=self._loop, name='bv-system-telemetry', daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2)

    def _loop(self):
        # The first process CPU reading needs a prior observation. No fake zero.
        while not self._stop.is_set():
            t_start = time.monotonic()
            try:
                self.sample_once()
            except (OSError, psutil.Error, ValueError) as exc:
                with self._mutex:
                    self._last_error = type(exc).__name__
            self._stop.wait(max(0.05, self.seconds - (time.monotonic() - t_start)))

    def sample_once(self):
        # Blocking interval produces a meaningful CPU window, independent of
        # psutil.cpu_percent(interval=None) requests elsewhere in the app.
        t0 = time.monotonic()
        cpu = psutil.cpu_percent(interval=0.2)
        now_mono = time.monotonic()
        mem = psutil.virtual_memory()
        proc_mem = self._process.memory_info()
        times = self._process.cpu_times()
        process_cpu_sec = float(times.user + times.system)
        try:
            disk = psutil.disk_io_counters()
        except (OSError, psutil.Error, AttributeError):
            disk = None
        try:
            network = psutil.net_io_counters()
        except (OSError, psutil.Error, AttributeError):
            network = None
        current = {
            'ts': time.time(), 'monotonic': now_mono,
            'proc_cpu': process_cpu_sec,
            'disk_read': _attr(disk, 'read_bytes'),
            'disk_write': _attr(disk, 'write_bytes'),
            'net_recv': _attr(network, 'bytes_recv'),
            'net_sent': _attr(network, 'bytes_sent'),
        }
        prior = self._prev
        elapsed = now_mono - prior['monotonic'] if prior is not None else None
        cpu_proc = None
        if elapsed and elapsed > 0 and process_cpu_sec >= prior['proc_cpu']:
            cpu_proc = round(min(100, max(0, 100 * (process_cpu_sec - prior['proc_cpu']) / (elapsed * self._cores))), 2)
        ram_total = round(mem.total / MB, 1)
        ram_available = round(mem.available / MB, 1)
        row = {
            'timestamp': datetime.fromtimestamp(current['ts'], timezone.utc).isoformat(),
            'sample_epoch': round(current['ts'], 3),
            'cpu_percent': round(float(cpu), 2),
            'ram_percent': round(float(mem.percent), 2),
            'ram_total_mb': ram_total,
            'ram_available_mb': ram_available,
            'ram_used_mb': round((mem.total - mem.available) / MB, 1),
            'process_cpu_percent': cpu_proc,
            'process_rss_mb': round(proc_mem.rss / MB, 1),
            'process_threads': self._process.num_threads(),
            'disk_read_mb_s': _rate(current['disk_read'], prior['disk_read'] if prior else None, elapsed or 0),
            'disk_write_mb_s': _rate(current['disk_write'], prior['disk_write'] if prior else None, elapsed or 0),
            'network_recv_mb_s': _rate(current['net_recv'], prior['net_recv'] if prior else None, elapsed or 0),
            'network_send_mb_s': _rate(current['net_sent'], prior['net_sent'] if prior else None, elapsed or 0),
        }
        # NVIDIA telemetry is cached (normally up to 5 seconds) by gpu_v10.
        # Unsupported GPUs remain missing data, not zero.
        gpu = gpu_snapshot()
        row['gpu_percent'] = gpu.get('gpu_util_percent') if gpu.get('available') else None
        row['gpu_vram_used_mb'] = gpu.get('vram_used_mb') if gpu.get('available') else None
        with self._mutex:
            self._prev = current
            self._last_error = None
            self._history.append(row)
        return dict(row)

    def snapshot(self, with_history=False):
        with self._mutex:
            items = list(self._history)
            return {
                'ready': bool(items),
                'sample_interval_sec': self.seconds,
                'logical_cpus': self._cores,
                'pid': self._process.pid,
                'latest': dict(items[-1]) if items else None,
                'samples': [dict(row) for row in items] if with_history else [],
                'error': self._last_error,
            }
