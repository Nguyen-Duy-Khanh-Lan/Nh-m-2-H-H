"""Auditable, REAL operating-system telemetry for actual Behavior Vision workloads.

No mock numbers. The fields explicitly identify whether data covers the whole Windows
host, this Flask process, or all local Ollama processes. GPU is whole-device data.
Sampling can miss short peaks; it is an observed sample maximum, not a true kernel peak.
"""
from __future__ import annotations

import csv
import io
import json
import logging
import os
import platform
import sqlite3
import threading
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from statistics import mean

import psutil

from gpu_v10 import snapshot as nvidia_snapshot

ROOT = Path(__file__).resolve().parent
OS_DB = Path(os.getenv('BV_OSLAB_DB', str(ROOT / 'os_lab.sqlite3')))
MAX_SAMPLES = 3600
MAX_RUNS = 100


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec='milliseconds')


@contextmanager
def connect():
    OS_DB.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(OS_DB), timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute('PRAGMA busy_timeout=15000')
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db():
    with connect() as conn:
        conn.execute('PRAGMA journal_mode=WAL')
        conn.execute('''CREATE TABLE IF NOT EXISTS os_runs (
            id TEXT PRIMARY KEY, created_at TEXT NOT NULL, finished_at TEXT,
            status TEXT NOT NULL, kind TEXT NOT NULL, provider TEXT,
            policy TEXT, worker_limit INTEGER, input_sessions TEXT NOT NULL,
            host_info TEXT NOT NULL, error TEXT)''')
        conn.execute('''CREATE TABLE IF NOT EXISTS os_jobs (
            id TEXT PRIMARY KEY, run_id TEXT NOT NULL, session_id TEXT NOT NULL,
            video_name TEXT, estimated_seconds REAL, priority INTEGER NOT NULL,
            queued_at TEXT NOT NULL, started_at TEXT, finished_at TEXT,
            waiting_sec REAL, processing_sec REAL, turnaround_sec REAL,
            status TEXT NOT NULL, error TEXT,
            FOREIGN KEY(run_id) REFERENCES os_runs(id))''')
        conn.execute('''CREATE TABLE IF NOT EXISTS os_samples (
            id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT NOT NULL,
            at_sec REAL NOT NULL, taken_at TEXT NOT NULL,
            machine_cpu_pct REAL, machine_ram_pct REAL,
            flask_cpu_pct_onecore REAL, flask_rss_mb REAL, flask_vms_mb REAL,
            flask_threads INTEGER, flask_read_bytes INTEGER, flask_write_bytes INTEGER,
            flask_user_cpu_sec REAL, flask_kernel_cpu_sec REAL,
            flask_ctx_voluntary INTEGER, flask_ctx_involuntary INTEGER,
            flask_pagefaults INTEGER,
            ollama_cpu_pct_onecore REAL, ollama_rss_mb REAL, ollama_processes INTEGER,
            gpu_pct_device REAL, vram_used_mb_device REAL, vram_total_mb_device REAL,
            disk_read_bytes_machine INTEGER, disk_write_bytes_machine INTEGER,
            net_sent_bytes_machine INTEGER, net_recv_bytes_machine INTEGER,
            queue_depth INTEGER, busy_workers INTEGER,
            recording_frames INTEGER, dropped_frames INTEGER, recording_fps_observed REAL,
            FOREIGN KEY(run_id) REFERENCES os_runs(id))''')
        conn.execute('''CREATE TABLE IF NOT EXISTS os_markers (
            id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT NOT NULL,
            at TEXT NOT NULL, phase TEXT NOT NULL, note TEXT)''')
        conn.execute('CREATE INDEX IF NOT EXISTS os_runs_created_idx ON os_runs(created_at DESC)')
        conn.execute('CREATE INDEX IF NOT EXISTS os_samples_run_idx ON os_samples(run_id,id)')
        conn.execute('CREATE INDEX IF NOT EXISTS os_jobs_run_idx ON os_jobs(run_id)')
        conn.execute("UPDATE os_runs SET status='interrupted', finished_at=?, error='Máy chủ dừng trước khi thí nghiệm hoàn thành.' WHERE status='running'", (utc_now(),))
        conn.execute("UPDATE os_jobs SET status='interrupted', finished_at=? WHERE status IN ('queued','running')",(utc_now(),))


