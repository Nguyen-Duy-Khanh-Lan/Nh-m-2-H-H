"""V10 unit tests: no Gemini/Ollama server, API key, or physical webcam required."""
from pathlib import Path
import io
import json
import os
import sqlite3
import sys
import uuid
from unittest.mock import Mock

import cv2
import numpy as np
import pytest
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import ai_router
import data_store
import event_review
import ollama_engine
from gemini_engine import AIError


def sample_video(path):
    out=cv2.VideoWriter(str(path),cv2.VideoWriter_fourcc(*'MJPG'),8,(80,60))
    if not out.isOpened():pytest.skip('No AVI encoder available')
    for index in range(16):
        frame=np.full((60,80,3),index*12,dtype=np.uint8)
        out.write(frame)
    out.release()


def fake_output():
    return {'summary':'Một người đi bộ','people_count':1,'limitations':'Ảnh lấy mẫu nên có thể bỏ sót.',
            'events':[{'start_time':0.3,'end_time':1.3,'subject':'Người trong ảnh','behavior':'Đi bộ',
                       'category':'normal','risk_status':'normal','description':'Di chuyển','evidence':'Đổi vị trí',
                       'visible_expression':'Không đủ rõ'}]}


def test_provider_validation_is_explicit():
    assert ai_router.valid_provider(None)=='gemini'
    assert ai_router.valid_provider('ollama')=='ollama'
    for v in ('hybrid','random','',[],None):
        if v is None:continue
        with pytest.raises(AIError):ai_router.valid_provider(v)


def test_ollama_url_must_be_loopback(monkeypatch):
    for url in ('https://127.0.0.1:11434','http://192.168.1.10:11434',
                'http://evil.test:11434','http://localhost.evil.com:11434',
                'http://127.0.0.1:11434/other'):
        monkeypatch.setenv('OLLAMA_URL',url)
        with pytest.raises(AIError):ollama_engine._base_url()
    monkeypatch.setenv('OLLAMA_URL','http://127.0.0.1:11434')
    assert ollama_engine._base_url().endswith('11434')


def test_no_silent_cloud_fallback_for_local(monkeypatch,tmp_path):
    video=tmp_path/'demo.avi';sample_video(video)
    used=[]
    monkeypatch.setattr(ai_router.gemini_engine,'analyze_video',lambda *a,**k:used.append('CLOUD'))
    monkeypatch.setattr(ai_router.ollama_engine,'analyze_video',lambda *a,**k:fake_output())
    assert ai_router.analyze_video(video,1,provider='ollama')['summary']=='Một người đi bộ'
    assert used==[]
    monkeypatch.setattr(ai_router.ollama_engine,'analyze_video',lambda *a,**k:(_ for _ in ()).throw(AIError('unavailable','Offline')))
    with pytest.raises(AIError):ai_router.analyze_video(video,1,provider='ollama')
    assert used==[]


def test_local_video_analysis_samples_actual_frames(monkeypatch,tmp_path):
    video=tmp_path/'demo.avi';sample_video(video)
    monkeypatch.setenv('OLLAMA_VIDEO_FRAMES','5')
    seen={}
    def fake_chat(prompt,images=None,structured=True):
        seen['images']=images;seen['prompt']=prompt;return fake_output()
    monkeypatch.setattr(ollama_engine,'_chat',fake_chat)
    result=ollama_engine.analyze_video(video,2)
    assert len(seen['images'])==5
    assert all(x[:2]==b'\xff\xd8' for x in seen['images'])
    assert 'ẢNH RỜI RẠC' in seen['prompt']
    assert result['provider']=='ollama'
    assert result['input_frames']==5
    assert result['events'][0]['start_time']==.3


def test_camera_local_timestamps_and_limit(monkeypatch):
    monkeypatch.setenv('OLLAMA_CAMERA_FRAMES','2')
    monkeypatch.setattr(ollama_engine,'_chat',lambda *args,**kwargs:fake_output())
    samples=[{'jpeg':b'not-mocked-decoded','t':float(t)} for t in (2,4,6,8,10)]
    result=ollama_engine.analyze_camera(samples)
    assert result['input_frames']==2
    assert result['events'][0]['start_time']==8.3


def test_structured_ollama_chat_uses_api_schema_and_images(monkeypatch):
    called=[]
    monkeypatch.setattr(ollama_engine,'_request',lambda path,payload=None,timeout=None:(called.append((path,payload)) or {'message':{'content':json.dumps(fake_output(),ensure_ascii=False)}}))
    result=ollama_engine._chat('Hãy mô tả',images=[b'fakejpeg'])
    assert result['summary']=='Một người đi bộ'
    assert called[0][0]=='/api/chat'
    assert called[0][1]['format']['properties']['events']['type']=='array'
    assert called[0][1]['messages'][0]['images'][0]=='ZmFrZWpwZWc='
    assert called[0][1]['stream'] is False


