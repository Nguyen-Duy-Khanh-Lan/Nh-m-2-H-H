"""OS Lab: schedule and profile ACTUAL Behavior Vision video analyses.

Experiment results never overwrite original Gemini/Ollama results or ground-truth.
Experimental priority and estimated SJF duration are application-level policies.
No OS kernel scheduler, process priority, or CPU affinity is changed.
"""
from __future__ import annotations

import logging
import json
import threading
from pathlib import Path

from os_lab import monitor
from task_queue import JobScheduler


class ExperimentController:
    def __init__(self, analyzer):
        self.analyzer=analyzer
        self._lock=threading.RLock()
        self._active=None
        self._remaining=0
        self._failed=0

    def start(self, *, inputs, provider, policy='fifo', workers=1):
        """inputs are verified {session_id,path,duration,filename} from app's SQLite.
        AI calls happen ONLY after the user explicitly submits an experiment.
        """
        if provider not in ('gemini','ollama'):
            raise ValueError('Bộ máy AI không hợp lệ.')
        if policy not in ('fifo','priority','sjf'):
            raise ValueError('Thuật toán lập lịch không hợp lệ.')
        if type(workers) is not int or not 1 <= workers <= 3:
            raise ValueError('Số worker phải từ 1 đến 3.')
        # One 4B model on 6 GB VRAM should not receive unbounded parallel loads.
        if provider=='ollama' and workers>1:
            raise ValueError('Để tránh quá tải VRAM, mỗi lần thử Ollama chỉ dùng 1 worker. Dùng Gemini hoặc benchmark OpenCV để so sánh nhiều worker.')
        if not inputs or len(inputs)>6:
            raise ValueError('Hãy chọn từ 1 đến 6 video thật đã tải lên.')
        if len({x['session_id'] for x in inputs})!=len(inputs):
            raise ValueError('Một video chỉ được chọn một lần trong một thí nghiệm.')
        with self._lock:
            if self._active is not None:
                raise ValueError('Một thí nghiệm đang chạy; hãy hoàn thành trước khi chạy thí nghiệm tiếp theo.')
            self._remaining=len(inputs)
            self._failed=0
            # Assign task metadata before workers start. Queue is staged for fair comparisons.
            scheduler=None
            def queue_status():
                snap=scheduler.snapshot() if scheduler else {}
                return {'queued':snap.get('queued'), 'running':snap.get('running')}
            run_id=monitor.start('experiment',provider,policy,workers,
                                 [x['session_id'] for x in inputs],queue_probe=queue_status)
            task_lookup={}

            def execute(task_id):
                task=task_lookup[task_id]
                monitor.begin_job(task_id)
                monitor.mark(run_id,'ai_analysis_started',provider)
                success=False;err=None
                try:
                    result=self.analyzer(task['path'],task['duration'],provider=provider)
                    if provider == 'ollama' and isinstance(result,dict):
                        diagnostics={key:result.get(key) for key in
                          ('window_count','processed_windows','input_frames',
                           'context_retries','json_retries','analysis_completeness',
                           'observation_rechecks','recovered_events')}
                        monitor.mark(run_id,'local_ai_window_summary',
                                     json.dumps(diagnostics,ensure_ascii=False))
                    success=True
                except Exception as exc:
                    # Avoid leaking credentials or full external API traces to the browser.
                    err=f'{type(exc).__name__}: phân tích thất bại; xem Terminal để biết chi tiết.'
                    logging.warning('OS Lab analysis failure for %s: %s',task['session_id'],type(exc).__name__)
                finally:
                    try:monitor.finish_job(task_id,'completed' if success else 'failed',err)
                    except Exception:logging.exception('Could not persist OS Lab job result')
                    with self._lock:
                        if not success:self._failed+=1
                        self._remaining-=1
                        if self._remaining==0:
                            status='completed' if self._failed==0 else 'completed_with_errors'
                            try:monitor.finish(run_id,status)
                            finally:
                                scheduler.shutdown()
                                self._active=None

            scheduler=JobScheduler(execute,max_workers=workers,max_queue=8,
                                   policy=policy,start_paused=True)
            self._active=run_id
            try:
                for position,input_ in enumerate(inputs):
                    # Priority is chosen independently per video; FIFO ignores it.
                    # SJF uses VIDEO DURATION, not a promise of Gemini/Ollama compute time.
                    priority=int(input_.get('priority',0))
                    task_id=monitor.add_job(run_id,input_['session_id'],input_['filename'],
                                            estimated_seconds=input_['duration'],priority=priority)
                    task_lookup[task_id]=input_
                    accepted,reason=scheduler.enqueue(task_id,priority=priority,expected_cost=input_['duration'])
                    if not accepted:raise RuntimeError(f'Không thể xếp tác vụ: {reason}')
                scheduler.start()
            except Exception:
                self._active=None
                scheduler.shutdown()
                monitor.finish(run_id,'failed','Không thể tạo hàng đợi thí nghiệm.')
                raise
            return run_id

    def status(self):
        with self._lock:
            return {'active_run_id':self._active,'remaining_jobs':self._remaining if self._active else 0}
