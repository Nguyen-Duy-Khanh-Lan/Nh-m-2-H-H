"""Behavior Vision V10.0 | explicit per-task dual Gemini/Ollama video intelligence."""
from __future__ import annotations
import csv
import io
import json
import logging
import os
import re
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv
BASE=Path(__file__).resolve().parent
load_dotenv(BASE/'.env',override=True)

import cv2
import psutil
from flask import Flask, Response, abort, jsonify, render_template, request, send_file, send_from_directory
from werkzeug.utils import secure_filename

from camera_service import camera
from data_store import DB_PATH, init_db, put_session, update_session, get_session, list_sessions, delete_session, mutate_analysis, now, save_ground_truth, get_ground_truth, list_ground_truth_ids
from video_service import probe_video
from review_service import review_overview
from task_queue import JobScheduler
from gemini_engine import provider_gate, AIError
from ai_router import analyze_video, analyze_camera, ask_grounded, valid_provider, check as ai_check, status as ai_status, model as ai_model
from live_recording import LiveRecorder
from event_review import analyze_event_again
from analytics_v94 import overview as analytics_overview, merge_live_events
from evaluation_v95 import normalize_ground_truth, evaluate, summarize_evaluations, LabelValidationError
from performance_v96 import perf_now, seconds_between, build_overview, csv_rows
from gpu_v10 import snapshot as gpu_snapshot
from system_telemetry import LiveTelemetry
from video_metric_history import run_ids_by_session, brief_for_video, history_detail
from os_lab import init_db as os_init_db, monitor as os_monitor, list_runs as os_list_runs, get_run as os_get_run, export_csv as os_export_csv, export_summary_csv as os_export_summary_csv, export_jobs_csv as os_export_jobs_csv
from os_lab_controller import ExperimentController
from os_lab_batch import ExperimentBatchController, build_plan
from os_autopilot import OSAutopilot, AutopilotUnavailable
from instance_guard import claim_instance, AlreadyRunningError

# Must be claimed BEFORE init_db(), which recovers interrupted sessions. A second
# local process must never reset an active first process's session statuses.
try:
    INSTANCE_LOCK = claim_instance(BASE)
except AlreadyRunningError as exc:
    raise SystemExit(str(exc)) from exc

UPLOADS=BASE/'uploads'; UPLOADS.mkdir(exist_ok=True)
MAX_UPLOAD_MB=max(1,min(500,int(os.getenv('MAX_UPLOAD_MB','100'))))
MAX_VIDEO_DURATION_SEC=max(5,int(os.getenv('MAX_VIDEO_DURATION_SEC','300')))
ALLOWED_EXT={'mp4','mov','avi','mkv','webm','m4v'}
UUID_RE=re.compile(r'^[a-f0-9]{32}$')
app=Flask(__name__)
app.config['MAX_CONTENT_LENGTH']=MAX_UPLOAD_MB*1024*1024
app.json.ensure_ascii=False
@app.before_request
def _validate_api_request():
    """Reject cross-site mutations and malformed JSON without affecting local UI.

    This is a local, single-user application, not an authentication solution for
    running the server on a public network.
    """
    if request.method not in ('POST', 'PUT', 'PATCH', 'DELETE') or not request.path.startswith('/api/'):
        return None
    origin = request.headers.get('Origin')
    if origin and origin.rstrip('/') != request.host_url.rstrip('/'):
        return jsonify({'ok': False, 'error': 'Yêu cầu từ trang khác đã bị từ chối để bảo vệ camera, AI và dữ liệu.'}), 403
    if request.is_json and not isinstance(request.get_json(silent=True), dict):
        return jsonify({'ok': False, 'error': 'Dữ liệu JSON phải là một đối tượng hợp lệ.'}), 400
    return None

init_db()
os_init_db()
APP_START=time.monotonic()
live_telemetry=LiveTelemetry()
logging.basicConfig(level=logging.INFO,format='%(asctime)s %(levelname)s %(message)s')
lock=threading.RLock()
live_thread=None
live_stop=threading.Event()
live_id=None
live_error=None
# V9.3: create the shared recorder before routes access recorder.snapshot().
recorder=LiveRecorder(camera, fps=int(os.getenv("CAMERA_FPS", "12")))
lab_controller=ExperimentController(analyze_video)
batch_controller=ExperimentBatchController(lab_controller)
batch_controller.init_db()
camera_os_run=None


def _os_safe(fn,*args,**kwargs):
    """OS telemetry is best effort and must never stop a working AI session."""
    try:return fn(*args,**kwargs)
    except Exception:
        logging.exception('Could not persist OS telemetry')
        return None


_OLD_EXPRESSION_KEYS = frozenset({
    'expression_code','expression_label','expression_reason','visible_expression',
    'expression_labels','expression_stats','unclassified_expression_count',
    'fixed_expression_labels','fixed_expression_counts',
})

def _behavior_only(data):
    """Read-only public projection; old SQLite analysis is never rewritten."""
    if isinstance(data, dict):
        return {k:_behavior_only(v) for k,v in data.items() if k not in _OLD_EXPRESSION_KEYS}
    if isinstance(data, list):
        return [_behavior_only(v) for v in data]
    return data

def session_brief(s):
    if not s:return None
    r={k:v for k,v in s.items() if k!='analysis'}
    a=s.get('analysis') or {}
    r.update({'event_count':a.get('event_count',0),'review_count':a.get('review_count',0),
              'summary':a.get('summary',''),'analysis_completeness':a.get('analysis_completeness'),
              'ai_provider':s.get('ai_provider') or a.get('provider') or 'gemini'})
    return _behavior_only(r)

def _id_or_404(sid):
    if not UUID_RE.fullmatch(sid):abort(404)
    s=get_session(sid)
    if s is None:abort(404)
    return s

def _run_video_job(sid):
    s=get_session(sid)
    if not s:return
    path=UPLOADS/(s.get('stored_filename') or '')
    if not path.is_file():
        update_session(sid,status='failed',error='Video không còn tồn tại.',error_code='file')
        return
    started=perf_now()
    update_session(sid,status='analyzing',started_at=started,
                   queue_wait_sec=seconds_between(s.get('queued_at'),started),
                   error=None,error_code=None)
    os_run=_os_safe(os_monitor.start,'analysis',s.get('ai_provider') or 'gemini',
                     s.get('dispatch_policy') or 'fifo',s.get('dispatch_workers') or scheduler.snapshot()['worker_limit'],[sid],queue_probe=lambda:scheduler.snapshot())
    if os_run and s.get('dispatch_mode') == 'auto':
        _os_safe(os_monitor.mark,os_run,'os_autopilot_decision',s.get('dispatch_reason') or '')
    os_job=(_os_safe(os_monitor.add_job,os_run,sid,s.get('filename') or 'video',
                      s.get('duration'),0,queued_at=s.get('queued_at')) if os_run else None)
    if os_job:_os_safe(os_monitor.begin_job,os_job)
    if os_run:_os_safe(os_monitor.mark,os_run,'ai_analysis_started',s.get('ai_provider') or 'gemini')
    start=time.monotonic(); proc=psutil.Process()
    os_success=False
    cpu_before=sum(proc.cpu_times()[:2]); mem=proc.memory_info().rss
    try:
        result=(analyze_video(path,s.get('duration') or 0) if (s.get('ai_provider') or 'gemini')=='gemini' else
                analyze_video(path,s.get('duration') or 0,provider='ollama'))
        update_session(sid,status='completed',analysis=result,completed_at=now())
        if os_run and result.get('provider') == 'ollama':
            diagnostics={key:result.get(key) for key in
                         ('window_count','processed_windows','input_frames',
                          'context_retries','json_retries','analysis_completeness',
                          'observation_rechecks','recovered_events')}
            _os_safe(os_monitor.mark,os_run,'local_ai_window_summary',
                     json.dumps(diagnostics,ensure_ascii=False))
        os_success=True
        if os_run:_os_safe(os_monitor.mark,os_run,'analysis_saved',None)
    except AIError as exc:
        update_session(sid,status='failed',error=str(exc),error_code=exc.code,completed_at=now())
    except Exception:
        logging.exception('Video job %s',sid)
        update_session(sid,status='failed',error='Phân tích video không thành công; kiểm tra log máy chủ.',error_code='internal',completed_at=now())
    finally:
        elapsed=round(time.monotonic()-start,3)
        cpu_after=sum(proc.cpu_times()[:2]); peak=max(mem,proc.memory_info().rss)
        update_session(sid,elapsed_sec=elapsed,cpu_sec=round(cpu_after-cpu_before,3),rss_peak_mb=round(peak/1024**2,2),request_count=1)
        if os_job:_os_safe(os_monitor.finish_job,os_job,'completed' if os_success else 'failed')
        if os_run:_os_safe(os_monitor.finish,os_run,'completed' if os_success else 'completed_with_errors')