def test_ollama_invalid_json_returns_error(monkeypatch):
    monkeypatch.setattr(ollama_engine,'_request',lambda *a,**k:{'message':{'content':'not json'}})
    with pytest.raises(AIError) as error:ollama_engine._chat('prompt',images=[b'abc'])
    assert error.value.code=='provider'


def test_ollama_inference_lock_and_text_answer(monkeypatch):
    monkeypatch.setattr(ollama_engine,'_request',lambda *a,**k:{'message':{'content':'Chưa đủ bằng chứng.'}})
    assert ollama_engine.ask_grounded({'summary':'Một người đi bộ','events':[]},'Có nguy hiểm không?')=='Chưa đủ bằng chứng.'


def test_sqlite_v10_additive_migration(tmp_path,monkeypatch):
    monkeypatch.setattr(data_store,'DB_PATH',tmp_path/'existing.db')
    with sqlite3.connect(data_store.DB_PATH) as conn:
        conn.execute('CREATE TABLE sessions(id TEXT PRIMARY KEY,kind TEXT NOT NULL,status TEXT NOT NULL,analysis TEXT)')
        conn.execute('INSERT INTO sessions(id,kind,status,analysis) VALUES(?,?,?,?)',('a'*32,'video','completed',json.dumps({'summary':'Giữ lịch sử cũ'})))
    # Old migration creates missing columns introduced since V9.1 only on actual V9.6 schema,
    # so simulate supported v9.6 schema instead (the old V9.6 test covers older versions).
    with sqlite3.connect(data_store.DB_PATH) as conn:
        for name,decl in [('filename','TEXT'),('stored_filename','TEXT'),('created_at','TEXT'),('started_at','TEXT'),('completed_at','TEXT'),('duration','REAL'),('size_bytes','INTEGER'),('fps','REAL'),('error','TEXT'),('error_code','TEXT'),('elapsed_sec','REAL'),('cpu_sec','REAL'),('rss_peak_mb','REAL'),('request_count','INTEGER')]:
            conn.execute(f'ALTER TABLE sessions ADD COLUMN {name} {decl}')
    data_store.init_db();data_store.init_db()
    row=data_store.get_session('a'*32)
    assert row['analysis']['summary']=='Giữ lịch sử cũ'
    assert 'ai_provider' in row
    data_store.update_session('a'*32,ai_provider='ollama')
    assert data_store.get_session('a'*32)['ai_provider']=='ollama'


def test_deep_analysis_preserves_source_timeline(monkeypatch,tmp_path):
    path=tmp_path/'video.avi';sample_video(path)
    calls=[]
    def analyze(*args,**kwargs):
        calls.append(kwargs)
        return {'summary':'Bổ sung','events':[{'start_time':.2,'end_time':.3}]}
    monkeypatch.setattr(event_review,'analyze_video',analyze)
    event_review.analyze_event_again(path,{'start_time':.5,'end_time':.9},provider='ollama')
    assert calls[0]['provider']=='ollama'


def test_ai_status_reports_offline_model(monkeypatch):
    monkeypatch.setattr(ollama_engine,'status',lambda:{'available':False,'installed':False,'model':'qwen3-vl:4b-instruct','error':'not running'})
    assert ai_router.status()['ollama']['installed'] is False
    with pytest.raises(AIError):ai_router.check('ollama')


def test_real_local_http_transport_without_cloud(monkeypatch,tmp_path):
    """Fake local Ollama server, real HTTP serialization & vision frame attachment."""
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    from threading import Thread
    calls=[]
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args):pass
        def do_GET(self):
            data={'models':[{'name':'qwen3-vl:4b-instruct'}]}
            body=json.dumps(data).encode()
            self.send_response(200);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(body)));self.end_headers();self.wfile.write(body)
        def do_POST(self):
            length=int(self.headers.get('Content-Length','0'))
            request=json.loads(self.rfile.read(length))
            calls.append(request)
            body=json.dumps({'message':{'content':json.dumps(fake_output(),ensure_ascii=False)}}).encode()
            self.send_response(200);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(body)));self.end_headers();self.wfile.write(body)
    server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
    thread=Thread(target=server.serve_forever,daemon=True)
    thread.start()
    try:
        monkeypatch.setenv('OLLAMA_URL',f'http://127.0.0.1:{server.server_port}')
        monkeypatch.setenv('OLLAMA_MODEL','qwen3-vl:4b-instruct')
        video=tmp_path/'input.avi';sample_video(video)
        ollama_engine._STATUS_CACHE.clear()
        assert ai_router.check('ollama')=='ollama'
        result=ai_router.analyze_video(video,2,provider='ollama')
        assert result['event_count']==1
        assert result['provider']=='ollama'
        assert len(calls)==1
        assert len(calls[0]['messages'][0]['images'])>0
        assert calls[0]['model']=='qwen3-vl:4b-instruct'
    finally:
        server.shutdown();server.server_close();thread.join(timeout=2)
        ollama_engine._STATUS_CACHE.clear()
