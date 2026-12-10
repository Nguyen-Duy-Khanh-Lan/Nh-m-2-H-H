"""V9.3 tests that need no API key, internet, webcam or Flask."""
from pathlib import Path
import sys
import time
import json
import sqlite3
import tempfile
import threading
import numpy as np
import cv2
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from live_recording import LiveRecorder
from event_review import extract_evidence, analyze_event_again
from data_store import init_db, put_session, update_session, get_session, mutate_analysis, delete_session
import data_store
import event_review

class FakeCamera:
    def __init__(self):self.callbacks=[]
    def add_frame_callback(self, cb):self.callbacks.append(cb)
    def remove_frame_callback(self, cb):self.callbacks.remove(cb)


def make_test_video(path,seconds=3,fps=10):
    writer=cv2.VideoWriter(str(path),cv2.VideoWriter_fourcc(*'mp4v'),fps,(160,120))
    assert writer.isOpened()
    for i in range(seconds*fps):
        frame=np.full((120,160,3),(i*7)%255,np.uint8)
        writer.write(frame)
    writer.release()


def test_live_recorder_writes_complete_video_independent_of_gemini(tmp_path):
    cam=FakeCamera()
    rec=LiveRecorder(cam,fps=10)
    rec.start('a'*32,tmp_path)
    base=time.monotonic()
    for i in range(30):
        frame=np.full((120,160,3),i*6,np.uint8)
        for cb in list(cam.callbacks):cb(frame,base+i*.1)
        time.sleep(.002)
    result=rec.stop()
    assert result['ok'],result
    assert result['duration']>=2.5,result
    assert result['size_bytes']>1000
    assert result['filename'].endswith(('.webm','.mp4'))
    assert (tmp_path/result['filename']).is_file()
    cap=cv2.VideoCapture(str(tmp_path/result['filename']))
    assert cap.isOpened()
    assert cap.get(cv2.CAP_PROP_FRAME_COUNT)>=25
    cap.release()
    assert not cam.callbacks


def test_clip_from_video_correct_duration(tmp_path):
    src=tmp_path/'original.mp4';out=tmp_path/'clip.mp4'
    make_test_video(src,seconds=8)
    a,b=extract_evidence(src,out,start=4.0,end=5.0,before=1,after=1)
    assert 2.8<=a<=3.2
    assert 5.8<=b<=6.2
    assert out.is_file() and out.stat().st_size>0


def test_second_pass_rebases_event_time(monkeypatch,tmp_path):
    src=tmp_path/'video.mp4';make_test_video(src,seconds=9)
    calls=[]
    def mock_analyze(clip,duration=0,focus=None):
        calls.append(clip)
        return {'summary':'Thấy một người di chuyển.','events':[{'start_time':1.0,'end_time':2.0}],
                'analysis_limitations':'Video rút gọn.'}
    monkeypatch.setattr(event_review,'analyze_video',mock_analyze)
    result=analyze_event_again(src,{'start_time':4,'end_time':5})
    assert result['events'][0]['start_time']==3.0
    assert result['events'][0]['end_time']==4.0
    assert 'thay thế' in result['note']
    assert len(calls)==1


def test_mutate_analysis_keeps_other_fields(tmp_path, monkeypatch):
    monkeypatch.setattr(data_store,'DB_PATH',tmp_path/'db.sqlite3')
    init_db();sid='a'*32
    put_session(id=sid,kind='video',status='completed')
    update_session(sid,analysis={'events':[{'verified':False,'behavior':'Chạy'}], 'summary':'abc'})
    mutate_analysis(sid,lambda a:a['events'][0].update(deep_analysis={'status':'queued'}))
    mutate_analysis(sid,lambda a:a['events'][0].update(verified=True))
    result=get_session(sid)['analysis']
    assert result['events'][0]['verified']
    assert result['events'][0]['deep_analysis']['status']=='queued'
    assert result['summary']=='abc'
    delete_session(sid)