def _cpu_seconds(proc):
    times = proc.cpu_times()
    return float(times.user) + float(times.system)


def _optional_io(proc):
    try:
        io_ = proc.io_counters()
        return int(io_.read_bytes), int(io_.write_bytes)
    except (AttributeError, OSError, psutil.Error):
        return None, None


def _optional_sys_io():
    try:
        io_ = psutil.disk_io_counters()
        return (int(io_.read_bytes), int(io_.write_bytes)) if io_ else (None,None)
    except (OSError, psutil.Error):
        return None,None


def _optional_net():
    try:
        net = psutil.net_io_counters()
        return (int(net.bytes_sent),int(net.bytes_recv)) if net else (None,None)
    except (OSError, psutil.Error):
        return None,None


def _ollama_processes():
    """All processes with an Ollama executable name, not necessarily this run's inference."""
    matches=[]
    try:
        for process in psutil.process_iter(['name']):
            try:
                name=(process.info.get('name') or '').lower()
                if 'ollama' in name:
                    matches.append(process)
            except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
                continue
    except (OSError, psutil.Error):
        pass
    return matches


def _host_details():
    return {'os':platform.platform(), 'cpu_name':platform.processor() or None,
            'cpu_logical':psutil.cpu_count(logical=True),
            'cpu_physical':psutil.cpu_count(logical=False),
            'ram_total_gb':round(psutil.virtual_memory().total/1073741824,2),
            'flask_pid':os.getpid(),
            'gpu_source':'nvidia-smi GPU toàn máy (có thể không khả dụng)',
            'sample_interval_sec':1.0}


def _fetch_run(run_id, *, samples=False):
    with connect() as conn:
        row=conn.execute('SELECT * FROM os_runs WHERE id=?',(run_id,)).fetchone()
        if not row:return None
        data=dict(row)
        data['input_sessions']=json.loads(data['input_sessions'])
        data['host_info']=json.loads(data['host_info'])
        data['jobs']=[dict(x) for x in conn.execute('SELECT * FROM os_jobs WHERE run_id=? ORDER BY queued_at,id',(run_id,))]
        data['markers']=[dict(x) for x in conn.execute('SELECT at,phase,note FROM os_markers WHERE run_id=? ORDER BY id',(run_id,))]
        summary=conn.execute('''SELECT COUNT(*) AS n, MAX(flask_rss_mb) AS flask_peak_observed,
           MAX(ollama_rss_mb) AS ollama_peak_observed, MAX(vram_used_mb_device) AS vram_peak_observed,
           AVG(machine_cpu_pct) AS cpu_system_avg, AVG(machine_ram_pct) AS ram_system_avg,
           AVG(flask_cpu_pct_onecore) AS cpu_flask_avg,
           AVG(ollama_cpu_pct_onecore) AS cpu_ollama_avg,
           MAX(gpu_pct_device) AS gpu_peak_observed
           FROM os_samples WHERE run_id=?''',(run_id,)).fetchone()
        data['stats']={k:(round(v,3) if isinstance(v,float) else v) for k,v in dict(summary).items()}
        for field,key in [('waiting_sec','mean_wait_sec'),('processing_sec','mean_processing_sec'),('turnaround_sec','mean_turnaround_sec')]:
            vals=[j[field] for j in data['jobs'] if j.get(field) is not None]
            data['stats'][key]=round(mean(vals),3) if vals else None
        data['stats']['jobs_completed']=sum(j['status']=='completed' for j in data['jobs'])
        data['stats']['jobs_failed']=sum(j['status']=='failed' for j in data['jobs'])
        if samples:
            data['samples']=[dict(r) for r in conn.execute('SELECT * FROM os_samples WHERE run_id=? ORDER BY id LIMIT ?', (run_id,MAX_SAMPLES))]
        return data