# One pool: keep the original manual parallelism while OFF. Autopilot only
# changes application-level dispatch for subsequent video tasks.
MANUAL_VIDEO_WORKERS=max(1,min(4,int(os.getenv('MAX_VIDEO_WORKERS','1'))))
AUTO_VIDEO_WORKERS=max(1,min(3,int(os.getenv('AUTOPILOT_MAX_WORKERS','2'))))
scheduler=JobScheduler(_run_video_job,
                       max_workers=max(MANUAL_VIDEO_WORKERS,AUTO_VIDEO_WORKERS),
                       max_queue=int(os.getenv('MAX_VIDEO_QUEUE','12')))
scheduler.configure(policy='fifo',worker_limit=MANUAL_VIDEO_WORKERS)


def _current_video_providers(ids):
    return [(get_session(sid) or {}).get('ai_provider','gemini') for sid in ids]


autopilot=OSAutopilot(
    scheduler,manual_workers=MANUAL_VIDEO_WORKERS,auto_max_workers=AUTO_VIDEO_WORKERS,
    ai_status=ai_status,
    camera_active=lambda: bool(live_id and (get_session(live_id) or {}).get('status') in ('running','paused')),
    running_providers=_current_video_providers,
    gpu_snapshot=gpu_snapshot,
)


def _live_process(sid):
    """Runs in separate worker; never blocks camera read / HTTP response thread."""
    global live_error
    delay=max(8,float(os.getenv('LIVE_ANALYSIS_INTERVAL_SEC','15')))
    # Camera sampling timestamps start at camera activation, while saved video
    # starts with this monitoring session. Rebase to the recorded clip timeline.
    first_session_t=recorder.started_at or time.monotonic()
    start_offset=first_session_t-camera.started
    while not live_stop.is_set():
        if live_stop.wait(delay): break
        s=get_session(sid)
        if not s or s['status']!='running': break
        samples=[{'jpeg':p['jpeg'],'t':round(p['t']-start_offset,2)} for p in
                 camera.samples(seconds=delay+3) if p['t']>=start_offset]
        if len(samples)<2:continue
        engine=None
        try:
            engine=valid_provider(s.get('ai_provider') or 'gemini')
            previous=(s.get('analysis') or {})
            previous_summary=previous.get('summary','') if previous.get('last_provider')==engine else None
            result=analyze_camera(samples,context_summary=previous_summary,provider=engine)
            for event in result.get('events',[]):
                event['provider']=engine
            s=get_session(sid)
            if not s or s['status']!='running':break
            # An operator may change providers while inference is in flight.
            # Do not append results from a superseded engine to the new stream.
            if (s.get('ai_provider') or 'gemini') != engine:
                continue
            from analysis_core import CATEGORIES
            from collections import Counter
            def apply_live_result(old):
                prior=merge_live_events(old.get('events') or [],result.get('events') or [])
                categories=Counter(e.get('category','unknown') for e in prior)
                old.update({'provider':engine if not old.get('provider') or old.get('provider')==engine else 'mixed',
                            'last_provider':engine,'model':ai_model(engine),
                            'providers_used':sorted(set(old.get('providers_used',[])+[engine])),
                            'summary':result.get('summary',''),'events':prior,
                            'event_count':len(prior),
                            'review_count':sum(e.get('risk_status') in ('review','priority') for e in prior),
                            'priority_count':sum(e.get('risk_status')=='priority' for e in prior),
                            'category_stats':{c:categories.get(c,0) for c in CATEGORIES},
                            'taxonomy_version':result.get('taxonomy_version'),
                            'category_labels':result.get('category_labels'),
                            'unclassified_behavior_count':categories.get('unknown',0),
                            'people_count':result.get('people_count',0),
                            'analysis_limitations':result.get('analysis_limitations','')})
            # Atomic update avoids losing operator review decisions while live inference runs.
            mutate_analysis(sid,apply_live_result)
            update_session(sid,request_count=(s.get('request_count') or 0)+1)
            if sid==live_id:
                live_error=None
        except AIError as exc:
            # A previous session finishing late must not overwrite the new
            # camera session's displayed error/status.
            if sid==live_id:
                live_error={'code':exc.code,'message':str(exc)}
            if engine=='gemini' and exc.code in ('permission','quota','configuration'):
                # Stop inference on persistent non-retryable error, preserve session history.
                update_session(sid,status='paused',error=str(exc),error_code=exc.code)
                break
        except Exception:
            logging.exception('Unexpected live analysis failure')
            if sid==live_id:
                live_error={'code':'internal','message':'Lỗi nội bộ khi phân tích camera.'}

def _set_event_analysis(sid,index,patch,provider='gemini'):
    def modify(analysis):
        events=analysis.get('events') or []
        if 0 <= index < len(events):
            events[index].setdefault('deep_analyses',{})[provider]=patch
            events[index]['deep_analysis']={**patch,'provider':provider}
    mutate_analysis(sid,modify)


def _run_deep_job(task_id):
    sid,index_text,provider=task_id.split(':',2)
    index=int(index_text)
    session=get_session(sid)
    if not session:return
    event=(session.get('analysis') or {}).get('events',[])[index]
    name=session.get('stored_filename')
    if not name or Path(name).name!=name or not name.startswith(sid+'.'):
        _set_event_analysis(sid,index,{'status':'failed','error':'Không tìm thấy video gốc.'},provider)
        return
    _set_event_analysis(sid,index,{'status':'analyzing','started_at':now()},provider)
    try:
        result=analyze_event_again(UPLOADS/name,event,provider=provider)
        _set_event_analysis(sid,index,{'status':'completed','completed_at':now(),
                                      'result':result},provider)
    except AIError as exc:
        _set_event_analysis(sid,index,{'status':'failed','completed_at':now(),
                                      'error':str(exc),'error_code':exc.code},provider)
    except Exception:
        logging.exception('Deep analysis failed %s',task_id)
        _set_event_analysis(sid,index,{'status':'failed','completed_at':now(),
                                      'error':'Không thể trích/đọc đoạn video để phân tích.'},provider)


deep_scheduler=JobScheduler(_run_deep_job,max_workers=1,max_queue=8)
deep_submit_lock=threading.RLock()

@app.post('/api/session/<sid>/event/<int:index>/deep-analyze')
def deep_analyze(sid,index):
    s=_id_or_404(sid)
    events=(s.get('analysis') or {}).get('events') or []
    if index<0 or index>=len(events):
        return jsonify({'ok':False,'error':'Sự kiện không tồn tại.'}),404
    if s['status'] not in ('completed','interrupted'):
        return jsonify({'ok':False,'error':'Hãy hoàn tất phiên trước khi phân tích sâu.'}),409
    name=s.get('stored_filename')
    if not name or not (UPLOADS/name).is_file():
        return jsonify({'ok':False,'error':'Phiên chưa có video được lưu.'}),409
    payload=request.get_json(silent=True) or {}
    try: engine=ai_check(valid_provider(payload.get('provider', 'gemini')))
    except AIError as exc:return jsonify({'ok':False,'error':str(exc)}),503
    job=f'{sid}:{index}:{engine}'
    with lock:
        if lab_controller.status()['active_run_id'] or batch_controller.busy():
            return jsonify({'ok':False,'error':'Thí nghiệm tài nguyên đang chạy; không thể phân tích sâu lúc này.'}),409
        with deep_submit_lock:
            refreshed=get_session(sid)
            latest=((refreshed or {}).get('analysis') or {}).get('events') or []
            if index>=len(latest):
                return jsonify({'ok':False,'error':'Sự kiện đã thay đổi hoặc bị xóa.'}),409
            current=(latest[index].get('deep_analyses') or {}).get(engine) or {}
            if current.get('status') in ('queued','analyzing'):
                return jsonify({'ok':False,'error':'Sự kiện này đang được phân tích sâu.'}),409
            _set_event_analysis(sid,index,{'status':'queued','queued_at':now()},engine)
            accepted,reason=deep_scheduler.enqueue(job)
            if not accepted:
                _set_event_analysis(sid,index,{'status':'failed','error':'Hàng đợi đầy, vui lòng thử lại.'},engine)
                return jsonify({'ok':False,'error':'Hàng đợi phân tích sâu đã đầy.',
                                'reason':reason}),429
    return jsonify({'ok':True,'status':'queued','task_id':job,'provider':engine}),202


