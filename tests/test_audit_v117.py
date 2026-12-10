"""Safe regression checks for the V11.7 reliability pass.

No camera access, Gemini API calls, real AI inference, or database mutation.
"""
from pathlib import Path
import re
from collections import Counter
from html.parser import HTMLParser

ROOT=Path(__file__).resolve().parents[1]


class IdCollector(HTMLParser):
    def __init__(self):
        super().__init__(); self.ids=[]
    def handle_starttag(self, tag, attrs):
        for name,value in attrs:
            if name=='id' and value is not None:self.ids.append(value)


def test_page_ids_are_unique_with_base_template():
    base=(ROOT/'templates/base.html').read_text(encoding='utf-8')
    for page in ('camera','analyze','history','dashboard','os_lab'):
        doc=base+(ROOT/'templates'/f'{page}.html').read_text(encoding='utf-8')
        collector=IdCollector();collector.feed(doc)
        repeated={key for key,n in Counter(collector.ids).items() if n>1}
        assert not repeated,(page,repeated)


def test_all_assets_referenced_in_base_exist():
    base=(ROOT/'templates/base.html').read_text(encoding='utf-8')
    for rel in re.findall(r"filename='([^']+)'",base):
        assert (ROOT/'static'/rel).is_file(),rel


def test_api_validates_json_and_rejects_foreign_origin():
    app=(ROOT/'app.py').read_text(encoding='utf-8')
    assert "@app.before_request" in app
    assert "Origin" in app and "request.host_url" in app
    assert "request.is_json" in app and "isinstance(request.get_json(silent=True), dict)" in app


def test_os_lab_does_not_show_a_completed_batch_under_another_study():
    js=(ROOT/'static/js/os-lab.js').read_text(encoding='utf-8')
    html=(ROOT/'templates/os_lab.html').read_text(encoding='utf-8')
    assert "const studyChanged=batch.study!==$('os-study-mode').value" in js
    assert "$('os-batch-comparison').hidden=true" in js
    assert "selectedRun=id;" in js and "runLoadSerial" in js
    assert 'id="os-run-subtitle" class="os-run-context"' in html


def test_local_ai_and_5x5_modules_still_present():
    for path in ('ollama_engine.py','gemini_engine.py','classification_v10.py',
                 'os_autopilot.py','os_lab_batch.py','system_telemetry.py'):
        assert (ROOT/path).is_file()
    assert 'observation_rechecks' in (ROOT/'ollama_engine.py').read_text(encoding='utf-8')


def test_second_instance_cannot_take_lock(tmp_path):
    # The lock protects a running instance even when a second process starts.
    import subprocess
    import sys
    import os
    from instance_guard import claim_instance
    first = claim_instance(tmp_path)
    try:
        root_literal = repr(str(tmp_path))
        code = ('from instance_guard import claim_instance, AlreadyRunningError; '
                'import sys; '
                f'claim_instance({root_literal}); sys.exit(0)')
        env = dict(os.environ)
        env['PYTHONPATH'] = str(ROOT)
        proc = subprocess.run([sys.executable, '-c', code], env=env,
                              capture_output=True, text=True, timeout=10)
        assert proc.returncode != 0
        assert 'AlreadyRunningError' in proc.stderr
    finally:
        first.close()
    second = claim_instance(tmp_path)
    second.close()


def test_single_instance_is_claimed_before_database_start():
    source = (ROOT/'app.py').read_text(encoding='utf-8')
    assert source.index('INSTANCE_LOCK = claim_instance(BASE)') < source.index('init_db()\nos_init_db()')
