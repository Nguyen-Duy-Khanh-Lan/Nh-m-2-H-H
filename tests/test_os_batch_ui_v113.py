"""Static regressions for V11.3 screen and API boundary; no fake production data."""
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]

def test_experiment_workflow_and_old_features():
    html=(ROOT/'templates/os_lab.html').read_text(encoding='utf-8')
    js=(ROOT/'static/js/os-lab.js').read_text(encoding='utf-8')
    for control in ('os-study-mode','os-video-short','os-video-long','os-batch-start',
                    'os-mode-quick','os-start','os-batch-progress','os-batch-comparison',
                    'os-export-samples','os-export-jobs','os-compare','os-batch-cancel'):
        assert 'id="'+control+'"' in html
    assert 'confirm_real_ai:true' in js
    assert "'/api/os-lab/batch/start'" in js
    assert 'Tải CSV A/B' in js
    assert 'window.confirm(' in js and 'confirm_cloud:isCloud()&&cloudApproved' in js
    assert '4. Nhận xét từ số liệu' not in html
    assert '5. Trả lời câu hỏi nghiên cứu' not in html


def test_batch_routes_block_external_start_and_do_not_use_random_data():
    app=(ROOT/'app.py').read_text(encoding='utf-8')
    js=(ROOT/'static/js/os-lab.js').read_text(encoding='utf-8')
    batch=(ROOT/'os_lab_batch.py').read_text(encoding='utf-8')
    assert "@app.post('/api/os-lab/batch/start')" in app
    assert "@app.get('/api/os-lab/batch/<batch_id>/comparison.csv')" in app
    assert "request.remote_addr not in ('127.0.0.1','::1')" in app
    assert 'batch_controller.reserved_session_ids()' in app
    assert 'Math.random(' not in js
    assert 'import random' not in batch
    assert 'deepcopy(plan)' in batch
    assert "self._stop" in batch
