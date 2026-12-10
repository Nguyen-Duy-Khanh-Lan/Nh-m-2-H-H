"""Regression tests for observed local visual actions; no synthetic result in production."""
import cv2
import numpy as np
import pytest
import ollama_engine as oe


def create_activity_video(path, fps=8, seconds=8):
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*'MJPG'), fps, (160, 100))
    if not writer.isOpened():
        pytest.skip('Video codec unavailable')
    for idx in range(fps * seconds):
        frame = np.zeros((100, 160, 3), np.uint8)
        x = 15 + ((idx - 4 * fps) * 4 if idx >= 4 * fps else 0)
        cv2.rectangle(frame, (max(0, min(138, x)), 35), (min(159, max(0, x) + 20), 62), (255, 255, 255), -1)
        writer.write(frame)
    writer.release()


def test_focused_recheck_uses_actual_frames_with_time(tmp_path):
    path = tmp_path / 'action.avi'
    create_activity_video(path)
    samples = oe._focused_empty_window_frames(path, 0, 8)
    assert len(samples) == 4
    assert min(row['t'] for row in samples) >= 3.8
    assert max(row['t'] for row in samples) <= 8
    assert all(row['jpeg'].startswith(b'\xff\xd8') for row in samples)


def test_empty_original_can_be_recovered_using_real_focused_frames(tmp_path,monkeypatch):
    path = tmp_path / 'action.avi'
    create_activity_video(path)
    monkeypatch.setenv('OLLAMA_WINDOW_SECONDS','8')
    monkeypatch.setenv('OLLAMA_VIDEO_FRAMES','4')
    calls=[]
    def chat(prompt,images=None,structured=True,schema=None):
        calls.append((schema,images,prompt))
        if schema == oe.OBSERVATION_SCHEMA:
            assert len(images) == 4
            assert 'thời điểm' in prompt
            return {'observations':[{'start_time':4.0,'end_time':4.0,
             'subject':'Đối tượng','behavior':'Đang di chuyển',
             'description':'Vị trí hình dạng thay đổi rõ.', 'evidence':'Các ảnh thật ghi vị trí khác nhau.',
             'visible_expression':'Không nhìn rõ mặt'}]}
        if schema == oe.CLASSIFICATION_SCHEMA:
            return {'assignments':[{'category':'sport','risk_status':'normal',
                'classification_reason':'Hành động di chuyển quan sát được',
                'expression_code':'BC02'}]}
        return {'summary':'Ảnh rời rạc','events':[],'people_count':0,'limitations':'Ảnh mẫu'}
    monkeypatch.setattr(oe,'_chat',chat)
    result=oe.analyze_video(path,8)
    assert result['event_count']==1
    assert result['events'][0]['category']=='sport'
    assert 'expression_code' not in result['events'][0]
    assert result['events'][0]['start_time']==4.0
    assert result['analysis_completeness']=='complete'
    assert result['window_diagnostics'][0]['focused_recheck'] is True
    assert len(calls)==3


def test_no_evidence_means_no_forced_classification(monkeypatch):
    monkeypatch.setattr(oe,'sample_video_windows',lambda *args, **kwargs:[{'start':0,'end':4,
      'samples':[{'t':0,'jpeg':b'a'},{'t':4,'jpeg':b'b'}]}])
    def chat(prompt, images=None, structured=True, schema=None):
        if schema == oe.OBSERVATION_SCHEMA:
            return {'observations': []}
        return {'summary':'Không đủ rõ','people_count':0,'events':[],'limitations':'Ảnh thiếu bằng chứng'}
    monkeypatch.setattr(oe,'_chat',chat)
    result=oe.analyze_video('no-source-video',4)
    assert result['event_count']==0
    assert result['analysis_completeness']=='no_events'
    assert 'CHƯA nhận diện được' in result['analysis_limitations']


def test_recovery_timestamps_respect_window_offset(monkeypatch):
    samples=[{'t':6.0,'jpeg':b'a'},{'t':7.0,'jpeg':b'b'}]
    def chat(prompt,images=None,structured=True,schema=None):
        if schema == oe.OBSERVATION_SCHEMA:
            assert '6.0s' in prompt
            return {'observations':[{'start_time':6.0,'end_time':6.0,
              'subject':'người','behavior':'đọc sách','description':'đang đọc sách',
              'evidence':'mở sách trước mắt','visible_expression':''}]}
        return {'assignments':[{'category':'work','risk_status':'normal'}]}
    monkeypatch.setattr(oe,'_chat',chat)
    answer=oe._recover_empty_window(samples,8,{},window_start=0)
    assert answer[0]['start_time']==6.0


def test_original_answer_never_assigns_expression_if_face_is_unseen(monkeypatch):
    monkeypatch.setattr(oe,'sample_video_windows',lambda *args, **kwargs:[{'start':0,'end':3,
      'samples':[{'t':0,'jpeg':b'a'},{'t':2,'jpeg':b'b'}]}])
    def model(prompt,images=None,structured=True,schema=None):
        return {'summary':'Một người làm việc','people_count':1,'limitations':'Ảnh mẫu',
                'events':[{'start_time':0,'end_time':1,'subject':'Người 1',
                  'behavior':'Đang viết', 'category':'work','risk_status':'normal',
                  'description':'Tay cầm bút trên giấy','evidence':'Bút và giấy nhìn thấy rõ',
                  'visible_expression':'Không nhìn rõ mặt', 'expression_code':'BC02'}]}
    monkeypatch.setattr(oe,'_chat',model)
    result=oe.analyze_video('unneeded.avi',3)
    assert result['event_count']==1
    assert result['category_stats']['work']==1
    assert 'expression_stats' not in result
    assert 'expression_code' not in result['events'][0]


def test_observation_context_retry_uses_smaller_real_images(monkeypatch):
    image = np.zeros((540, 720, 3), np.uint8)
    ok, data = cv2.imencode('.jpg', image)
    assert ok
    samples=[{'t':0,'jpeg':data.tobytes()},{'t':2,'jpeg':data.tobytes()}]
    calls=[]
    def model(prompt,images=None,structured=True,schema=None):
        calls.append((schema, images))
        if schema == oe.OBSERVATION_SCHEMA:
            if len(calls)==1:
                raise oe.AIError('context','context exceeded')
            assert len(images)==2
            assert max(len(x) for x in images) < len(data.tobytes())
            return {'observations':[{'start_time':0,'end_time':0,
                'subject':'Người','behavior':'Ăn','description':'Đang cầm thức ăn',
                'evidence':'Vật đưa gần miệng','visible_expression':'Không nhìn rõ mặt'}]}
        return {'assignments':[{'category':'normal','risk_status':'normal'}]}
    monkeypatch.setattr(oe,'_chat',model)
    diagnostics={}
    events=oe._recover_empty_window(samples,3,diagnostics)
    assert len(events)==1
    assert events[0]['category']=='normal'
    assert diagnostics['observation_context_retries']==1
    assert len(calls)==3
