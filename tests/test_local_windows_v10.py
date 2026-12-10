"""Real frame extraction and deterministic stub AI, never fake data in the product."""
import json
from pathlib import Path

import cv2
import numpy as np
import pytest

import ollama_engine
from classification_v10 import validate_ai_labels
from analysis_core import normalize_result
from gemini_engine import AIError, SCHEMA


def make_video(path, duration=22, fps=5):
    out = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*'MJPG'), fps, (96,72))
    if not out.isOpened():
        pytest.skip('MJPG writer unavailable')
    for i in range(duration*fps):
        frame = np.full((72,96,3), (i*3)%255, dtype=np.uint8)
        out.write(frame)
    out.release()


def response(label='sport', start=1, end=3):
    return {'summary':'Người di chuyển trong hình', 'people_count':1,
        'limitations':'Chỉ có các ảnh mẫu.',
        'events':[{'start_time':start,'end_time':end,'subject':'Người 1',
           'behavior':'Đi bộ', 'category':label,'risk_status':'normal',
           'description':'Người bước sang bên phải qua các ảnh quan sát.',
           'evidence':'Vị trí thay đổi trong hai khung hình.',
           'visible_expression':'Không nhìn rõ mặt.'}]}


def test_video_22_seconds_is_analyzed_in_three_real_windows(tmp_path, monkeypatch):
    p=tmp_path/'moving.avi';make_video(p,22)
    monkeypatch.setenv('OLLAMA_WINDOW_SECONDS','8')
    monkeypatch.setenv('OLLAMA_VIDEO_FRAMES','3')
    calls=[]
    def chat(prompt,images=None,structured=True):
        calls.append((prompt,list(images)))
        return response()
    monkeypatch.setattr(ollama_engine,'_chat',chat)
    result=ollama_engine.analyze_video(p,duration=22)
    assert len(calls)==3
    assert [len(c[1]) for c in calls]==[3,3,3]
    assert all(frame.startswith(b'\xff\xd8') for _,images in calls for frame in images)
    assert [x['start_time'] for x in result['events']] == [1,9,17]
    assert [x['end_time'] for x in result['events']] == [3,11,19]
    assert result['window_count']==3
    assert result['processed_windows']==3
    assert result['input_frames']==9
    assert result['category_stats']['sport']==3
    assert result['events'][0]['description']=='Người bước sang bên phải qua các ảnh quan sát.'
    assert result['analysis_completeness']=='complete'


def test_context_is_reduced_only_inside_one_window(tmp_path,monkeypatch):
    p=tmp_path/'test.avi';make_video(p,16)
    monkeypatch.setenv('OLLAMA_WINDOW_SECONDS','8')
    monkeypatch.setenv('OLLAMA_VIDEO_FRAMES','3')
    seen=[]
    def chat(prompt,images=None,structured=True):
        seen.append((prompt,len(images)))
        if len(seen)<=2:
            raise AIError('context','ctx')
        return response()
    monkeypatch.setattr(ollama_engine,'_chat',chat)
    result=ollama_engine.analyze_video(p,16)
    assert [s[1] for s in seen]==[3,2,1,3]
    assert result['window_count']==2
    assert result['processed_windows']==1
    assert result['input_frames']==4
    assert result['analysis_completeness']=='partial'
    assert len(result['events'])==1
    assert result['events'][0]['start_time']==9
    assert '1/2' in result['analysis_limitations']


def test_json_invalid_retried_once_for_same_real_frames(tmp_path,monkeypatch):
    p=tmp_path/'test.avi';make_video(p,3)
    called=[]
    def chat(prompt,images=None,structured=True):
        called.append((prompt,len(images)))
        if len(called)==1:
            raise ollama_engine._InvalidJSONError('provider','not json')
        return response()
    monkeypatch.setattr(ollama_engine,'_chat',chat)
    result=ollama_engine.analyze_video(p,3)
    assert len(called)==2
    assert called[0][1]==called[1][1]
    assert 'YÊU CẦU THỬ LẠI' in called[1][0]
    assert result['json_retries']==1
    assert result['events'][0]['behavior_group']=='HV01'


def test_invalid_labels_do_not_get_reclassified_silently(tmp_path,monkeypatch):
    p=tmp_path/'test.avi';make_video(p,3)
    illegal=response(label='dancing')
    called=[]
    def chat(*a,**k):
        called.append(1)
        return illegal
    monkeypatch.setattr(ollama_engine,'_chat',chat)
    with pytest.raises(AIError, match='JSON|nhãn') as exc:
        ollama_engine.analyze_video(p,3)
    assert exc.value.code=='provider'
    assert len(called)==2
    assert set(SCHEMA['properties']['events']['items']['properties']['category']['enum']) == {'sport','work','normal','social','review'}
    assert 'expression_code' not in SCHEMA['properties']['events']['items']['properties']


def test_no_face_event_keeps_behavior_without_making_up_expression():
    assert validate_ai_labels(response())
    bad=response();bad['events'][0]['expression_code']='happy'
    assert validate_ai_labels(bad)  # extra legacy field is stripped during normalization
    assert 'expression_code' not in normalize_result(bad)['events'][0]


def test_json_reader_recovers_fenced_output_but_not_broken_object():
    assert ollama_engine._json_object('```json\n{"events": []}\n```') == {'events': []}
    assert ollama_engine._json_object('Đây là kết quả: {"summary":"abc","events":[]}') == {'summary':'abc','events':[]}
    with pytest.raises(ollama_engine._InvalidJSONError):
        ollama_engine._json_object('{"events": [}')


def test_very_long_video_rejected_instead_of_silently_truncated(tmp_path,monkeypatch):
    p=tmp_path/'test.avi';make_video(p,12)
    monkeypatch.setenv('OLLAMA_MAX_WINDOWS','1')
    with pytest.raises(AIError,match='vượt giới hạn'):
        ollama_engine.sample_video_windows(p,window_seconds=4)