@app.get('/api/ai/providers')
def ai_providers():
    return jsonify({'ok':True,'providers':ai_status()})

@app.get('/')
def camera_page():return render_template('camera.html',active='camera',title='Camera AI')
@app.get('/analyze')
def analyze_page():return render_template('analyze.html',active='analyze',title='Phân tích video')
@app.get('/history')
def history_page():return render_template('history.html',active='history',title='Lịch sử & Báo cáo')
@app.get('/dashboard')
def system_page():return render_template('dashboard.html',active='dashboard',title='Hệ thống')

@app.get('/os-lab')
def os_lab_page():return render_template('os_lab.html',active='oslab',title='OS Experiment Lab')

@app.post('/api/camera/start')
def camera_start():
    with lock:
        if lab_controller.status()['active_run_id'] or batch_controller.busy():
            return jsonify({'ok':False,'error':'Thí nghiệm tài nguyên đang chạy. Hãy hoàn tất trước khi bật camera.'}),409
        ok=camera.start()
    return jsonify({'ok':ok,**camera.status()}),200 if ok else 503
@app.post('/api/camera/stop')
def camera_stop():
    if live_id and (get_session(live_id) or {}).get('status') in ('running','paused'):
        return jsonify({'ok':False,'error':'Dừng phiên giám sát trước khi tắt camera.'}),409
    camera.stop()
    return jsonify({'ok':True,**camera.status()})
@app.get('/api/camera/status')
def camera_status():return jsonify({'ok':True,**camera.status()})
@app.get('/video_feed')
def camera_stream():
    if not camera.running:abort(404)
    return Response(camera.jpeg_stream(),mimetype='multipart/x-mixed-replace; boundary=frame')

@app.post('/api/live/start')
def live_start():
    global live_id,live_thread,live_error,camera_os_run
    with lock:
        if lab_controller.status()['active_run_id'] or batch_controller.busy():
            return jsonify({'ok':False,'error':'Thí nghiệm tài nguyên đang chạy. Hãy hoàn tất thí nghiệm trước khi mở phiên giám sát.'}),409
        if live_id and (get_session(live_id) or {}).get('status') in ('running','paused'):
            return jsonify({'ok':False,'error':'Hãy dừng phiên trước khi bắt đầu phiên khác.'}),409
        if not camera.running or not camera.status()['frame_available']:
            return jsonify({'ok':False,'error':'Hãy bật camera và chờ khung hình đầu tiên hiển thị.'}),409
        # Recording is independent of Gemini quota / permissions.
        sid=uuid.uuid4().hex
        requested=(request.get_json(silent=True) or {}).get('provider','gemini')
        try:
            choice=autopilot.decide(kind='camera',manual_provider=valid_provider(requested))
            engine=choice['provider']
            if choice['mode']=='auto':engine=ai_check(engine)
        except (AIError,AutopilotUnavailable) as exc:
            return jsonify({'ok':False,'error':str(exc)}),503
        put_session(id=sid,kind='camera',status='running',filename='Phiên Camera AI',started_at=now(),
                    ai_provider=engine,dispatch_mode=choice['mode'],dispatch_reason=choice['reason'],
                    dispatch_policy=choice['policy'],dispatch_workers=choice['workers'])
        camera_os_run=_os_safe(os_monitor.start,'camera',engine,'live',1,[sid],recording_probe=lambda:recorder.snapshot())
        if camera_os_run:
            camera_job=_os_safe(os_monitor.add_job,camera_os_run,sid,'Camera recording',None,0)
            if camera_job:_os_safe(os_monitor.begin_job,camera_job)
            # Keep the camera job key until stop without changing session DB.
            camera_os_run=(camera_os_run,camera_job)
            _os_safe(os_monitor.mark,camera_os_run[0],'camera_recorder_start_requested',None)
        try:recorder.start(sid,UPLOADS)
        except Exception as exc:
            if camera_os_run:
                run_id,task_id=camera_os_run
                if task_id:_os_safe(os_monitor.finish_job,task_id,'failed')
                _os_safe(os_monitor.finish,run_id,'failed','Không bắt đầu ghi hình.')
                camera_os_run=None
            delete_session(sid)
            return jsonify({'ok':False,'error':f'Không bắt đầu ghi hình: {exc}'}),500
        if camera_os_run:_os_safe(os_monitor.mark,camera_os_run[0],'camera_recorder_started',None)
        live_id=sid;live_error=None
        live_stop.clear()
        live_thread=threading.Thread(target=_live_process,args=(sid,),daemon=True,name='live-ai-worker')
        live_thread.start()
        if engine=='gemini' and not os.getenv('GEMINI_API_KEY','').strip():
            live_error={'code':'configuration','message':'Chưa cấu hình Gemini. Video vẫn đang được ghi; có thể chọn Local AI.'}
    return jsonify({'ok':True,'session':session_brief(get_session(sid)),'autopilot':choice})

@app.post('/api/live/provider')
def change_live_provider():
    global live_thread, live_error
    with lock:
        if autopilot.snapshot()['enabled']:
            return jsonify({'ok':False,'error':'OS Autopilot đang bật. Hãy tắt để đổi AI camera thủ công.'}),409
        sid=live_id
        row=get_session(sid) if sid else None
        if not row or row['status'] not in ('running','paused'):
            return jsonify({'ok':False,'error':'Không có phiên Camera đang chạy.'}),409
        try:engine=ai_check(valid_provider((request.get_json(silent=True) or {}).get('provider')))
        except AIError as exc:return jsonify({'ok':False,'error':str(exc)}),503
        update_session(sid,ai_provider=engine,status='running',error=None,error_code=None)
        live_error=None
        if not live_thread or not live_thread.is_alive():
            live_thread=threading.Thread(target=_live_process,args=(sid,),daemon=True,name='live-ai-worker')
            live_thread.start()
        return jsonify({'ok':True,'provider':engine,'note':'Áp dụng cho cửa sổ phân tích Camera tiếp theo.'})

@app.post('/api/live/stop')
def live_stop_api():
    global live_id,camera_os_run
    with lock:
        sid=live_id
        if not sid:return jsonify({'ok':False,'error':'Chưa có phiên.'}),409
        live_stop.set()
        if camera_os_run:
            _os_safe(os_monitor.mark,camera_os_run[0] if isinstance(camera_os_run,tuple) else camera_os_run,'camera_stop_requested',None)
        # The encoder is independent of the Gemini worker. Flush all queued frames
        # and close the MP4 container before exposing it to history/download.
        recording=recorder.stop()
        fields={'status':'completed','completed_at':now()}
        if recording['ok']:
            fields.update(stored_filename=recording['filename'],duration=recording['duration'],
                          size_bytes=recording['size_bytes'],fps=recording['fps'],
                          recorded_frames=recorder.snapshot()['frames_written'],
                          dropped_frames=recording.get('dropped_frames',0))
        else:
            fields.update(error=f"Không lưu được video: {recording['error']}",error_code='recording')
        update_session(sid,**fields)
        if camera_os_run:
            run_id,task_id=camera_os_run if isinstance(camera_os_run,tuple) else (camera_os_run,None)
            if task_id:_os_safe(os_monitor.finish_job,task_id,'completed' if recording['ok'] else 'failed')
            _os_safe(os_monitor.finish,run_id,'completed' if recording['ok'] else 'completed_with_errors')
            camera_os_run=None
        live_id=None
    return jsonify({'ok':True,'session':session_brief(get_session(sid)),'recording':recording})

@app.get('/api/live/status')
def live_status():
    sid=live_id
    return jsonify({'ok':True,'camera':camera.status(),
                    'session':get_session(sid) if sid else None,'last_error':live_error,
                    'provider':provider_gate.snapshot(),'ai':ai_status(),'recording':recorder.snapshot()})

