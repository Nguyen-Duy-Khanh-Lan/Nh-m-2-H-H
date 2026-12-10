"""Real-frame and schema regressions; fake model replies are confined to tests."""
from pathlib import Path
from unittest.mock import patch
import json
import pytest
import ollama_engine
import ai_router
from classification_v10 import BEHAVIOR_GROUPS


def real_samples():
    return [{'t':0.0,'jpeg':b'jpeg0'},{'t':1.0,'jpeg':b'jpeg1'},{'t':2.0,'jpeg':b'jpeg2'}]


def test_empty_result_rechecked_then_assigned_only_to_fixed_five(monkeypatch):
    observed=[]
    def model(prompt,images=None,structured=True,schema=None):
        observed.append((schema,images,prompt))
        if schema==ollama_engine.OBSERVATION_SCHEMA:
            return {'observations':[{
                'start_time':0.0,'end_time':2.0,'subject':'Người 1','behavior':'Chạy bộ',
                'description':'Người đổi vị trí trong những ảnh mẫu.','evidence':'Vị trí khác nhau.',
                'visible_expression':'Không nhìn rõ mặt.'}]}
        if schema==ollama_engine.CLASSIFICATION_SCHEMA:
            return {'assignments':[{'category':'sport','risk_status':'normal',
                                   'classification_reason':'Di chuyển là hoạt động chính.',
                                   'expression_code':'BC02'}]}
        raise AssertionError('unexpected model mode')
    monkeypatch.setattr(ollama_engine,'_chat',model)
    details={}
    answer=ollama_engine._recover_empty_window(real_samples(),3.0,details)
    assert len(answer)==1
    assert answer[0]['category']=='sport'
    assert 'expression_code' not in answer  # invisible face cannot become "happy"
    assert answer[0]['description'].startswith('Người đổi vị trí')
    assert details['recovered_events']==1
    assert observed[0][1]==[b'jpeg0',b'jpeg1',b'jpeg2']
    assert observed[1][1] is None


def test_label_beyond_five_cannot_reach_saved_events(monkeypatch):
    def model(prompt,images=None,structured=True,schema=None):
        if schema==ollama_engine.OBSERVATION_SCHEMA:
            return {'observations':[{'start_time':0,'end_time':1,'subject':'Người 1',
                     'behavior':'Ném bóng','description':'Một người cầm bóng và ném.',
                     'evidence':'Bóng ở vị trí khác nhau.','visible_expression':''}]}
        return {'assignments':[{'category':'unknown_other','risk_status':'normal',
                                'classification_reason':'Không rõ.'}]}
    monkeypatch.setattr(ollama_engine,'_chat',model)
    result=ollama_engine._recover_empty_window(real_samples(),3,{})
    assert result==[]
    assert len(BEHAVIOR_GROUPS)==5


def test_malformed_timestamps_and_empty_visual_evidence_rejected(monkeypatch):
    monkeypatch.setattr(ollama_engine,'_chat',lambda *args,**kwargs: {
       'observations':[{'start_time':8,'end_time':9,'behavior':'Chạy',
                        'description':'Chạy nhanh', 'evidence':'Ảnh'}]})
    assert ollama_engine._recover_empty_window(real_samples(),3,{})==[]


def test_visual_question_uses_original_frames_and_limits_claim(monkeypatch,tmp_path):
    path=tmp_path/'session.mp4';path.write_bytes(b'placeholder for test')
    monkeypatch.setattr(ollama_engine,'sample_video',lambda p,count=None:real_samples())
    seen=[]
    def model(prompt,images=None,structured=True,schema=None):
        seen.append((prompt,images,structured))
        return 'Có hai người trong các ảnh.'
    monkeypatch.setattr(ollama_engine,'_chat',model)
    result=ollama_engine.ask_grounded({'summary':'Không rõ','people_count':0,'events':[]},
                                    'Có bao nhiêu người trong video?',video_path=path)
    assert 'hai người' in result
    assert '3 ảnh mẫu' in result
    assert seen[0][1] == [b'jpeg0',b'jpeg1',b'jpeg2']
    assert seen[0][2] is False


def test_text_qa_reads_people_count_without_video(monkeypatch):
    seen=[]
    monkeypatch.setattr(ollama_engine,'_chat',lambda prompt,**kw:(seen.append(prompt) or 'Đã có dữ liệu.'))
    answer=ollama_engine.ask_grounded({'people_count':2,'summary':'Hai người','events':[]},
                                      'Tóm tắt kết quả')
    assert answer=='Đã có dữ liệu.'
    assert '"people_count": 2' in seen[0]


def test_video_qa_context_reduces_real_frames_only(monkeypatch,tmp_path):
    path=tmp_path/'session.mp4';path.write_bytes(b'x')
    monkeypatch.setattr(ollama_engine,'sample_video',lambda *a,**kw:real_samples())
    count=[]
    def model(prompt,images=None,structured=True,schema=None):
        count.append(len(images))
        if len(images)>1:raise ollama_engine.AIError('context','too large')
        return 'Có người trong ảnh.'
    monkeypatch.setattr(ollama_engine,'_chat',model)
    answer=ollama_engine.ask_grounded({},'Có bao nhiêu người?',video_path=path)
    assert count==[3,2,1]
    assert '1 ảnh mẫu' in answer


def test_local_video_path_is_not_passed_to_gemini(monkeypatch):
    seen=[]
    monkeypatch.setattr(ai_router.gemini_engine,'ask_grounded',lambda a,q:(seen.append((a,q)) or 'cloud text'))
    assert ai_router.ask_grounded({},'câu hỏi',provider='gemini',video_path='/nonexistent')=='cloud text'
    assert seen==[({},'câu hỏi')]


def test_os_experiment_choices_are_controls_not_fake_measurements():
    root=Path(__file__).resolve().parents[1]
    html=(root/'templates/os_lab.html').read_text(encoding='utf-8')
    js=(root/'static/js/os-lab.js').read_text(encoding='utf-8')
    # V11.3 replaced manual A/B presets with one-click sequential real-AI runs.
    for name in ('os-study-mode','os-batch-start','os-mode-compare','os-mode-quick'):
        assert 'id="'+name+'"' in html
        assert name in js
    assert 'Math.random(' not in js
    assert "/api/os-lab/batch/start" in js
    assert 'confirm_real_ai:true' in js


def test_empty_windows_have_explicit_not_observed_status(monkeypatch):
    monkeypatch.setattr(ollama_engine, 'sample_video_windows', lambda *a,**kw:[{
        'start':0,'end':3,'samples':real_samples()}])
    def model(prompt,images=None,structured=True,schema=None):
        if schema==ollama_engine.OBSERVATION_SCHEMA:
            return {'observations':[]}
        return {'summary':'Không quan sát rõ', 'people_count':0,'events':[], 'limitations':'Ảnh mẫu'}
    monkeypatch.setattr(ollama_engine,'_chat',model)
    result=ollama_engine.analyze_video('ignored.avi',3)
    assert result['analysis_completeness']=='no_events'
    assert result['event_count']==0
    assert 'không có hoạt động' in result['analysis_limitations']
    assert result['observation_rechecks']==1