def list_runs(limit=25):
    with connect() as conn:
        ids=[r['id'] for r in conn.execute('SELECT id FROM os_runs ORDER BY created_at DESC LIMIT ?', (min(MAX_RUNS, max(1,int(limit))),))]
    return [_fetch_run(i) for i in ids]


def get_run(run_id, samples=False):
    if not isinstance(run_id,str) or len(run_id)!=32 or any(ch not in '0123456789abcdef' for ch in run_id):
        return None
    return _fetch_run(run_id, samples=samples)


def _export_safe(value):
    """Prevent spreadsheet formula injection in text coming from filenames/errors."""
    if value is None:
        return ''
    if isinstance(value, str):
        cleaned = value.lstrip(' \t\r\n')
        if cleaned.startswith(('=', '+', '-', '@')):
            return "'" + value
    return value


def export_csv(run_id):
    """Easy-to-read real measurements. All raw detail stays in os_lab.sqlite3."""
    run=get_run(run_id,samples=True)
    if run is None:return None
    out=io.StringIO()
    w=csv.writer(out)
    fields=[
        ('at_sec', 'Giây từ lúc bắt đầu'),
        ('machine_cpu_pct', 'CPU toàn máy (%)'),
        ('machine_ram_pct', 'RAM toàn máy (%)'),
        ('flask_cpu_pct_onecore', 'CPU ứng dụng Flask (% theo 1 lõi)'),
        ('flask_rss_mb', 'RAM ứng dụng Flask (MB)'),
        ('ollama_cpu_pct_onecore', 'CPU Ollama (% theo 1 lõi)'),
        ('ollama_rss_mb', 'RAM Ollama (MB)'),
        ('gpu_pct_device', 'GPU toàn máy (%)'),
        ('vram_used_mb_device', 'VRAM toàn GPU (MB)'),
        ('queue_depth', 'Số tác vụ đang chờ'),
        ('busy_workers', 'Số worker đang xử lý'),
    ]
    w.writerow([label for _,label in fields])
    for sample in run['samples']:
        # An idle background Ollama service is NOT compute/RAM consumed by Gemini.
        w.writerow([_export_safe('' if run.get('provider') != 'ollama' and key in
                                  ('ollama_cpu_pct_onecore', 'ollama_rss_mb')
                                  else sample.get(key)) for key,_ in fields])
    return out.getvalue()



