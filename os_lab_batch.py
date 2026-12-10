"""Real, sequential A/B experiment orchestration on top of ExperimentController.

Each leg performs a NEW AI inference; previously measured values are never copied.
A batch is persisted in the existing OS Lab SQLite database for reload/history.
The active process owns its future-work input paths in memory only. Restarting the
server marks unfinished batches as interrupted (no silent automatic replays).
"""
from __future__ import annotations

import json
import logging
import statistics
import threading
import uuid
from copy import deepcopy

from os_lab import connect, get_run, utc_now


VALID_STUDIES = ('workers', 'engines', 'inputs')


def build_plan(study, inputs, repeats=1):
    """Return a fixed A/B plan using *already verified* video input dictionaries.

    For study='inputs', inputs MUST be [short, long] with positive durations.
    Alternating the execution order on subsequent repetitions reduces order bias.
    """
    if study not in VALID_STUDIES:
        raise ValueError('Mục tiêu thí nghiệm không hợp lệ.')
    if type(repeats) is not int or repeats not in (1, 3):
        raise ValueError('Số lượt lặp chỉ hỗ trợ 1 hoặc 3.')
    if not isinstance(inputs, list) or not inputs or len(inputs) > 6:
        raise ValueError('Hãy chọn tối đa 6 video hợp lệ.')
    keys = [i['session_id'] for i in inputs]
    if len(set(keys)) != len(keys):
        raise ValueError('Không thể chọn trùng video.')

    if study == 'workers':
        if len(inputs) < 2:
            raise ValueError('Thử nghiệm worker cần ít nhất 2 video khác nhau.')
        variants = {'A': ('gemini', 1, inputs), 'B': ('gemini', 2, inputs)}
    elif study == 'engines':
        if len(inputs) != 1:
            raise ValueError('Thử nghiệm Gemini/Ollama cần chính xác 1 video chung.')
        variants = {'A': ('gemini', 1, inputs), 'B': ('ollama', 1, inputs)}
    else:
        if len(inputs) != 2:
            raise ValueError('Thử nghiệm thời lượng cần hai video khác nhau.')
        a, b = inputs
        if float(a['duration']) <= 0 or float(b['duration']) <= float(a['duration']):
            raise ValueError('Hãy chọn video A ngắn hơn video B và có thời lượng hợp lệ.')
        variants = {'A': ('ollama', 1, [a]), 'B': ('ollama', 1, [b])}
    plan = []
    for round_no in range(1, repeats + 1):
        for label in (('A', 'B') if round_no % 2 else ('B', 'A')):
            provider, workers, chosen = variants[label]
            plan.append({'label': label, 'round': round_no,
                         'provider': provider, 'workers': workers, 'policy': 'fifo',
                         'inputs': [dict(i) for i in chosen]})
    return plan


def _public_plan(plan):
    """NEVER persist or expose the filesystem path of an uploaded video."""
    return [{key: leg[key] for key in ('label', 'round', 'provider', 'workers', 'policy')}
            | {'session_ids': [i['session_id'] for i in leg['inputs']]}
            for leg in plan]


