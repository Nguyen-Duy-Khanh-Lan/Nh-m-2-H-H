"""Optional *application-level* workload controller for BehaviorVision V11.

No OS kernel scheduling, process priority, CPU affinity, or model settings are changed.
OFF by default. The controller never silently authorizes video transfer to Gemini.
Already running jobs are never cancelled, moved, or given a different provider.
"""
from __future__ import annotations

from collections import deque
from datetime import datetime, timezone
import threading

import psutil


class AutopilotUnavailable(ValueError):
    pass


class OSAutopilot:
    def __init__(self, scheduler, *, manual_workers=1, manual_policy='fifo', auto_max_workers=2,
                 ai_status=None, camera_active=None, running_providers=None, gpu_snapshot=None):
        self.scheduler = scheduler
        self.manual_workers = int(manual_workers)
        self.manual_policy = manual_policy
        self.auto_max_workers = max(1, min(int(auto_max_workers), scheduler.max_workers))
        self.ai_status = ai_status or (lambda: {})
        self.camera_active = camera_active or (lambda: False)
        self.running_providers = running_providers or (lambda ids: [])
        self.gpu_snapshot = gpu_snapshot or (lambda: {'available': False})
        self._lock = threading.RLock()
        self.enabled = False
        self.allow_gemini = False
        self.history = deque(maxlen=30)
        self._counter = 0
        self._stop = threading.Event()
        self._thread = None

    def _record(self, action, message, *, provider=None, policy=None, workers=None, metrics=None):
        self._counter += 1
        entry = {
            'id': self._counter,
            'at': datetime.now(timezone.utc).isoformat(timespec='seconds'),
            'action': action, 'message': message, 'provider': provider,
            'policy': policy, 'workers': workers, 'metrics': metrics or {},
        }
        self.history.appendleft(entry)
        return entry

    def snapshot(self):
        with self._lock:
            queue = self.scheduler.snapshot()
            return {
                'enabled': self.enabled,
                'allow_gemini': self.allow_gemini,
                'mode': 'auto' if self.enabled else 'manual',
                'manual': {'policy': self.manual_policy, 'workers': self.manual_workers},
                'effective': {'policy': queue['policy'], 'workers': queue['worker_limit']},
                'capacity': self.auto_max_workers,
                'last_decision': self.history[0] if self.history else None,
                'history': list(self.history),
                'note': 'Lập lịch tầng ứng dụng, không điều khiển bộ lập lịch của hệ điều hành.',
            }

    def set_mode(self, enabled, *, allow_gemini=None):
        if type(enabled) is not bool or (allow_gemini is not None and type(allow_gemini) is not bool):
            raise ValueError('enabled và allow_gemini phải là giá trị true/false.')
        with self._lock:
            previous = self.enabled
            previous_cloud = self.allow_gemini
            if allow_gemini is not None:
                self.allow_gemini = allow_gemini
            self.enabled = enabled
            if not enabled:
                # Outstanding jobs keep their original provider; changing capacity
                # never interrupts jobs that already hold worker slots.
                self.scheduler.configure(policy=self.manual_policy, worker_limit=self.manual_workers)
            elif not previous:
                self.scheduler.configure(policy='fifo', worker_limit=1)
            if previous != enabled or previous_cloud != self.allow_gemini:
                self._record('mode',
                             ('Đã bật Autopilot; Gemini ' + ('được cho phép theo tùy chọn.' if self.allow_gemini else 'không được tự động sử dụng.'))
                             if enabled else 'Đã tắt Autopilot; khôi phục lịch FIFO và giới hạn worker thủ công.')
            if enabled and (self._thread is None or not self._thread.is_alive()):
                self._thread = threading.Thread(target=self._monitor_loop, name='os-autopilot-monitor', daemon=True)
                self._thread.start()
            return self.snapshot()

    @staticmethod
    def _metric_snapshot(gpu_snapshot):
        cpu = float(psutil.cpu_percent(interval=None))
        ram = float(psutil.virtual_memory().percent)
        gpu = gpu_snapshot() or {}
        free_vram = None
        if gpu.get('available') and gpu.get('vram_total_mb') is not None and gpu.get('vram_used_mb') is not None:
            free_vram = max(0, float(gpu['vram_total_mb']) - float(gpu['vram_used_mb']))
        return {'cpu_percent': round(cpu, 1), 'ram_percent': round(ram, 1),
                'free_vram_mb': round(free_vram, 1) if free_vram is not None else None,
                'gpu_meter_available': bool(gpu.get('available'))}

    def _resources(self):
        return self._metric_snapshot(self.gpu_snapshot)

    def decide(self, *, kind='video', manual_provider='gemini', duration=None):
        """Freeze the provider for a new task; only return a cloud choice when opted in.

        Caller validates the selected provider using the existing AI router before
        the task enters the queue. This method does not perform AI inference.
        """
        with self._lock:
            if not self.enabled:
                return {'mode': 'manual', 'provider': manual_provider,
                        'policy': self.manual_policy, 'workers': self.manual_workers,
                        'reason': 'Sử dụng cấu hình thủ công; Autopilot đang tắt.',
                        'metrics': {}}
            metrics = self._resources()
            availability = self.ai_status() or {}
            local = availability.get('ollama') or {}
            remote = availability.get('gemini') or {}
            local_ready = bool(local.get('available') and local.get('installed'))
            cloud_ready = bool(self.allow_gemini and remote.get('configured') and remote.get('available', True))
            free = metrics['free_vram_mb']
            low_vram = free is not None and free < 700
            pressure = metrics['ram_percent'] >= 88 or low_vram
            if local_ready and not pressure:
                provider = 'ollama'
                reason = 'Ưu tiên Ollama cục bộ; tài nguyên quan sát chưa vượt ngưỡng bảo vệ.'
            elif cloud_ready:
                provider = 'gemini'
                reason = ('Đã cho phép Gemini API; chuyển tác vụ mới sang dịch vụ này vì ' +
                          ('máy đang chịu áp lực RAM/VRAM.' if local_ready else 'Ollama chưa sẵn sàng.'))
            elif local_ready:
                provider = 'ollama'
                reason = 'Gemini không được cho phép; giữ Ollama và chỉ dùng 1 worker suy luận.'
            else:
                raise AutopilotUnavailable('Autopilot không tìm được AI cục bộ sẵn sàng. Hãy mở Ollama và tải mô hình, hoặc chủ động bật quyền sử dụng Gemini API.')
            queue = self.scheduler.snapshot()
            camera = bool(self.camera_active())
            waiting = queue['queued']
            policy = 'sjf' if kind == 'video' and waiting >= 1 and not camera else 'fifo'
            # Local inference is deliberately conservative. The pool can only
            # scale cloud tasks when there are competing video jobs and headroom.
            workers = 1
            if (provider == 'gemini' and not camera and
                    metrics['cpu_percent'] < 65 and metrics['ram_percent'] < 78 and
                    (queue['running'] + waiting) >= 1):
                workers = min(2, self.auto_max_workers)
            if kind == 'camera':
                workers = 1
                reason += ' Camera được ưu tiên bằng cách giữ 1 worker video nền.'
            self.scheduler.configure(policy=policy, worker_limit=workers)
            suffix = ('; xếp tác vụ chờ ngắn trước (SJF, không ngắt tác vụ đang chạy)' if policy == 'sjf'
                      else '; hàng đợi FIFO')
            reason += suffix + f'; {workers} worker.'
            entry = self._record('decision', reason, provider=provider,
                                 policy=policy, workers=workers, metrics=metrics)
            return {'mode': 'auto', 'provider': provider, 'policy': policy,
                    'workers': workers, 'reason': reason, 'metrics': metrics,
                    'decision_id': entry['id']}

    def reconcile(self):
        """Observe live pressure and adapt the pool without changing task providers."""
        with self._lock:
            if not self.enabled:
                return
            queue = self.scheduler.snapshot()
            if queue['queued'] == 0 and queue['running'] == 0:
                return
            metrics = self._resources()
            camera = bool(self.camera_active())
            providers = self.running_providers(queue['running_ids'] + queue['waiting_ids'])
            all_cloud = bool(providers) and all(p == 'gemini' for p in providers)
            target = 1
            if (all_cloud and not camera and metrics['cpu_percent'] < 65
                    and metrics['ram_percent'] < 78 and
                    queue['queued'] >= 1):
                target = min(2, self.auto_max_workers)
            policy = 'sjf' if queue['queued'] >= 2 and not camera else 'fifo'
            if queue['worker_limit'] != target or queue['policy'] != policy:
                self.scheduler.configure(policy=policy, worker_limit=target)
                self._record('adjust',
                             f'Điều chỉnh hàng đợi theo số tác vụ, tải CPU/RAM và camera: {target} worker, {policy.upper()}. Tác vụ đang chạy không bị gián đoạn.',
                             policy=policy, workers=target, metrics=metrics)

    def _monitor_loop(self):
        # Monitor is dormant whenever OFF; set_mode/decide is the only entry to ON.
        while not self._stop.wait(4):
            try:
                self.reconcile()
            except Exception:
                import logging
                logging.exception('OS Autopilot monitor error')

    def shutdown(self):
        self._stop.set()