def export_summary_csv(run_id):
    """One easy-to-read Vietnamese summary per REAL run; keeps raw time-series separate."""
    run = get_run(run_id, samples=False)
    if run is None:
        return None
    stats = run['stats']
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(['Thông tin', 'Giá trị đo thực tế', 'Lưu ý'])
    def number(field, digits=2):
        value = stats.get(field)
        return round(float(value), digits) if value is not None else ''
    provider = run.get('provider') or ''
    statuses = {'completed': 'Hoàn tất', 'completed_with_errors': 'Có tác vụ lỗi',
                'running': 'Đang chạy', 'failed': 'Có lỗi', 'interrupted': 'Bị gián đoạn'}
    rows = [
        ('Thời điểm bắt đầu', run.get('created_at') or '', 'Thời điểm ghi nhận của phiên (UTC)'),
        ('AI dùng để xử lý', 'Gemini' if provider == 'gemini' else 'Ollama' if provider == 'ollama' else provider, ''),
        ('Số video được đưa vào', len(run.get('jobs') or []), ''),
        ('Số worker', run.get('worker_limit') or '', 'Số tác vụ có thể được worker xử lý đồng thời'),
        ('Lập lịch tác vụ', str(run.get('policy') or '').upper(), 'Chính sách trong ứng dụng, không phải CPU Windows'),
        ('Trạng thái thí nghiệm', statuses.get(run.get('status'), run.get('status') or ''), ''),
        ('CPU toàn máy trung bình (%)', number('cpu_system_avg'), 'Bao gồm Windows và ứng dụng khác'),
        ('RAM Flask cao nhất (MB)', number('flask_peak_observed'), 'Đỉnh quan sát được trong các mẫu đo'),
        ('RAM Ollama cao nhất (MB)', number('ollama_peak_observed') if provider == 'ollama' else 'Không áp dụng',
         'Chỉ dùng để đối chiếu khi chọn Ollama; không quy RAM nền cho Gemini'),
        ('GPU toàn máy cao nhất (%)', number('gpu_peak_observed'), 'Không quy riêng cho tác vụ AI'),
        ('VRAM toàn GPU cao nhất (MB)', number('vram_peak_observed'), 'Giá trị đo toàn GPU; 0 không có nghĩa lỗi'),
        ('Thời gian chờ TB (giây)', number('mean_wait_sec', 3), 'Từ khi vào hàng đợi đến lúc worker nhận'),
        ('Thời gian xử lý TB (giây)', number('mean_processing_sec', 3), 'Thời gian trung bình của một tác vụ'),
    ]
    for label, value, note in rows:
        writer.writerow([label, _export_safe(value), note])
    return out.getvalue()


def export_jobs_csv(run_id):
    """Understandable, measured queue timings, not estimates or database IDs."""
    run=get_run(run_id)
    if run is None:return None
    out=io.StringIO()
    w=csv.writer(out)
    w.writerow(['Video','AI','Thuật toán','Số worker',
                'Trạng thái','Chờ (giây)','Xử lý (giây)','Tổng thời gian (giây)'])
    statuses={'completed':'Hoàn tất','failed':'Có lỗi','interrupted':'Bị gián đoạn',
              'queued':'Đang chờ','running':'Đang xử lý'}
    for job in run['jobs']:
        w.writerow([_export_safe(job.get('video_name') or 'Video'),
                    _export_safe(run.get('provider') or ''),
                    _export_safe((run.get('policy') or '').upper()),
                    run.get('worker_limit') or '',
                    statuses.get(job.get('status'), _export_safe(job.get('status') or '')),
                    _export_safe(job.get('waiting_sec')),
                    _export_safe(job.get('processing_sec')),
                    _export_safe(job.get('turnaround_sec'))])
    return out.getvalue()


