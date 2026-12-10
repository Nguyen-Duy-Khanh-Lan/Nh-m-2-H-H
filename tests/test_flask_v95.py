import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import pytest
pytest.importorskip('flask')


def test_v95_routes_and_reports(tmp_path,monkeypatch):
    import data_store,app
    monkeypatch.setattr(data_store,'DB_PATH',tmp_path/'v95_flask.db')
    data_store.init_db()
    sid='e'*32
    data_store.put_session(id=sid,kind='video',status='completed',duration=10,stored_filename=f'{sid}.mp4',filename='demo.mp4')
    data_store.update_session(sid,analysis={'provider':'gemini','events':[{'start_time':1,'end_time':4,'category':'sport','behavior':'đánh bóng','risk_status':'review'}]})
    client=app.app.test_client()
    assert client.get('/history').status_code==200
    r=client.get(f'/api/evaluation/{sid}');assert r.status_code==200 and r.json['metrics'] is None
    assert client.get(f'/api/evaluation/{sid}/export.csv').status_code==409
    payload={'complete':True,'events':[{'start_time':1,'end_time':4,'category':'sport','behavior':'chơi thể thao','alert':False}]}
    assert client.post(f'/api/evaluation/{sid}/ground-truth',json={'complete':False,'events':[]}).status_code==400
    r=client.post(f'/api/evaluation/{sid}/ground-truth',json=payload)
    assert r.status_code==200 and r.json['metrics']['event']['tp']==1
    assert r.json['metrics']['alerts']['false_alerts']==1
    assert client.get(f'/api/evaluation/{sid}/export.csv').status_code==200
    assert client.get(f'/api/evaluation/{sid}/export.json').status_code==200
    assert client.get('/api/evaluation/overview').json['labeled_sessions']>=1
    assert client.delete(f'/api/session/{sid}').status_code==200
    assert data_store.get_ground_truth(sid) is None
