"""Run on the user's Python environment after installing Flask requirements."""
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import pytest
pytest.importorskip('flask')


def test_performance_routes_and_export(tmp_path,monkeypatch):
    import data_store,app
    monkeypatch.setattr(data_store,'DB_PATH',tmp_path/'test_perf.sqlite3')
    data_store.init_db()
    sid='b'*32
    data_store.put_session(id=sid,kind='video',status='completed',
                           filename='demo.mp4',queued_at='2026-10-28T01:00:00+00:00',
                           started_at='2026-10-28T01:00:01+00:00',
                           queue_wait_sec=1.0,elapsed_sec=2.5,cpu_sec=.3,rss_peak_mb=80)
    client=app.app.test_client()
    assert client.get('/dashboard').status_code==200
    result=client.get('/api/performance/overview')
    assert result.status_code==200
    assert result.json['video_jobs']['successful']==1
    assert result.json['queue_wait_sec']['average']==1.0
    csv=client.get('/api/performance/jobs.csv')
    assert csv.status_code==200
    assert b'queue_wait_sec' in csv.data
    monkeypatch.setattr(app,'BASE',tmp_path)
    assert client.get('/api/performance/benchmark/latest').json['available'] is False