class RealOSMonitor:
    """Background telemetry for multiple real workloads. Each run has its own sampler.
    The monitor never generates a synthetic workload or makes an AI request.
    """
    def __init__(self, interval=1.0):
        self.interval=max(0.5,float(interval))
        self._lock=threading.RLock()
        self._active={}

    def start(self, kind, provider, policy='fifo', workers=1, sessions=None, queue_probe=None,recording_probe=None):
        run_id=uuid.uuid4().hex
        with connect() as conn:
            conn.execute('''INSERT INTO os_runs(id,created_at,status,kind,provider,policy,worker_limit,input_sessions,host_info)
                VALUES(?,?,?,?,?,?,?,?,?)''',(run_id,utc_now(),'running',kind,provider,policy,int(workers),
                json.dumps(sessions or []),json.dumps(_host_details(),ensure_ascii=False)))
        stop=threading.Event()
        start=time.perf_counter()
        thread=threading.Thread(target=self._sample,args=(run_id,start,stop,queue_probe,recording_probe),daemon=True,
                                name=f'os-metrics-{run_id[:6]}')
        with self._lock:
            self._active[run_id]=(stop,thread)
        thread.start()
        self.mark(run_id,'started','Bắt đầu đo tài nguyên')
        return run_id

    def _sample(self,run_id,start,stop,queue_probe,recording_probe):
        main=psutil.Process(os.getpid())
        last_ts=time.perf_counter()
        previous={}
        try:previous[main.pid]=_cpu_seconds(main)
        except (psutil.Error, OSError):pass
        psutil.cpu_percent(interval=None)  # prime system CPU: first call may be meaningless
        count=0
        while not stop.wait(self.interval):
            try:
                ts=time.perf_counter();elapsed=max(ts-last_ts,0.001);last_ts=ts
                if count>=MAX_SAMPLES:break
                count+=1
                mem=psutil.virtual_memory()
                main_cpu=None;main_ram=None;main_vms=None;threads=None
                cpu_user=cpu_kernel=ctx_vol=ctx_invol=pagefaults=None
                try:
                    ct=main.cpu_times()
                    cpu_user=round(ct.user,4);cpu_kernel=round(ct.system,4)
                    cpu=float(ct.user)+float(ct.system)
                    before=previous.get(main.pid)
                    main_cpu=round(max(0,(cpu-before))/elapsed*100,2) if before is not None else None
                    previous[main.pid]=cpu
                    info=main.memory_info();main_ram=round(info.rss/1048576,2)
                    pagefaults=getattr(info,'num_page_faults',getattr(info,'pagefaults',None))
                    try:
                        ctx=main.num_ctx_switches()
                        ctx_vol=getattr(ctx,'voluntary',None)
                        ctx_invol=getattr(ctx,'involuntary',None)
                    except (AttributeError,psutil.Error,OSError):pass
                    main_vms=round(info.vms/1048576,2)
                    threads=main.num_threads()
                except (psutil.Error,OSError):pass
                flask_r,flask_w=_optional_io(main)
                ollama_rss=None;ollama_cpu=None
                ol=_ollama_processes()
                if ol:
                    rss_sum=0;cpu_sum=0;cpu_n=0;ram_n=0
                    for proc in ol:
                        try:
                            ct=_cpu_seconds(proc)
                            prev=previous.get(proc.pid)
                            if prev is not None:
                                cpu_sum+=max(0,ct-prev)/elapsed*100;cpu_n+=1
                            previous[proc.pid]=ct
                            rss_sum+=proc.memory_info().rss;ram_n+=1
                        except (psutil.Error,OSError):continue
                    if ram_n:ollama_rss=round(rss_sum/1048576,2)
                    if cpu_n:ollama_cpu=round(cpu_sum,2)
                # nvidia_snapshot is actually read from nvidia-smi (cache <=5sec).
                gpu=nvidia_snapshot()
                disk_read,disk_write=_optional_sys_io()
                net_sent,net_recv=_optional_net()
                queue_depth=None;busy_workers=None
                if queue_probe:
                    try:
                        state=queue_probe()
                        queue_depth=state.get('queued');busy_workers=state.get('running')
                    except Exception:pass
                recorded_frames=frames_dropped=recording_fps=None
                if recording_probe:
                    try:
                        rec=recording_probe()
                        recorded_frames=rec.get('frames_written')
                        frames_dropped=rec.get('frames_dropped')
                        recording_fps=round(recorded_frames/max(ts-start,0.001),2) if recorded_frames is not None else None
                    except Exception:pass
                with connect() as conn:
                    conn.execute('''INSERT INTO os_samples(
                     run_id,at_sec,taken_at,machine_cpu_pct,machine_ram_pct,
                     flask_cpu_pct_onecore,flask_rss_mb,flask_vms_mb,flask_threads,
                     flask_read_bytes,flask_write_bytes,
                     flask_user_cpu_sec,flask_kernel_cpu_sec,flask_ctx_voluntary,flask_ctx_involuntary,flask_pagefaults,
                     ollama_cpu_pct_onecore,ollama_rss_mb,ollama_processes,
                     gpu_pct_device,vram_used_mb_device,vram_total_mb_device,
                     disk_read_bytes_machine,disk_write_bytes_machine,
                     net_sent_bytes_machine,net_recv_bytes_machine,queue_depth,busy_workers,
                     recording_frames,dropped_frames,recording_fps_observed)
                     VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',(
                      run_id,round(ts-start,3),utc_now(),psutil.cpu_percent(interval=None),mem.percent,
                      main_cpu,main_ram,main_vms,threads,flask_r,flask_w,
                      cpu_user,cpu_kernel,ctx_vol,ctx_invol,pagefaults,
                      ollama_cpu,ollama_rss,len(ol),
                      gpu.get('gpu_util_percent') if gpu.get('available') else None,
                      gpu.get('vram_used_mb') if gpu.get('available') else None,
                      gpu.get('vram_total_mb') if gpu.get('available') else None,
                      disk_read,disk_write,net_sent,net_recv,queue_depth,busy_workers,recorded_frames,frames_dropped,recording_fps))
            except Exception:
                logging.exception('OS telemetry sample failed for run %s',run_id)
        with self._lock:
            self._active.pop(run_id,None)

    def mark(self,run_id,phase,note=None):
        # These are only application-observed events; not kernel thread transitions.
        with connect() as conn:
            conn.execute('INSERT INTO os_markers(run_id,at,phase,note) VALUES(?,?,?,?)',
                         (run_id,utc_now(),str(phase)[:80],str(note)[:280] if note else None))

    def finish(self,run_id, status='completed', error=None):
        with self._lock:
            current=self._active.get(run_id)
        if current:
            stop,thread=current
            stop.set()
            if threading.current_thread() is not thread:thread.join(timeout=2)
        try:self.mark(run_id,'finished',status)
        except Exception:logging.exception('OS Lab marker failed')
        # Never set completed for an interrupted/failed run except deliberately.
        with connect() as conn:
            conn.execute("UPDATE os_runs SET status=?, finished_at=?, error=? WHERE id=? AND status='running'",
                        (status,utc_now(),error,run_id))

    def add_job(self,run_id,session_id,name,estimated_seconds=None,priority=0,queued_at=None):
        task_id=uuid.uuid4().hex
        with connect() as conn:
            conn.execute('''INSERT INTO os_jobs(id,run_id,session_id,video_name,estimated_seconds,priority,queued_at,status)
                        VALUES(?,?,?,?,?,?,?,?)''',(
                task_id,run_id,session_id,name,estimated_seconds,int(priority),queued_at or utc_now(),'queued'))
        self.mark(run_id,'queued',f'{name}: vào hàng đợi')
        return task_id

    def begin_job(self,task_id):
        with connect() as conn:
            row=conn.execute('SELECT queued_at,run_id FROM os_jobs WHERE id=?',(task_id,)).fetchone()
            if row is None:return
            began=utc_now()
            wait=round(max(0,(datetime.fromisoformat(began)-datetime.fromisoformat(row['queued_at'])).total_seconds()),3)
            conn.execute("UPDATE os_jobs SET status='running',started_at=?,waiting_sec=? WHERE id=?",
                         (began,wait,task_id))
        self.mark(row['run_id'],'worker_started','Worker bắt đầu xử lý tác vụ')

    def finish_job(self,task_id,status,error=None):
        with connect() as conn:
            row=conn.execute('SELECT queued_at,started_at,run_id FROM os_jobs WHERE id=?',(task_id,)).fetchone()
            if row is None:return
            end=utc_now()
            def delta(start):
                return round(max(0,(datetime.fromisoformat(end)-datetime.fromisoformat(start)).total_seconds()),3) if start else None
            conn.execute('''UPDATE os_jobs SET status=?,finished_at=?,processing_sec=?,turnaround_sec=?,error=? WHERE id=?''',
                (status,end,delta(row['started_at']),delta(row['queued_at']),error,task_id))
        self.mark(row['run_id'],'job_'+status,'Tác vụ hoàn thành' if status=='completed' else 'Tác vụ gặp lỗi')


monitor=RealOSMonitor()
