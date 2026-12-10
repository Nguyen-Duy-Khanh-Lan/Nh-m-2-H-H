"""V11.5 monitor verification; no real AI inference or external network."""
import time
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace

import pytest
import system_telemetry
from system_telemetry import LiveTelemetry

ROOT = Path(__file__).resolve().parents[1]


def test_monitor_starts_without_fake_samples():
    sensor = LiveTelemetry(autostart=False)
    report = sensor.snapshot(with_history=True)
    assert report['ready'] is False
    assert report['latest'] is None
    assert report['samples'] == []


def test_monitor_uses_real_samples_and_process_cpu_deltas():
    sensor = LiveTelemetry(autostart=False)
    fake_cpu = iter([14.5, 37.3])
    proc = iter([SimpleNamespace(user=10.0, system=3.0), SimpleNamespace(user=11.0, system=3.2)])
    times = iter([1000.0, 1002.0, 1002.5, 1004.0])
    sensor._cores = 4
    with patch.object(system_telemetry.psutil, 'cpu_percent', side_effect=lambda interval: next(fake_cpu)) as read_cpu, \
         patch.object(sensor._process, 'cpu_times', side_effect=lambda: next(proc)), \
         patch.object(sensor._process, 'memory_info', return_value=SimpleNamespace(rss=150*1024**2)), \
         patch.object(sensor._process, 'num_threads', return_value=7), \
         patch.object(system_telemetry.psutil, 'virtual_memory', return_value=SimpleNamespace(percent=55.2,total=16*1024**3,available=7*1024**3)), \
         patch.object(system_telemetry.psutil, 'disk_io_counters', return_value=None), \
         patch.object(system_telemetry.psutil, 'net_io_counters', return_value=None), \
         patch.object(system_telemetry, 'gpu_snapshot', return_value={'available':False}), \
         patch.object(system_telemetry.time, 'monotonic', side_effect=times):
        first = sensor.sample_once()
        second = sensor.sample_once()
    assert read_cpu.call_count == 2
    assert first['cpu_percent'] == 14.5
    assert first['process_cpu_percent'] is None  # needs a prior observation
    assert second['cpu_percent'] == 37.3
    assert 0 < second['process_cpu_percent'] < 100
    assert first['gpu_percent'] is None
    assert second['disk_read_mb_s'] is None
    assert len(sensor.snapshot(with_history=True)['samples']) == 2


def test_monitor_ui_does_not_duplicate_gpu_v10_block():
    html = (ROOT/'templates/dashboard.html').read_text(encoding='utf8')
    legacy = (ROOT/'static/js/v10.js').read_text(encoding='utf8')
    assert 'id="v10-os-gpu"' not in html
    assert 'main.insertBefore(box' not in legacy
    assert html.count('id="gpu-inline-live"') == 1
    assert 'id="v115-chart"' in html
    assert 'id="v115-process-cpu"' in html
    assert 'Thí nghiệm tài nguyên' not in html


def test_live_endpoint_returns_sample_source_not_generated_number():
    pytest.importorskip('flask')
    import app as appmod
    example = {'timestamp':'2026-11-12T00:00:00+00:00','sample_epoch':time.time(),
               'cpu_percent':22.5,'ram_percent':33.4,'process_cpu_percent':1.4,
               'process_rss_mb':74.8,'process_threads':15}
    snapshot = {'ready': True, 'logical_cpus':8,'pid':123,'sample_interval_sec':1,
                'latest':example,'samples':[example], 'error':None}
    with patch.object(appmod.live_telemetry, 'snapshot', return_value=snapshot), \
         patch.object(appmod, 'gpu_snapshot', return_value={'available':False}), \
         patch.object(appmod, 'camera', status=lambda: {'running':False}):
        result = appmod.app.test_client().get('/api/system/live')
    assert result.status_code == 200
    output = result.get_json()
    assert output['telemetry']['latest']['cpu_percent'] == 22.5
    assert output['process']['cpu_percent'] == 1.4
    assert output['gpu']['available'] is False
