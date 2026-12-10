"""V11.8 regression: no fabricated observations and less-cluttered lab consent."""
from pathlib import Path

import cv2
import numpy as np
import pytest

import ollama_engine

ROOT = Path(__file__).resolve().parents[1]


def samples():
    return [{'t': 0.0, 'jpeg': b'jpeg-a'}, {'t': 1.0, 'jpeg': b'jpeg-b'},
            {'t': 2.0, 'jpeg': b'jpeg-c'}]


def test_empty_video_does_not_promote_unverified_scene_description(monkeypatch):
    monkeypatch.setenv('OLLAMA_FOCUSED_RECHECK', '0')
    monkeypatch.setattr(ollama_engine, 'sample_video_windows', lambda path: [
        {'start': 0, 'end': 3, 'samples': samples()}])
    def model(prompt, images=None, structured=True, schema=None):
        if schema is ollama_engine.OBSERVATION_SCHEMA:
            return {'observations': []}
        return {'summary': 'Người dùng máy hút bụi và trẻ em đang chơi.',
                'people_count': 2, 'limitations': 'Ảnh cách nhau 1 giây', 'events': []}
    monkeypatch.setattr(ollama_engine, '_chat', model)
    result = ollama_engine.analyze_video('not-needed.mp4', duration=3)
    assert result['analysis_completeness'] == 'no_events'
    assert result['event_count'] == 0
    assert 'máy hút bụi' not in result['summary']
    assert 'Chưa xác nhận' in result['summary']


def test_video_events_summary_contains_only_accepted_actions(monkeypatch):
    monkeypatch.setattr(ollama_engine, 'sample_video_windows', lambda path: [
        {'start': 0, 'end': 3, 'samples': samples()}])
    def model(prompt, images=None, structured=True, schema=None):
        return {'summary': 'Cảnh tưởng tượng ngoài khung hình.', 'people_count': 1,
                'limitations': 'Ảnh rời rạc', 'events': [{
                  'start_time': 1, 'end_time': 1, 'subject': 'Người 1',
                  'behavior': 'Cầm sách', 'category': 'work', 'risk_status': 'normal',
                  'description': 'Một người cầm sách', 'evidence': 'Ảnh 2 có cuốn sách',
                  'visible_expression': 'Không nhìn rõ mặt'}]}
    monkeypatch.setattr(ollama_engine, '_chat', model)
    result = ollama_engine.analyze_video('unused', duration=3)
    assert result['event_count'] == 1
    assert 'Cầm sách' in result['summary']
    assert 'tưởng tượng' not in result['summary']
    assert 'expression_code' not in result['events'][0]


def test_camera_gets_one_bounded_recheck_on_empty_results(monkeypatch):
    seen = []
    def model(prompt, images=None, structured=True, schema=None):
        seen.append(schema)
        if schema is ollama_engine.OBSERVATION_SCHEMA:
            return {'observations': [{
                'start_time': 1.0, 'end_time': 1.0, 'subject': 'Người',
                'behavior': 'Cầm sách', 'description': 'Người cầm sách trong ảnh',
                'evidence': 'Ảnh 2: cuốn sách trong tay', 'visible_expression': 'Không có khuôn mặt'}]}
        if schema is ollama_engine.CLASSIFICATION_SCHEMA:
            return {'assignments': [{
                'category': 'work', 'risk_status': 'normal',
                'classification_reason': 'Thao tác với sách', 'expression_code': 'BC02'}]}
        return {'summary': 'Không rõ', 'people_count': 1, 'limitations': 'Ảnh mẫu', 'events': []}
    monkeypatch.setattr(ollama_engine, '_chat', model)
    result = ollama_engine.analyze_camera(samples())
    assert len(seen) == 3
    assert result['analysis_completeness'] == 'complete'
    assert result['event_count'] == 1
    assert result['events'][0]['category'] == 'work'
    assert 'expression_code' not in result['events'][0]


def test_camera_without_evidence_is_not_claimed_as_success(monkeypatch):
    def model(prompt, images=None, structured=True, schema=None):
        if schema is ollama_engine.OBSERVATION_SCHEMA:
            return {'observations': []}
        return {'summary': 'Có người đang chạy', 'people_count': 1,
                'limitations': 'Mờ', 'events': []}
    monkeypatch.setattr(ollama_engine, '_chat', model)
    result = ollama_engine.analyze_camera(samples())
    assert result['event_count'] == 0
    assert result['analysis_completeness'] == 'no_events'
    assert 'Có người đang chạy' not in result['summary']


def test_recheck_classification_retries_only_observed_rows(monkeypatch):
    call_count = {'labels': 0}
    def model(prompt, images=None, structured=True, schema=None):
        if schema is ollama_engine.OBSERVATION_SCHEMA:
            return {'observations': [{
                'start_time': 0.0, 'end_time': 0.0, 'subject': 'Người',
                'behavior': 'Cầm sách', 'description': 'Cầm sách',
                'evidence': 'Ảnh 1: cầm sách', 'visible_expression': 'Không rõ'}]}
        call_count['labels'] += 1
        if call_count['labels'] == 1:
            return {'assignments': []}
        return {'assignments': [{'category': 'work', 'risk_status': 'normal',
                                 'classification_reason': 'Cầm sách'}]}
    monkeypatch.setattr(ollama_engine, '_chat', model)
    diag = {}
    result = ollama_engine._recover_empty_window(samples(), 3, diag)
    assert len(result) == 1
    assert result[0]['category'] == 'work'
    assert diag['classification_retries'] == 1
    assert call_count['labels'] == 2


def test_focused_sampling_penalizes_a_hard_scene_cut(tmp_path):
    path = tmp_path / 'edited.avi'
    fps = 6
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*'MJPG'), fps, (96, 72))
    if not writer.isOpened():
        pytest.skip('MJPG writer unsupported')
    # Earlier half has moderate changes; later half contains a sharp edit.
    for i in range(48):
        if i < 24:
            shade = (i * 3) % 85
        elif i < 36:
            shade = 0
        else:
            shade = 250
        frame = np.full((72, 96, 3), shade, dtype=np.uint8)
        writer.write(frame)
    writer.release()
    chosen = ollama_engine._focused_empty_window_frames(path, 0, 8, 4)
    assert len(chosen) >= 2
    assert max(frame['t'] for frame in chosen) <= 4.2


def test_lab_removes_persistent_confirmation_but_asks_before_cloud():
    html = (ROOT / 'templates/os_lab.html').read_text(encoding='utf-8')
    js = (ROOT / 'static/js/os-lab.js').read_text(encoding='utf-8')
    assert 'os-confirm-ai' not in html
    assert 'os-confirm-cloud' not in html
    assert 'id="os-run-estimate"' in html and 'id="os-run-estimate" class="os-run-estimate compact" hidden' in html
    assert '<details id="os-repeat-box"' in html
    assert 'window.confirm(' in js
    assert 'confirm_real_ai:true' in js
    assert 'confirm_cloud:isCloud()&&cloudApproved' in js