@app.post('/api/video/upload')
def upload_video():
    f=request.files.get('video')
    if not f or not f.filename:return jsonify({'ok':False,'error':'Chưa chọn video.'}),400
    ext=Path(f.filename).suffix.lower().lstrip('.')
    if ext not in ALLOWED_EXT:return jsonify({'ok':False,'error':'Định dạng video không được hỗ trợ.'}),400
    sid=uuid.uuid4().hex
    safe=secure_filename(f.filename) or f'video.{ext}'
    stored=f'{sid}.{ext}'
    path=UPLOADS/stored
    try:
        # Disk/permission errors must return JSON instead of an uncaught 500.
        f.save(str(path))
        if path.stat().st_size>MAX_UPLOAD_MB*1024**2:raise ValueError('Video quá dung lượng cho phép.')
        meta=probe_video(str(path))
        if meta['duration']<=0:raise ValueError('Không đọc được thời lượng video.')
        if meta['duration']>MAX_VIDEO_DURATION_SEC:
            raise ValueError(f'Video tối đa {MAX_VIDEO_DURATION_SEC} giây.')
        put_session(id=sid,kind='video',status='uploaded',filename=safe,stored_filename=stored,
                    duration=meta['duration'],size_bytes=meta['size_bytes'],fps=meta['fps'])
        return jsonify({'ok':True,'session':session_brief(get_session(sid))})
    except ValueError as exc:
        path.unlink(missing_ok=True)
        return jsonify({'ok':False,'error':str(exc)}),400
    except Exception:
        path.unlink(missing_ok=True)
        logging.exception('Failed to process upload')
        return jsonify({'ok':False,'error':'Không thể xử lý video tải lên.'}),400

@app.post('/api/video/analyze/<sid>')
def submit_job(sid):
    # Validate the ID before the lock, then fetch the *current* session under
    # the lock. Two browser clicks must not revert a legitimately queued job.
    _id_or_404(sid)
    try:
        requested=valid_provider((request.get_json(silent=True) or {}).get('provider','gemini'))
    except AIError as exc:
        return jsonify({'ok':False,'error':str(exc)}),400
    with lock:
        s=_id_or_404(sid)
        if s['kind']!='video':
            return jsonify({'ok':False,'error':'Không phải phiên video.'}),400
        if s['status']=='completed':
            return jsonify({'ok':True,'session':_behavior_only(s),'already_completed':True})
        if s['status'] in ('queued','analyzing'):
            return jsonify({'ok':True,'session':_behavior_only(s),'already_running':True}),202
        if lab_controller.status()['active_run_id'] or batch_controller.busy():
            return jsonify({'ok':False,'error':'Thí nghiệm tài nguyên đang chạy. Hãy hoàn tất trước khi phân tích video mới.'}),409
        try:
            choice=autopilot.decide(kind='video',manual_provider=requested,duration=s.get('duration'))
            engine=ai_check(choice['provider'])
            update_session(sid,status='queued',ai_provider=engine,queued_at=perf_now(),queue_wait_sec=None,
                           elapsed_sec=None,cpu_sec=None,rss_peak_mb=None,error=None,error_code=None,
                           dispatch_mode=choice['mode'],dispatch_reason=choice['reason'],
                           dispatch_policy=choice['policy'],dispatch_workers=choice['workers'])
            accepted,reason=scheduler.enqueue(sid,expected_cost=s.get('duration') or None)
            if not accepted:
                # Restore the original metadata if admission is rejected.
                update_session(sid,status=s['status'],ai_provider=s.get('ai_provider'),
                               queued_at=s.get('queued_at'),queue_wait_sec=s.get('queue_wait_sec'),
                               elapsed_sec=s.get('elapsed_sec'),cpu_sec=s.get('cpu_sec'),
                               rss_peak_mb=s.get('rss_peak_mb'),error=s.get('error'),
                               error_code=s.get('error_code'),dispatch_mode=s.get('dispatch_mode'),
                               dispatch_reason=s.get('dispatch_reason'),dispatch_policy=s.get('dispatch_policy'),
                               dispatch_workers=s.get('dispatch_workers'))
                return jsonify({'ok':False,'error':'Hàng đợi đầy hoặc tác vụ đã tồn tại.','reason':reason}),429
        except (AIError,AutopilotUnavailable) as exc:
            return jsonify({'ok':False,'error':str(exc)}),503
        return jsonify({'ok':True,'session':session_brief(get_session(sid)),'provider':engine,
                        'autopilot':choice,'queue':scheduler.snapshot()}),202

def _set_comparison(sid,provider,patch):
    def apply(analysis):
        analysis.setdefault('comparisons',{})[provider]=patch
    mutate_analysis(sid,apply)


def _run_comparison(task):
    sid,provider=task.split(':',1)
    s=get_session(sid)
    if not s:return
    name=s.get('stored_filename')
    if not name or Path(name).name!=name or not name.startswith(sid+'.'):
        _set_comparison(sid,provider,{'status':'failed','error':'Video gốc không còn.'});return
    _set_comparison(sid,provider,{'status':'analyzing','started_at':now()})
    start=time.monotonic()
    try:
        analysis=analyze_video(UPLOADS/name,s.get('duration') or 0,provider=provider)
        _set_comparison(sid,provider,{'status':'completed','completed_at':now(),
                         'elapsed_sec':round(time.monotonic()-start,2),'analysis':analysis})
    except AIError as exc:
        _set_comparison(sid,provider,{'status':'failed','completed_at':now(),'error':str(exc)})
    except Exception:
        logging.exception('Comparison %s',task)
        _set_comparison(sid,provider,{'status':'failed','completed_at':now(),'error':'Phân tích đối chiếu thất bại.'})

comparison_scheduler=JobScheduler(_run_comparison,max_workers=1,max_queue=5)

@app.post('/api/session/<sid>/compare')
def compare_session(sid):
    s=_id_or_404(sid)
    if s['kind']!='video' or s['status']!='completed' or not s.get('analysis'):
        return jsonify({'ok':False,'error':'Chỉ đối chiếu video upload đã phân tích xong.'}),409
    try:engine=valid_provider((request.get_json(silent=True) or {}).get('provider'))
    except AIError as exc:return jsonify({'ok':False,'error':str(exc)}),400
    original=(s.get('analysis') or {}).get('provider') or s.get('ai_provider') or 'gemini'
    if engine==original:return jsonify({'ok':False,'error':'Hãy chọn AI còn lại để so sánh.'}),400
    try:ai_check(engine)
    except AIError as exc:return jsonify({'ok':False,'error':str(exc)}),503
    with lock:
        if lab_controller.status()['active_run_id'] or batch_controller.busy():
            return jsonify({'ok':False,'error':'Thí nghiệm tài nguyên đang chạy; không thể phân tích đối chiếu lúc này.'}),409
        latest=get_session(sid)
        if not latest or latest['status']!='completed':
            return jsonify({'ok':False,'error':'Phiên đã thay đổi; hãy tải lại lịch sử.'}),409
        previous=((latest.get('analysis') or {}).get('comparisons') or {}).get(engine,{})
        if previous.get('status') in ('queued','analyzing'):
            return jsonify({'ok':True,'already_running':True}),202
        _set_comparison(sid,engine,{'status':'queued','queued_at':now()})
        accepted,why=comparison_scheduler.enqueue(f'{sid}:{engine}')
        if not accepted:
            _set_comparison(sid,engine,{'status':'failed','error':'Hàng đợi so sánh đầy.'})
            return jsonify({'ok':False,'error':'Hàng đợi đối chiếu đã đầy.'}),429
    return jsonify({'ok':True,'status':'queued','provider':engine}),202

@app.get('/api/session/<sid>/compare/metrics')
def compare_metrics(sid):
    s=_id_or_404(sid)
    truth=get_ground_truth(sid)
    base=s.get('analysis') or {}
    parts={base.get('provider') or s.get('ai_provider') or 'gemini':
           {'metrics':evaluate(base,truth),'analysis':base}}
    for name,row in (base.get('comparisons') or {}).items():
        if row.get('status')=='completed':
            parts[name]={'metrics':evaluate(row.get('analysis'),truth),'analysis':row.get('analysis')}
    return jsonify({'ok':True,'ground_truth_complete':bool(truth and truth.get('complete')), 'results':_behavior_only(parts)})

@app.get('/api/sessions')
def sessions():
    return jsonify({'ok':True,'sessions':[session_brief(s) for s in list_sessions(200)]})
