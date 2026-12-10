"""V11 stability regressions: only local test fixtures, no cloud API or real webcam."""
from __future__ import annotations

import io
import importlib.util
import threading
import time
from pathlib import Path
from unittest import mock

import numpy as np
import pytest

from camera_service import CameraService
from data_store import init_db, get_session, put_session, mutate_analysis
import data_store


def test_camera_does_not_reopen_while_previous_capture_is_still_alive():
    service=CameraService()
    service.running=False
    ghost=mock.Mock()
    ghost.is_alive.return_value=True
    service.thread=ghost
    with mock.patch('camera_service.cv2.VideoCapture') as video_capture:
        assert service.start() is False
        assert 'chưa giải phóng' in service.error
        video_capture.assert_not_called()


def test_camera_restart_clears_stale_video_frame():
    service=CameraService()
    service.latest=b'old webcam frame'
    service.last_frame_at=time.monotonic()
    service.frames=120
    began=threading.Event()
    release=threading.Event()

    class FakeCapture:
        def isOpened(self): return True
        def set(self,*args): pass
        def read(self):
            began.set()
            release.wait(1)
            return False,None
        def release(self): pass

    with mock.patch('camera_service.cv2.VideoCapture',return_value=FakeCapture()):
        assert service.start()
        assert service.latest is None
        assert service.last_frame_at==0
        assert service.frames==0
        assert began.wait(1)
        release.set()
        service.stop()


def test_analysis_json_is_atomic_with_parallel_verified_edits(monkeypatch,tmp_path):
    monkeypatch.setattr(data_store,'DB_PATH',tmp_path/'history.sqlite3')
    init_db()
    sid='b'*32
    put_session(id=sid,kind='video',status='completed',analysis=None)
    def append(index):
        mutate_analysis(sid,lambda a:a.setdefault('notes',[]).append(index))
    threads=[threading.Thread(target=append,args=(i,)) for i in range(15)]
    for thread in threads:thread.start()
    for thread in threads:thread.join(timeout=3)
    assert sorted(get_session(sid)['analysis']['notes'])==list(range(15))


flask_enabled=importlib.util.find_spec('flask') is not None

@pytest.mark.skipif(not flask_enabled,reason='Flask not installed in isolated test environment')
def test_duplicate_video_submit_does_not_undo_queued_state(monkeypatch,tmp_path):
    import app as appmod
    monkeypatch.setattr(data_store,'DB_PATH',tmp_path/'jobs.sqlite3')
    data_store.init_db()
    sid='c'*32
    put_session(id=sid,kind='video',status='uploaded',filename='demo.mp4',duration=3)
    monkeypatch.setattr(appmod,'ai_check',lambda value:value)
    accepted=[]
    monkeypatch.setattr(appmod.scheduler,'enqueue',lambda key,**kw:(accepted.append(key) or True,'queued'))
    results=[]
    start=threading.Barrier(2)
    def worker():
        start.wait(timeout=2)
        with appmod.app.test_client() as client:
            res=client.post(f'/api/video/analyze/{sid}',json={'provider':'ollama'})
            results.append((res.status_code,res.get_json()))
    workers=[threading.Thread(target=worker) for _ in range(2)]
    for w in workers:w.start()
    for w in workers:w.join(timeout=3)
    assert len(results)==2
    assert len(accepted)==1
    assert all(code==202 for code,_ in results)
    assert get_session(sid)['status']=='queued'


@pytest.mark.skipif(not flask_enabled,reason='Flask not installed in isolated test environment')
def test_failed_queue_admission_restores_previous_metadata(monkeypatch,tmp_path):
    import app as appmod
    monkeypatch.setattr(data_store,'DB_PATH',tmp_path/'jobs.sqlite3')
    data_store.init_db()
    sid='d'*32
    put_session(id=sid,kind='video',status='interrupted',filename='demo.mp4',duration=3,
                ai_provider='gemini',error='Old error',dispatch_mode='manual')
    monkeypatch.setattr(appmod,'ai_check',lambda value:value)
    monkeypatch.setattr(appmod.scheduler,'enqueue',lambda *args,**kw:(False,'full'))
    with appmod.app.test_client() as client:
        res=client.post(f'/api/video/analyze/{sid}',json={'provider':'ollama'})
    assert res.status_code==429
    previous=get_session(sid)
    assert previous['status']=='interrupted'
    assert previous['ai_provider']=='gemini'
    assert previous['error']=='Old error'


@pytest.mark.skipif(not flask_enabled,reason='Flask not installed in isolated test environment')
def test_os_lab_rejects_queued_normal_video(monkeypatch,tmp_path):
    import app as appmod
    monkeypatch.setattr(data_store,'DB_PATH',tmp_path/'lab.sqlite3')
    data_store.init_db()
    sid='e'*32
    path=tmp_path/f'{sid}.mp4';path.write_bytes(b'test-fixture')
    monkeypatch.setattr(appmod,'UPLOADS',tmp_path)
    put_session(id=sid,kind='video',status='uploaded',stored_filename=path.name,filename='demo.mp4',duration=3)
    monkeypatch.setattr(appmod,'ai_check',lambda value:value)
    monkeypatch.setattr(appmod.scheduler,'snapshot',lambda:{'queued':1,'running':0})
    with appmod.app.test_client() as client:
        response=client.post('/api/os-lab/run',json={'session_ids':[sid],'provider':'ollama','workers':1})
    assert response.status_code==409
    assert 'đang chạy hoặc chờ' in response.get_json()['error']