class ExperimentBatchController:
    def __init__(self, controller):
        self.controller = controller
        self._lock = threading.RLock()
        self._active_id = None
        self._stop = False

    def init_db(self):
        with connect() as db:
            db.execute('''CREATE TABLE IF NOT EXISTS os_batches (
                id TEXT PRIMARY KEY, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
                status TEXT NOT NULL, study TEXT NOT NULL, repeats INTEGER NOT NULL,
                plan_json TEXT NOT NULL, completed_json TEXT NOT NULL, error TEXT)''')
            db.execute('CREATE INDEX IF NOT EXISTS os_batches_created_idx ON os_batches(created_at DESC)')
            db.execute("UPDATE os_batches SET status='interrupted', updated_at=?, error='Máy chủ đã khởi động lại; các lượt chưa chạy không được tự chạy lại.' WHERE status IN ('running','stopping')", (utc_now(),))

    def busy(self):
        with self._lock:
            return self._active_id is not None

    def reserved_session_ids(self):
        with self._lock:
            if self._active_id is None:
                return set()
            result = self.get(self._active_id)
            return {sid for leg in result['plan'] for sid in leg['session_ids']} if result else set()

    def start(self, study, plan, repeats=1):
        """Caller must hold the application's global admission lock."""
        if not plan or len(plan) != repeats * 2 or repeats not in (1, 3):
            raise ValueError('Kế hoạch thí nghiệm A/B không hợp lệ.')
        with self._lock:
            if self._active_id is not None or self.controller.status()['active_run_id']:
                raise ValueError('Có thí nghiệm khác đang chạy. Hãy hoàn thành trước.')
            batch_id = uuid.uuid4().hex
            now = utc_now()
            with connect() as db:
                db.execute('INSERT INTO os_batches VALUES (?,?,?,?,?,?,?,?,?)',
                           (batch_id, now, now, 'running', study, repeats,
                            json.dumps(_public_plan(plan), ensure_ascii=False), '[]', None))
            self._active_id = batch_id
            self._stop = False
            work = threading.Thread(target=self._execute, args=(batch_id, deepcopy(plan)), daemon=True,
                                    name='behaviorvision-os-lab-batch')
            try:
                work.start()
            except Exception:
                self._finish(batch_id, 'failed', 'Không thể khởi động tác vụ nền.')
                raise
            return batch_id

    def _save(self, batch_id, **fields):
        allowed = {'status', 'completed_json', 'error'}
        if not fields or not set(fields) <= allowed:
            raise ValueError('Invalid batch field.')
        cols = ', '.join(f'{k}=?' for k in fields)
        with connect() as db:
            db.execute(f'UPDATE os_batches SET {cols}, updated_at=? WHERE id=?',
                       (*fields.values(), utc_now(), batch_id))

    def _finish(self, batch_id, status, error=None):
        with self._lock:
            self._save(batch_id, status=status, error=error)
            if self._active_id == batch_id:
                self._active_id = None
                self._stop = False

    def cancel(self):
        """Stop after the active leg; do not cancel a running AI inference."""
        with self._lock:
            if self._active_id is None:
                raise ValueError('Không có thí nghiệm A/B đang chạy.')
            self._stop = True
            self._save(self._active_id, status='stopping')

    def _execute(self, batch_id, plan):
        entries = []
        try:
            for index, leg in enumerate(plan):
                with self._lock:
                    if self._stop:
                        self._finish(batch_id, 'cancelled', 'Đã dừng sau lượt thực hiện hiện tại.')
                        return
                run_id = self.controller.start(inputs=leg['inputs'], provider=leg['provider'],
                                               policy=leg['policy'], workers=leg['workers'])
                entry = {'label': leg['label'], 'round': leg['round'], 'run_id': run_id}
                entries.append(entry)
                self._save(batch_id, completed_json=json.dumps(entries))
                # The underlying ExperimentController is the single source of truth.
                # Wait through SQLite status; the existing controller records errors itself.
                while True:
                    run = get_run(run_id)
                    if run and run['status'] != 'running' and self.controller.status()['active_run_id'] is None:
                        break
                    threading.Event().wait(0.35)
                if not run or run['status'] != 'completed' or run['stats']['jobs_failed'] > 0:
                    self._finish(batch_id, 'failed', f'Lượt {leg["label"]} lần {leg["round"]} không hoàn thành. Kiểm tra nhật ký và kết quả từng lượt.')
                    return
            self._finish(batch_id, 'completed')
        except Exception:
            logging.exception('OS A/B batch failed: %s', batch_id)
            self._finish(batch_id, 'failed', 'Không thể chạy tiếp A/B. Xem Terminal để tìm nguyên nhân.')

    def get(self, batch_id):
        if not isinstance(batch_id, str) or len(batch_id) != 32 or any(c not in '0123456789abcdef' for c in batch_id):
            return None
        with connect() as db:
            row = db.execute('SELECT * FROM os_batches WHERE id=?', (batch_id,)).fetchone()
            if not row:
                return None
            item = dict(row)
        item['plan'] = json.loads(item.pop('plan_json'))
        item['completed'] = json.loads(item.pop('completed_json'))
        # Return real measurements, never forecasts or synthetic values.
        result = []
        for leg in item['completed']:
            run = get_run(leg['run_id'])
            result.append({**leg, 'run': run})
        item['results'] = result
        item['total_legs'] = len(item['plan'])
        item['finished_legs'] = sum(e['run'] is not None and e['run']['status'] != 'running' for e in result)
        return item

    def latest(self):
        with connect() as db:
            row = db.execute('SELECT id FROM os_batches ORDER BY created_at DESC LIMIT 1').fetchone()
        return self.get(row['id']) if row else None