@app.get('/api/session/<sid>')
def session_detail(sid):return jsonify({'ok':True,'session':_behavior_only(_id_or_404(sid))})
@app.get('/api/session/<sid>/video')
def session_video(sid):
    s=_id_or_404(sid)
    if not s.get('stored_filename') or s['status'] in ('running','paused'):abort(404)
    # Files are server-generated UUID prefixed names, not arbitrary client paths.
    name=s['stored_filename']
    if Path(name).name!=name or not name.startswith(sid+'.'):abort(404)
    return send_from_directory(str(UPLOADS),name,conditional=True,
                               as_attachment=request.args.get('download')=='1')
@app.get('/api/session/<sid>/export')
def export_session(sid):
    s=_id_or_404(sid)
    data=json.dumps(_behavior_only(s),ensure_ascii=False,indent=2).encode('utf-8')
    return send_file(io.BytesIO(data),mimetype='application/json',as_attachment=True,download_name=f'behavior_vision_{sid}.json')
@app.get('/api/session/<sid>/events.csv')
def export_events_csv(sid):
    s=_id_or_404(sid)
    stream=io.StringIO()
    writer=csv.writer(stream)
    fields=['start_time','end_time','subject','behavior','category','risk_status','description','evidence','verified','review_decision','reviewed_at','behavior_group']
    writer.writerow(fields)
    for e in ((s.get('analysis') or {}).get('events') or []):
        # Excel formula protection for user/model generated text.
        def csv_safe(v):
            text=str(v if v is not None else '')
            return "'"+text if text.lstrip().startswith(('=','+','-','@')) else text
        writer.writerow([csv_safe(e.get(f,'')) for f in fields])
    data=stream.getvalue().encode('utf-8-sig')
    return send_file(io.BytesIO(data),as_attachment=True,mimetype='text/csv',download_name=f'behavior_events_{sid}.csv')

@app.post('/api/session/<sid>/event/<int:index>/verify')
def verify_event(sid,index):
    s=_id_or_404(sid)
    analysis=s.get('analysis') or {}
    events=analysis.get('events') or []
    if index<0 or index>=len(events):return jsonify({'ok':False,'error':'Không tìm thấy sự kiện.'}),404
    value=(request.get_json(silent=True) or {}).get('verified')
    if not isinstance(value,bool):return jsonify({'ok':False,'error':'verified phải là true/false.'}),400
    def apply_verified(a):
        event=a['events'][index]
        event['verified']=value
        if not value:
            event.pop('review_decision',None)
            event.pop('reviewed_at',None)
    mutate_analysis(sid,apply_verified)
    return jsonify({'ok':True,'verified':value})

@app.post('/api/session/<sid>/event/<int:index>/decision')
def review_decision(sid,index):
    """The operator's outcome is never inferred from Gemini output."""
    session=_id_or_404(sid)
    events=(session.get('analysis') or {}).get('events') or []
    if index<0 or index>=len(events):
        return jsonify({'ok':False,'error':'Không tìm thấy sự kiện.'}),404
    decision=(request.get_json(silent=True) or {}).get('decision')
    if decision not in ('confirmed','false_positive','uncertain','unreviewed'):
        return jsonify({'ok':False,'error':'Trạng thái đánh giá không hợp lệ.'}),400
    def apply(analysis):
        event=analysis['events'][index]
        if decision=='unreviewed':
            event.pop('review_decision',None)
            event.pop('reviewed_at',None)
            event['verified']=False
        else:
            event['review_decision']=decision
            event['reviewed_at']=now()
            event['verified']=True
    mutate_analysis(sid,apply)
    return jsonify({'ok':True,'decision':decision})

@app.get('/api/evaluation/overview')
def evaluation_overview_v95():
    all_sessions={s['id']:s for s in list_sessions(500)}
    annotated=[]
    for sid in list_ground_truth_ids(500):
        session=all_sessions.get(sid)
        if not session or not session.get('analysis'):continue
        truth=get_ground_truth(sid)
        score=evaluate(session.get('analysis'),truth)
        if score is not None:annotated.append(score)
    return jsonify({'ok':True,**summarize_evaluations(annotated)})


@app.get('/api/evaluation/<sid>')
def get_evaluation_v95(sid):
    session=_id_or_404(sid)
    annotations=get_ground_truth(sid)
    metrics=evaluate(session.get('analysis'),annotations)
    return jsonify({'ok':True,'session':session_brief(session),
                    'predicted_events':(session.get('analysis') or {}).get('events') or [],
                    'ground_truth':annotations,'metrics':metrics})


@app.post('/api/evaluation/<sid>/ground-truth')
def save_evaluation_v95(sid):
    session=_id_or_404(sid)
    if session['status'] not in ('completed','interrupted') or not session.get('analysis'):
        return jsonify({'ok':False,'error':'Phiên cần có kết quả AI đã lưu để chấm; không chấm phiên thất bại.'}),409
    payload=request.get_json(silent=True)
    try:
        truth=normalize_ground_truth(payload,session.get('duration'))
    except LabelValidationError as exc:
        return jsonify({'ok':False,'error':str(exc)}),400
    save_ground_truth(sid,truth)
    return jsonify({'ok':True,'ground_truth':get_ground_truth(sid),
                    'metrics':evaluate(session['analysis'],truth)})


@app.get('/api/evaluation/<sid>/export.json')
def evaluation_report_v95(sid):
    session=_id_or_404(sid)
    truth=get_ground_truth(sid)
    score=evaluate(session.get('analysis'),truth)
    if score is None:return jsonify({'ok':False,'error':'Phiên chưa có nhãn kiểm chứng.'}),409
    payload={'session':session_brief(session),'ground_truth':truth,'metrics':score}
    return send_file(io.BytesIO(json.dumps(payload,ensure_ascii=False,indent=2).encode('utf-8')),
                     mimetype='application/json',as_attachment=True,download_name=f'behavior_evaluation_{sid}.json')


@app.get('/api/evaluation/<sid>/export.csv')
def evaluation_csv_v95(sid):
    session=_id_or_404(sid)
    truth=get_ground_truth(sid)
    score=evaluate(session.get('analysis'),truth)
    if score is None:return jsonify({'ok':False,'error':'Phiên chưa có nhãn kiểm chứng.'}),409
    stream=io.StringIO();w=csv.writer(stream)
    w.writerow(['group','category','tp','fp','fn','precision','recall','f1'])
    for name,row in [('events',score['event']),('alerts',score['alerts'])]:
        w.writerow([name,'',*[row[k] if row[k] is not None else '' for k in ('tp','fp','fn','precision','recall','f1')]])
    for row in score['categories']:
        w.writerow(['category',row['category'],*[row[k] if row[k] is not None else '' for k in ('tp','fp','fn','precision','recall','f1')]])
    w.writerow([]);w.writerow(['mean_temporal_iou',score['matched_mean_iou'] if score['matched_mean_iou'] is not None else ''])
    w.writerow(['mean_abs_start_offset_sec',score['mean_abs_start_offset_sec'] if score['mean_abs_start_offset_sec'] is not None else ''])
    return send_file(io.BytesIO(stream.getvalue().encode('utf-8-sig')),
                     mimetype='text/csv',as_attachment=True,download_name=f'behavior_evaluation_{sid}.csv')


@app.get('/api/analytics/overview')
def analytics_page_data():
    return jsonify({'ok':True, **analytics_overview(list_sessions(500))})

@app.get('/api/review/overview')
def review_feed():
    """Evidence-first review queue: verified = inspected by a user, not 'correct'."""
    overview = review_overview(list_sessions(500), limit=120)
    return jsonify({'ok': True, **overview})

@app.get('/api/review/events.csv')
def review_feed_csv():
    """Export review candidates with original event positions for audit."""
    overview = review_overview(list_sessions(500), limit=100000)
    stream = io.StringIO()
    writer = csv.writer(stream)
    fields = ['session_id','kind','filename','created_at','event_index',
              'start_time','end_time','behavior','description','evidence','risk_status','verified','review_decision']
    writer.writerow(fields)
    for event in overview['items']:
        values = []
        for field in fields:
            value = str(event.get(field, ''))
            # Protect spreadsheet viewers from formula injection through AI/user text.
            if value.lstrip().startswith(('=', '+', '-', '@')):
                value = "'" + value
            values.append(value)
        writer.writerow(values)
    return send_file(io.BytesIO(stream.getvalue().encode('utf-8-sig')),
                     mimetype='text/csv', as_attachment=True,
                     download_name='behavior_vision_review_events.csv')

