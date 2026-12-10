"""Run these on Windows after installing requirements.txt. No API or webcam usage."""
from pathlib import Path
import sys
import pytest
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
pytest.importorskip('flask')


def test_v94_real_api_analytics_and_operator_decisions(tmp_path,monkeypatch):
    import data_store
    import app
    monkeypatch.setattr(data_store,'DB_PATH',tmp_path/'v94_test.sqlite3')
    data_store.init_db()
    sid='a'*32
    data_store.put_session(id=sid,kind='camera',status='completed',filename='Phiên test',stored_filename=f'{sid}.mp4',duration=20,size_bytes=1234)
    data_store.update_session(sid,analysis={'summary':'TEST ONLY','events':[
        {'behavior':'Một người chạy','start_time':2,'end_time':5,'category':'sport','risk_status':'review','verified':False},
    ],'event_count':1,'review_count':1})
    client=app.app.test_client()
    r=client.get('/api/analytics/overview')
    assert r.status_code==200
    data=r.get_json()
    assert data['total_events']==1
    assert data['risk_counts']['review']==1
    assert data['category_counts']['sport']==1
    assert data['recorded_camera_sessions']==1
    assert client.post(f'/api/session/{sid}/event/0/decision',json={'decision':'wrong'}).status_code==400
    r=client.post(f'/api/session/{sid}/event/0/decision',json={'decision':'false_positive'})
    assert r.status_code==200
    stored=client.get(f'/api/session/{sid}').get_json()['session']['analysis']['events'][0]
    assert stored['review_decision']=='false_positive' and stored['verified'] is True
    assert client.get('/api/analytics/overview').get_json()['decisions']['false_positive']==1
    assert client.get('/api/review/overview').get_json()['items'][0]['review_decision']=='false_positive'
    r=client.get('/api/system')
    assert r.status_code==200 and r.get_json()['storage']['free_bytes']>=0
    assert client.post(f'/api/session/{sid}/event/0/decision',json={'decision':'unreviewed'}).status_code==200
    stored=data_store.get_session(sid)['analysis']['events'][0]
    assert 'review_decision' not in stored and stored['verified'] is False
