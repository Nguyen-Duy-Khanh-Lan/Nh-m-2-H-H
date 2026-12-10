"""Saved host metrics are real persisted rows; no historical sample synthesis."""
import json
import sqlite3
import uuid
import os_lab
from video_metric_history import brief_for_video, run_ids_by_session, history_detail


def test_legacy_video_without_samples_has_only_real_aggregates(tmp_path,monkeypatch):
    monkeypatch.setattr(os_lab,'OS_DB',tmp_path/'os_lab.sqlite3')
    os_lab.init_db()
    sid=uuid.uuid4().hex
    old={'id':sid,'kind':'video','filename':'video_cu.mp4','status':'completed',
         'elapsed_sec':12.5,'cpu_sec':1.5,'rss_peak_mb':86.2}
    data=history_detail(old)
    assert data['elapsed_sec']==12.5
    assert data['rss_peak_mb']==86.2
    assert data['samples']==[]
    assert data['stats'] is None
    assert data['has_saved_samples'] is False


def test_actual_saved_video_samples_can_be_reopened(tmp_path,monkeypatch):
    monkeypatch.setattr(os_lab,'OS_DB',tmp_path/'os_lab.sqlite3')
    os_lab.init_db()
    sid,run=uuid.uuid4().hex,uuid.uuid4().hex
    with os_lab.connect() as conn:
        conn.execute('''INSERT INTO os_runs(id,created_at,finished_at,status,kind,provider,policy,worker_limit,input_sessions,host_info)
                     VALUES(?,?,?,?,?,?,?,?,?,?)''',
                     (run,'2026-11-12T01:00:00+00:00','2026-11-12T01:00:10+00:00','completed','analysis','ollama','fifo',1,json.dumps([sid]),'{}'))
        conn.execute('''INSERT INTO os_jobs(id,run_id,session_id,video_name,priority,queued_at,status)
                     VALUES(?,?,?,?,?,?,?)''',
                     (uuid.uuid4().hex,run,sid,'action.mp4',0,'2026-11-12T01:00:00+00:00','completed'))
        for at,cpu,gpu in [(0,14.2,10.0),(1,39.5,22.0)]:
            conn.execute('''INSERT INTO os_samples(run_id,at_sec,taken_at,machine_cpu_pct,machine_ram_pct,gpu_pct_device,flask_rss_mb)
                         VALUES(?,?,?,?,?,?,?)''',(run,at,'2026-11-12T01:00:00+00:00',cpu,62.3,gpu,108.5))
    assert run_ids_by_session().get(sid)==run
    s={'id':sid,'kind':'video','filename':'action.mp4','status':'completed',
       'elapsed_sec':10.2,'rss_peak_mb':None}
    data=history_detail(s,run)
    assert data['has_saved_samples'] is True
    assert len(data['samples'])==2
    assert data['stats']['cpu_system_avg']==26.85
    assert data['stats']['gpu_peak_observed']==22
    assert data['samples'][0]['machine_cpu_pct']==14.2
    assert data['samples'][1]['machine_cpu_pct']==39.5


def test_history_and_behavior_ui_keep_only_actions():
    from pathlib import Path
    root=Path(__file__).resolve().parents[1]
    for page in ('templates/camera.html','templates/analyze.html','templates/history.html'):
        html=(root/page).read_text(encoding='utf-8').lower()
        assert 'biểu cảm' not in html and 'expressions' not in html
    js=(root/'static/js/app.js').read_text(encoding='utf-8')
    assert 'expressionBars(' not in js
    assert 'Dấu hiệu biểu cảm' not in js
    assert 'video-metric-history.js' in (root/'templates/base.html').read_text(encoding='utf-8')