@app.get('/api/performance/video-history')
def saved_video_metrics():
    """Actual session aggregates with pointers to persisted OS monitor samples."""
    linked=run_ids_by_session()
    items=[brief_for_video(s,linked.get(s['id'])) for s in list_sessions(500)
           if s.get('kind') in ('video','camera') and
              s.get('status') in ('completed','failed','interrupted')]
    return jsonify({'ok':True,'items':items[:200]})

@app.get('/api/performance/video-history/<sid>')
def saved_video_metric_detail(sid):
    s=_id_or_404(sid)
    if s.get('kind') not in ('video','camera'):
        return jsonify({'ok':False,'error':'Phiên không phải video hoặc camera.'}),404
    linked=run_ids_by_session().get(sid)
    return jsonify({'ok':True,'detail':history_detail(s,linked)})

@app.get('/api/performance/overview')
def performance_overview_v96():
    """Real SQLite metrics; unavailable measurements stay null, never invented."""
    sessions=list_sessions(500)
    info=build_overview(sessions)
    rec=recorder.snapshot()
    recording_elapsed=max(0,time.monotonic()-recorder.started_at) if rec['recording'] and recorder.started_at else None
    info['live_recording']={**rec,'elapsed_sec':round(recording_elapsed,2) if recording_elapsed is not None else None,
                            'effective_fps':round(rec['frames_written']/recording_elapsed,2) if recording_elapsed and rec['frames_written'] else None}
    info['queue']=scheduler.snapshot()
    info['gpu']=gpu_snapshot()
    info['ai']=ai_status()
    info['process']={'rss_mb':round(psutil.Process().memory_info().rss/1048576,2),'threads':psutil.Process().num_threads()}
    return jsonify({'ok':True,**info})


@app.get('/api/performance/jobs.csv')
def performance_csv_v96():
    out=io.StringIO(); writer=csv.writer(out)
    writer.writerows(csv_rows(list_sessions(500)))
    return send_file(io.BytesIO(out.getvalue().encode('utf-8-sig')),mimetype='text/csv',
                     as_attachment=True,download_name='behavior_vision_v96_performance.csv')


@app.get('/api/performance/benchmark/latest')
def performance_benchmark_v96():
    """Show explicitly labeled offline benchmark if user has run it; no simulated chart data."""
    path=BASE/'reports'/'benchmark_v96.json'
    if not path.is_file():
        return jsonify({'ok':True,'available':False,'message':'Chưa chạy benchmark cục bộ.'})
    try:
        data=json.loads(path.read_text(encoding='utf-8'))
        if data.get('benchmark_type')!='local_opencv_decode_only':raise ValueError()
        return jsonify({'ok':True,'available':True,'report':data})
    except (ValueError,OSError,UnicodeError):
        return jsonify({'ok':False,'error':'Báo cáo benchmark không hợp lệ.'}),422


# V10 OS Research Edition: all results come from real video analyses and machine counters.
@app.get('/api/os-lab/videos')
def oslab_videos():
    videos=[]
    for s in list_sessions(200):
        sid=s.get('id','');name=s.get('stored_filename') or ''
        if s.get('kind')!='video' or not UUID_RE.fullmatch(sid):continue
        if Path(name).name!=name or not name.startswith(sid+'.'):continue
        if not (UPLOADS/name).is_file():continue
        if s.get('status') in ('queued','analyzing'):continue
        videos.append({'id':sid,'filename':s.get('filename') or 'Video',
                       'duration_sec':s.get('duration'),'size_bytes':s.get('size_bytes'),
                       'status':s.get('status')})
        if len(videos)>=80:break
    return jsonify({'ok':True,'videos':videos})

@app.get('/api/os-lab/runs')
def oslab_runs():
    return jsonify({'ok':True,'runs':os_list_runs(25),'controller':lab_controller.status()})

@app.get('/api/os-lab/runs/<run_id>')
def oslab_run(run_id):
    data=os_get_run(run_id,samples=True)
    if data is None:return jsonify({'ok':False,'error':'Không tìm thấy thí nghiệm.'}),404
    return jsonify({'ok':True,'run':data})

@app.get('/api/os-lab/runs/<run_id>/samples.csv')
def oslab_csv(run_id):
    payload=os_export_csv(run_id)
    if payload is None:abort(404)
    return send_file(io.BytesIO(payload.encode('utf-8-sig')),as_attachment=True,
                     mimetype='text/csv',download_name=f'behavior_os_lab_{run_id}.csv')

@app.get('/api/os-lab/runs/<run_id>/summary.csv')
def oslab_summary_csv(run_id):
    payload = os_export_summary_csv(run_id)
    if payload is None:
        abort(404)
    return send_file(io.BytesIO(payload.encode('utf-8-sig')), as_attachment=True,
                     mimetype='text/csv', download_name=f'tong_ket_thi_nghiem_{run_id}.csv')

@app.get('/api/os-lab/runs/<run_id>/jobs.csv')
def oslab_jobs_csv(run_id):
    payload=os_export_jobs_csv(run_id)
    if payload is None:abort(404)
    return send_file(io.BytesIO(payload.encode('utf-8-sig')),as_attachment=True,
                     mimetype='text/csv',download_name=f'behavior_os_tasks_{run_id}.csv')

@app.post('/api/os-lab/run')
def oslab_start():
    if request.remote_addr not in ('127.0.0.1','::1'):
        return jsonify({'ok':False,'error':'OS Lab chỉ hỗ trợ chạy trên máy cục bộ.'}),403
    body=request.get_json(silent=True) or {}
    sid_list=body.get('session_ids')
    if not isinstance(sid_list,list) or not 1<=len(sid_list)<=6 or len(set(map(str,sid_list)))!=len(sid_list):
        return jsonify({'ok':False,'error':'Chọn từ 1 đến 6 video khác nhau.'}),400
    try:
        provider=valid_provider(body.get('provider','ollama'))
        policy=str(body.get('policy','fifo')).lower()
        workers=int(body.get('workers',1))
    except (AIError,ValueError,TypeError) as exc:
        return jsonify({'ok':False,'error':'Cấu hình AI hoặc worker không hợp lệ.'}),400
    priorities=body.get('priorities',{})
    if not isinstance(priorities,dict):return jsonify({'ok':False,'error':'Mức ưu tiên không hợp lệ.'}),400
    inputs=[]
    for sid in sid_list:
        if not isinstance(sid,str) or not UUID_RE.fullmatch(sid):
            return jsonify({'ok':False,'error':'ID video không hợp lệ.'}),400
        s=get_session(sid)
        if not s or s.get('kind')!='video' or s.get('status') in ('queued','analyzing'):
            return jsonify({'ok':False,'error':'Video không tồn tại hoặc đang được xử lý.'}),400
        name=s.get('stored_filename') or ''
        if Path(name).name!=name or not name.startswith(sid+'.') or not (UPLOADS/name).is_file():
            return jsonify({'ok':False,'error':'Video gốc không còn tồn tại.'}),400
        try:priority=int(priorities.get(sid,0))
        except (TypeError,ValueError):return jsonify({'ok':False,'error':'Mức ưu tiên không hợp lệ.'}),400
        if priority not in (0,5,10):return jsonify({'ok':False,'error':'Mức ưu tiên không hợp lệ.'}),400
        inputs.append({'session_id':sid,'filename':s.get('filename') or name,
                       'path':UPLOADS/name,'duration':float(s.get('duration') or 0),'priority':priority})
    try:ai_check(provider)
    except AIError as exc:return jsonify({'ok':False,'error':str(exc)}),503
    with lock:
        if batch_controller.busy():
            return jsonify({'ok':False,'error':'Thí nghiệm A/B đang chạy; vui lòng hoàn thành trước khi chạy lượt riêng.'}),409
        queue=scheduler.snapshot()
        if (recorder.snapshot().get('recording') or live_id or
                queue['running']>0 or queue['queued']>0 or
                comparison_scheduler.snapshot()['running']>0 or
                comparison_scheduler.snapshot()['queued']>0 or
                deep_scheduler.snapshot()['running']>0 or
                deep_scheduler.snapshot()['queued']>0):
            return jsonify({'ok':False,'error':'Hãy dừng Camera và hoàn thành tất cả tác vụ đang chạy hoặc chờ trước khi đo tài nguyên.'}),409
        try:
            run_id=lab_controller.start(inputs=inputs,provider=provider,policy=policy,workers=workers)
        except ValueError as exc:
            return jsonify({'ok':False,'error':str(exc)}),409
        except Exception:
            logging.exception('Cannot start OS Lab experiment')
            return jsonify({'ok':False,'error':'Không thể khởi tạo thí nghiệm.'}),500
    return jsonify({'ok':True,'run_id':run_id,'note':'Đã xếp video thật vào hàng đợi; AI sẽ xử lý lại và đo tài nguyên thực.'}),202


