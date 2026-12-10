"""V11.4 UI regression checks; no network, user data, or AI calls."""
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
def load(rel):return (ROOT/rel).read_text(encoding='utf-8')
def test_history_still_has_5x5_without_viewer_rating():
    html=load('templates/history.html');js=load('static/js/v94.js')
    assert 'Đánh giá của người xem' not in html
    assert 'v94-decision-summary' not in html+js
    assert 'v94-category-bars' in html and 'v94-expression-bars' not in html
    assert 'Cảnh báo & bằng chứng' in html
    assert 'refreshAnalytics' in js

def test_system_monitor_is_live_only():
    html=load('templates/dashboard.html');js=load('static/js/app.js');base=load('templates/base.html')
    for hidden in ('v96-performance','v96-benchmark','v96-job-rows','compact-performance','system-jobs', 'So sánh số worker giải mã video', 'Đánh giá hiệu năng xử lý thực tế'):
        assert hidden not in html
    for required in ('cpu','ram','gpu-inline-live','vram-inline-live','queued','running','worker-limit','v94-recording-state','v115-chart','v115-process-cpu'):
        assert 'id="'+required+'"' in html
    assert "'/api/system'" in js  # sidebar health endpoint remains backward compatible
    assert "'/api/system/live'" in load('static/js/monitor-v11-5.js')
    assert "'/api/performance/overview'" not in js
    assert 'js/v96.js' not in base
    assert 'autopilot_panel.html' in html

def test_lab_and_server_functionality_preserved():
    html=load('templates/os_lab.html');app=load('app.py');base=load('templates/base.html')
    for required in ('os-batch-start','os-batch-progress','os-compare','os-mode-quick'):
        assert 'id="'+required+'"' in html
    assert "@app.post('/api/os-lab/batch/start')" in app
    assert "@app.get('/api/performance/overview')" in app  # compatibility, not System Monitor UI
    assert "filename='js/os-lab.js'" in base
