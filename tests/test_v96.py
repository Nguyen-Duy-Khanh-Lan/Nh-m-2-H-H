"""V9.6 unit tests - no Flask, Gemini calls, or webcam required."""
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import json
import sqlite3
import uuid
from datetime import datetime,timezone,timedelta
import cv2
import numpy as np
import pytest
import data_store
from performance_v96 import perf_now,seconds_between,percentile,build_overview,csv_rows
from benchmark_os_v96 import run_batch


def test_precise_queue_clock():
    ts=perf_now()
    assert seconds_between(ts,ts)==0
    a=datetime(2026,10,1,tzinfo=timezone.utc)
    b=a+timedelta(milliseconds=225)
    assert seconds_between(a.isoformat(),b.isoformat())==0.225
    assert seconds_between(b.isoformat(),a.isoformat()) is None
    assert seconds_between(None,'abc') is None


def test_percentile_edge_cases():
    assert percentile([],0.95) is None
    assert percentile([7],0.95)==7
    assert percentile([1,2,3,4,5],0.95)==4.8


def test_summary_absent_is_not_fabricated():
    result=build_overview([{'id':'x'*32,'kind':'video','status':'uploaded'}])
    assert result['queue_wait_sec']['samples']==0
    assert result['queue_wait_sec']['average'] is None
    assert result['video_jobs']['success_rate'] is None
    assert result['recordings']['observed_fps']['average'] is None


def test_summaries_and_recordings():
    sessions=[
        {'id':'1'*32,'kind':'video','filename':'a.mp4','status':'completed','queue_wait_sec':.2,'elapsed_sec':2,'cpu_sec':.3,'rss_peak_mb':80},
        {'id':'2'*32,'kind':'video','filename':'b.mp4','status':'failed','queue_wait_sec':.8,'elapsed_sec':4,'cpu_sec':.6,'rss_peak_mb':84},
        {'id':'3'*32,'kind':'camera','status':'completed','stored_filename':'3.webm','duration':10,'recorded_frames':100,'dropped_frames':3,'size_bytes':2048},
    ]
    result=build_overview(sessions)
    assert result['video_jobs']['success_rate']==50
    assert result['queue_wait_sec']['average']==.5
    assert result['processing_sec']['p95']==3.9
    assert result['recordings']['observed_fps']['average']==10
    assert result['recordings']['frames_dropped']==3
    rows=csv_rows(sessions)
    assert len(rows)==4
    assert rows[0][0]=='id'


def test_csv_formula_guard():
    s={'id':'1'*32,'kind':'video','status':'completed','created_at':'=HYPERLINK(1)'}
    rows=csv_rows([s]); assert rows[1][3].startswith("'=")


def test_sqlite_additive_migration_keeps_old_data(tmp_path,monkeypatch):
    db=tmp_path/'old.sqlite3';monkeypatch.setattr(data_store,'DB_PATH',db)
    with sqlite3.connect(db) as conn:
        conn.execute('CREATE TABLE sessions(id TEXT PRIMARY KEY,kind TEXT NOT NULL,filename TEXT,stored_filename TEXT,status TEXT NOT NULL,created_at TEXT,started_at TEXT,completed_at TEXT,duration REAL DEFAULT 0,size_bytes INTEGER DEFAULT 0,fps REAL DEFAULT 0,error TEXT,error_code TEXT,analysis TEXT,elapsed_sec REAL,cpu_sec REAL,rss_peak_mb REAL,request_count INTEGER DEFAULT 0)')
        conn.execute("INSERT INTO sessions(id,kind,status,analysis) VALUES(?,?,?,?)",('f'*32,'video','completed',json.dumps({'summary':'Dữ liệu trước'})))
    data_store.init_db();data_store.init_db() # idempotent migration
    row=data_store.get_session('f'*32)
    assert row['analysis']['summary']=='Dữ liệu trước'
    data_store.update_session('f'*32,queued_at=perf_now(),queue_wait_sec=.052,recorded_frames=5,dropped_frames=1)
    assert data_store.get_session('f'*32)['queue_wait_sec']==.052


def test_benchmark_decodes_real_frames_offline(tmp_path):
    path=tmp_path/'sample.avi'
    writer=cv2.VideoWriter(str(path),cv2.VideoWriter_fourcc(*'MJPG'),10,(48,48))
    if not writer.isOpened():pytest.skip('OpenCV container lacks MJPG encoder')
    for i in range(6):
        writer.write(np.full((48,48,3),i*25,np.uint8))
    writer.release()
    result=run_batch(path,2,2)
    assert result['jobs']==2
    assert result['frames_decoded_total']==12
    assert result['mean_decode_sec']>=0
    assert result['throughput_jobs_per_sec']>0