# V11.3: sequenced real-AI A/B experiments; persisted status, no fabricated metrics.
@app.get('/api/os-lab/batch/latest')
def oslab_batch_latest():
    return jsonify({'ok':True,'batch':batch_controller.latest()})

@app.get('/api/os-lab/batch/<batch_id>')
def oslab_batch_detail(batch_id):
    batch=batch_controller.get(batch_id)
    if batch is None:return jsonify({'ok':False,'error':'Không tìm thấy nhóm thí nghiệm.'}),404
    return jsonify({'ok':True,'batch':batch})

@app.post('/api/os-lab/batch/start')
def oslab_batch_start():
    if request.remote_addr not in ('127.0.0.1','::1'):
        return jsonify({'ok':False,'error':'Phòng thí nghiệm chỉ hỗ trợ chạy trên máy cục bộ.'}),403
    body=request.get_json(silent=True) or {}
    study=body.get('study')
    if study not in ('workers','engines','inputs'):
        return jsonify({'ok':False,'error':'Mục tiêu A/B không hợp lệ.'}),400
    repeats=body.get('repeats',1)
    if type(repeats) is not int or repeats not in (1,3):
        return jsonify({'ok':False,'error':'Chỉ hỗ trợ lặp 1 hoặc 3 lần cho mỗi cấu hình.'}),400
    if body.get('confirm_real_ai') is not True:
        return jsonify({'ok':False,'error':'Bạn cần xác nhận AI sẽ thực sự xử lý lại video.'}),400
    requires_cloud=study in ('workers','engines')
    if requires_cloud and body.get('confirm_cloud') is not True:
        return jsonify({'ok':False,'error':'Gemini API sẽ được gọi lại. Hãy xác nhận sử dụng quota.'}),400
    ids=([body.get('short_id'),body.get('long_id')] if study=='inputs'
         else body.get('session_ids'))
    if not isinstance(ids,list) or not 1<=len(ids)<=6 or any(
            not isinstance(sid,str) or not UUID_RE.fullmatch(sid) for sid in ids) or len(set(ids))!=len(ids):
        return jsonify({'ok':False,'error':'Danh sách video không hợp lệ hoặc có video trùng.'}),400
    inputs=[]
    for sid in ids:
        session=get_session(sid)
        if not session or session.get('kind')!='video' or session.get('status') in ('queued','analyzing'):
            return jsonify({'ok':False,'error':'Video không tồn tại hoặc đang được xử lý.'}),400
        name=session.get('stored_filename') or ''
        if Path(name).name!=name or not name.startswith(sid+'.') or not (UPLOADS/name).is_file():
            return jsonify({'ok':False,'error':'Video gốc không còn trong uploads.'}),400
        inputs.append({'session_id':sid,'filename':session.get('filename') or name,
                       'path':UPLOADS/name,'duration':float(session.get('duration') or 0), 'priority':0})
    try:
        plan=build_plan(study,inputs,repeats)
        for engine in set(leg['provider'] for leg in plan):
            ai_check(engine)
    except ValueError as exc:
        return jsonify({'ok':False,'error':str(exc)}),400
    except AIError as exc:
        return jsonify({'ok':False,'error':str(exc)}),503
    with lock:
        # Revalidate under the admission lock: a user may have deleted a video
        # after initial form validation but before this request entered the lock.
        for item in inputs:
            fresh=get_session(item['session_id'])
            if (not fresh or fresh.get('stored_filename') != Path(item['path']).name or
                    not Path(item['path']).is_file()):
                return jsonify({'ok':False,'error':'Một video đã bị xóa hoặc thay đổi trước khi bắt đầu phép thử.'}),409
        snapshot=scheduler.snapshot()
        if (lab_controller.status()['active_run_id'] or batch_controller.busy() or
                recorder.snapshot().get('recording') or live_id or
                snapshot['running'] or snapshot['queued'] or
                comparison_scheduler.snapshot()['running'] or comparison_scheduler.snapshot()['queued'] or
                deep_scheduler.snapshot()['running'] or deep_scheduler.snapshot()['queued']):
            return jsonify({'ok':False,'error':'Hãy hoàn tất Camera và các tác vụ khác trước khi bắt đầu A/B.'}),409
        try:
            batch_id=batch_controller.start(study,plan,repeats)
        except ValueError as exc:
            return jsonify({'ok':False,'error':str(exc)}),409
        except Exception:
            logging.exception('Failed to begin OS Lab batch')
            return jsonify({'ok':False,'error':'Không thể tạo nhóm thí nghiệm.'}),500
    return jsonify({'ok':True,'batch_id':batch_id,'total_legs':len(plan),
                    'note':'Mỗi lượt phân tích AI được chạy thật và đo tài nguyên mới.'}),202

@app.get('/api/os-lab/batch/<batch_id>/comparison.csv')
def oslab_batch_csv(batch_id):
    """Export observed per-run metrics, not a generated AI answer."""
    group=batch_controller.get(batch_id)
    if group is None:abort(404)
    output=io.StringIO()
    w=csv.writer(output)
    w.writerow(['Mã nhóm A/B','Mục tiêu','Lần lặp','Cấu hình','AI','Số worker',
                'Trạng thái','Thời gian toàn lượt (giây)','Chờ TB (giây)',
                'Xử lý TB/video (giây)','CPU toàn máy TB (%)',
                'RAM Flask cao nhất (MB)','VRAM toàn GPU cao nhất (MB)','Mã lượt đo'])
    for item in group['results']:
        run=item.get('run')
        if not run:continue
        elapsed=''
        if run.get('created_at') and run.get('finished_at'):
            try:
                from datetime import datetime
                diff=(datetime.fromisoformat(run['finished_at'])-datetime.fromisoformat(run['created_at'])).total_seconds()
                if diff>=0:elapsed=round(diff,3)
            except (ValueError,TypeError):pass
        stats=run.get('stats') or {}
        w.writerow([batch_id,group['study'],item['round'],item['label'],
                    run.get('provider'),run.get('worker_limit'),run.get('status'),elapsed,
                    stats.get('mean_wait_sec'),stats.get('mean_processing_sec'),stats.get('cpu_system_avg'),
                    stats.get('flask_peak_observed'),stats.get('vram_peak_observed'),item['run_id']])
    return send_file(io.BytesIO(output.getvalue().encode('utf-8-sig')),as_attachment=True,
                     mimetype='text/csv',download_name=f'behaviorvision_ab_{batch_id}.csv')


@app.post('/api/os-lab/batch/cancel')
def oslab_batch_cancel():
    if request.remote_addr not in ('127.0.0.1','::1'):
        return jsonify({'ok':False,'error':'Chỉ dùng trên máy cục bộ.'}),403
    try:batch_controller.cancel()
    except ValueError as exc:return jsonify({'ok':False,'error':str(exc)}),409
    return jsonify({'ok':True,'note':'Sẽ không bắt đầu lượt mới; lượt đang chạy tiếp tục cho đến khi xong.'})


@app.get('/api/system/report.csv')
def export_system_report():
    stream=io.StringIO()
    writer=csv.writer(stream)
    fields=['id','kind','created_at','status','duration','elapsed_sec','cpu_sec','rss_peak_mb','request_count']
    writer.writerow(fields)
    for s in list_sessions(500):
        writer.writerow([s.get(f,'') for f in fields])
    return send_file(io.BytesIO(stream.getvalue().encode('utf-8-sig')),
                     mimetype='text/csv',as_attachment=True,download_name='behavior_vision_system_report.csv')

@app.delete('/api/session/<sid>')
def remove_session(sid):
    global live_id
    # Serialize deletion with video submission to prevent deleted files being
    # picked up by a concurrently admitted worker.
    with lock:
        s=_id_or_404(sid)
        if sid in batch_controller.reserved_session_ids():
            return jsonify({'ok':False,'error':'Video đang được dùng trong thí nghiệm A/B; không thể xóa.'}),409
        if s['status']=='analyzing' or sid in scheduler.snapshot()['running_ids']:
            return jsonify({'ok':False,'error':'Không thể xóa tác vụ đang chạy.'}),409
        if sid==live_id or s['status'] in ('running','paused'):
            return jsonify({'ok':False,'error':'Hãy dừng phiên trước khi xóa.'}),409
        if any(key.startswith(sid+':') for key in (deep_scheduler.snapshot()['running_ids']+deep_scheduler.snapshot()['waiting_ids']+comparison_scheduler.snapshot()['running_ids']+comparison_scheduler.snapshot()['waiting_ids'])):
            return jsonify({'ok':False,'error':'Phiên đang được phân tích sâu; chưa thể xóa.'}),409
        if s['status']=='queued' and not scheduler.cancel(sid):
            return jsonify({'ok':False,'error':'Tác vụ vừa được lấy khỏi hàng đợi.'}),409
        if s.get('stored_filename'):
            name=s['stored_filename']
            if Path(name).name==name and name.startswith(sid+'.'):
                (UPLOADS/name).unlink(missing_ok=True)
        delete_session(sid)
        if sid==live_id:live_id=None
    return jsonify({'ok':True})

@app.post('/api/session/<sid>/ask')
def ask_session(sid):
    s=_id_or_404(sid)
    if not s.get('analysis'):
        return jsonify({'ok':False,'error':'Chưa có kết quả phân tích để hỏi đáp.'}),400
    question=str((request.get_json(silent=True) or {}).get('question','')).strip()
    if not question or len(question)>700:return jsonify({'ok':False,'error':'Câu hỏi trống hoặc quá dài.'}),400
    try:
        engine=valid_provider((request.get_json(silent=True) or {}).get('provider', s.get('ai_provider') or 'gemini'))
        ai_check(engine)
        # Only use the stored, server-generated file of this authenticated-by-ID
        # local session. Never accept a browser-supplied path for visual Q&A.
        original = None
        name = s.get('stored_filename') or ''
        if engine == 'ollama' and s.get('kind') == 'video' and \
                Path(name).name == name and name.startswith(sid + '.'):
            path = UPLOADS / name
            if path.is_file():
                original = path
        return jsonify({'ok':True,'provider':engine,
                        'answer':ask_grounded(_behavior_only(s['analysis']),question,provider=engine,video_path=original)})
    except AIError as e:return jsonify({'ok':False,'error':str(e),'code':e.code}),503

@app.get('/api/autopilot')
def autopilot_status():
    return jsonify({'ok':True,'autopilot':autopilot.snapshot()})

@app.get('/api/autopilot/history.csv')
def autopilot_history_csv():
    output=io.StringIO()
    writer=csv.writer(output)
    writer.writerow(['Thời điểm','Hành động','Thông điệp','AI','Lập lịch','Worker',
                     'CPU (%)','RAM (%)','VRAM còn trống (MB)','Có đo VRAM'])
    for item in autopilot.snapshot()['history']:
        m=item.get('metrics') or {}
        writer.writerow([item['at'],item['action'],item['message'],item.get('provider') or '',
                         item.get('policy') or '',item.get('workers') or '',
                         m.get('cpu_percent',''),m.get('ram_percent',''),
                         m.get('free_vram_mb') if m.get('free_vram_mb') is not None else '',
                         m.get('gpu_meter_available','')])
    return send_file(io.BytesIO(output.getvalue().encode('utf-8-sig')),
                     mimetype='text/csv',as_attachment=True,download_name='os_autopilot_v11_decisions.csv')

@app.post('/api/autopilot')
def autopilot_configure():
    # This is a desktop/local app. Do not allow remote unauthenticated users to
    # enable automated work or grant permission to submit video to cloud APIs.
    if request.remote_addr not in ('127.0.0.1','::1'):
        return jsonify({'ok':False,'error':'Chỉ được đổi OS Autopilot trên máy đang chạy ứng dụng.'}),403
    body=request.get_json(silent=True)
    if not isinstance(body,dict) or set(body)-{'enabled','allow_gemini'} or 'enabled' not in body:
        return jsonify({'ok':False,'error':'Chỉ chấp nhận enabled và allow_gemini.'}),400
    try:
        state=autopilot.set_mode(body['enabled'],allow_gemini=body.get('allow_gemini'))
    except ValueError as exc:
        return jsonify({'ok':False,'error':str(exc)}),400
    return jsonify({'ok':True,'autopilot':state})

@app.get('/api/system/live')
def system_live_stats():
    """Small live-only endpoint. No AI inference or history/experiment writes."""
    measurement = live_telemetry.snapshot(with_history=True)
    current = measurement['latest'] or {}
    disk_free = None
    try:
        disk_free = psutil.disk_usage(str(UPLOADS)).free
    except (OSError, psutil.Error):
        pass
    return jsonify({
        'ok': True,
        'telemetry': measurement,
        'system': {
            'cpu_percent': current.get('cpu_percent'),
            'ram_percent': current.get('ram_percent'),
            'uptime_sec': int(time.monotonic()-APP_START),
        },
        'process': {
            'pid': measurement['pid'],
            'cpu_percent': current.get('process_cpu_percent'),
            'rss_mb': current.get('process_rss_mb'),
            'threads': current.get('process_threads'),
        },
        'queue': scheduler.snapshot(),
        'autopilot': autopilot.snapshot(),
        'provider': provider_gate.snapshot(),
        'recording': recorder.snapshot(),
        'camera': camera.status(),
        'gpu': gpu_snapshot(),
        'storage': {'free_bytes': disk_free},
    })

@app.get('/api/system')
def system_stats():
    process=psutil.Process()
    measured=live_telemetry.snapshot()['latest'] or {}
    stats=scheduler.snapshot()
    sessions=list_sessions(200)
    return jsonify({'ok':True,'process':{'pid':process.pid,'rss_mb':round(process.memory_info().rss/1024**2,1),
       'cpu_percent':measured.get('process_cpu_percent'), 'threads':process.num_threads()},
       'autopilot':autopilot.snapshot(),
       'system':{'cpu_percent':measured.get('cpu_percent'),'ram_percent':psutil.virtual_memory().percent,
       'uptime_sec':int(time.monotonic()-APP_START)},'queue':stats,
       'provider':provider_gate.snapshot(), 'ai':ai_status(), 'camera':camera.status(),
       'recording':recorder.snapshot(), 'gpu':gpu_snapshot(), 'deep_queue':deep_scheduler.snapshot(), 'comparison_queue':comparison_scheduler.snapshot(), 'ai':ai_status(),
       'storage':{'upload_bytes':sum(max(0,int(x.get('size_bytes') or 0)) for x in sessions),
                  'free_bytes':psutil.disk_usage(str(UPLOADS)).free},
       'counts':{'sessions':len(sessions),'completed':sum(s['status']=='completed' for s in sessions),
                 'failed':sum(s['status']=='failed' for s in sessions),
                 'review_events':sum((s.get('analysis') or {}).get('review_count',0) for s in sessions)},
       'recent':[session_brief(s) for s in sessions[:8]]})

@app.errorhandler(413)
def oversized(_):return jsonify({'ok':False,'error':f'Video vượt quá {MAX_UPLOAD_MB} MB.'}),413

if __name__=='__main__':
    try:
        app.run(host=os.getenv('APP_HOST','127.0.0.1'),port=int(os.getenv('APP_PORT','5000')),
                debug=False,threaded=True,use_reloader=False)
    finally:
        live_stop.set()
        autopilot.shutdown()
        if recorder.snapshot()['recording']:
            result=recorder.stop()
            if live_id:
                fields={'status':'interrupted','completed_at':now()}
                if result.get('ok'):
                    fields.update(stored_filename=result['filename'],duration=result['duration'],
                                  size_bytes=result['size_bytes'],fps=result['fps'],
                                  recorded_frames=recorder.snapshot()['frames_written'],
                                  dropped_frames=result.get('dropped_frames',0))
                update_session(live_id,**fields)
        if camera_os_run:
            run_id,task_id=camera_os_run if isinstance(camera_os_run,tuple) else (camera_os_run,None)
            if task_id:_os_safe(os_monitor.finish_job,task_id,'interrupted')
            _os_safe(os_monitor.finish,run_id,'interrupted')
        camera.stop()
