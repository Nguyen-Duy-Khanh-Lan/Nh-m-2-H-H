"""Read-only local deployment checks for BehaviorVision V11.7.

No webcam access, AI inference, quota use, file uploads, or database changes.
Run with the same Python environment as the BehaviorVision server.
"""
from __future__ import annotations

import json
import os
import shutil
import sqlite3
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
try:
    from dotenv import dotenv_values
    env = dotenv_values(ROOT / '.env')
except ImportError:
    env = {}

port = str(os.environ.get('APP_PORT') or env.get('APP_PORT') or '5000')
base = f'http://127.0.0.1:{port}'
passed, warnings, failures = [], [], []


def ok(label, detail=''):
    passed.append(label)
    print(f'[ĐẠT] {label}' + (f' — {detail}' if detail else ''))


def warn(label, detail):
    warnings.append(label)
    print(f'[CẦN XEM] {label} — {detail}')


def fail(label, detail):
    failures.append(label)
    print(f'[LỖI] {label} — {detail}')


def fetch(path):
    request = urllib.request.Request(base + path, headers={'Cache-Control': 'no-cache'})
    with urllib.request.urlopen(request, timeout=9) as response:
        if response.status != 200:
            raise RuntimeError(f'HTTP {response.status}')
        return response.read(1_048_576)


def request_json(path, fields):
    data = json.loads(fetch(path))
    if not isinstance(data, dict) or data.get('ok') is not True:
        raise ValueError('API không trả trạng thái ok=true')
    missing = set(fields) - data.keys()
    if missing:
        raise ValueError('Thiếu trường: ' + ', '.join(sorted(missing)))
    return data


def check_page(label, path, must_contain):
    try:
        page = fetch(path).decode('utf-8', errors='replace')
        if must_contain not in page:
            raise ValueError('Thiếu thành phần: ' + must_contain)
        ok(label)
    except Exception as exc:
        fail(label, str(exc))


def check_api(label, path, fields):
    try:
        data = request_json(path, fields)
        ok(label)
        return data
    except Exception as exc:
        fail(label, str(exc))
        return None


def check_database(filename):
    configured = env.get('BV_DATABASE') if filename == 'behavior_vision.sqlite3' else env.get('BV_OSLAB_DB')
    path = Path(configured).expanduser() if configured else ROOT / filename
    if not path.is_absolute():
        path = ROOT / path
    if not path.exists():
        warn('SQLite ' + filename, 'Chưa có cơ sở dữ liệu (chỉ tạo sau lần dùng chức năng).')
        return
    try:
        con = sqlite3.connect(f'file:{path.as_posix()}?mode=ro', uri=True, timeout=5)
        try:
            result = con.execute('PRAGMA quick_check').fetchone()[0]
        finally:
            con.close()
        if result != 'ok':
            raise RuntimeError(f'SQLite quick_check: {result}')
        ok('SQLite ' + filename, 'quick_check=ok')
    except Exception as exc:
        fail('SQLite ' + filename, str(exc))


def main():
    print('=' * 69)
    print('BEHAVIORVISION V11.7 — KIỂM TRA TOÀN HỆ THỐNG (CHỈ ĐỌC)')
    print('Máy chủ:', base)
    print('Không khởi động camera, không phân tích video, không gửi Gemini/Ollama.')
    print('=' * 69)
    for label, path, element in (
        ('Camera AI', '/', 'camera-engine'),
        ('Phân tích video', '/analyze', 'video-engine'),
        ('Lịch sử & Báo cáo', '/history', 'history-list'),
        ('System Monitor', '/dashboard', 'bv-autopilot-toggle'),
        ('Phòng thí nghiệm hiệu năng', '/os-lab', 'os-batch-start'),
    ):
        check_page(label, path, element)

    for label, asset in (
        ('JavaScript phân tích video', '/static/js/app.js'),
        ('JavaScript phòng thí nghiệm', '/static/js/os-lab.js'),
        ('JavaScript theo dõi hệ thống', '/static/js/monitor-v11-5.js'),
        ('CSS phòng thí nghiệm', '/static/css/os-lab.css'),
    ):
        try:
            data = fetch(asset)
            if len(data) < 100:
                raise ValueError('Tệp trống hoặc quá ngắn')
            ok(label)
        except Exception as exc:
            fail(label, str(exc))

    providers = check_api('Trạng thái bộ máy AI', '/api/ai/providers', ['providers'])
    check_api('Danh sách phiên', '/api/sessions', ['sessions'])
    live = check_api('System Monitor trực tiếp', '/api/system/live', ['telemetry', 'queue', 'process'])
    check_api('Trạng thái Camera', '/api/camera/status', ['running'])
    check_api('Phiên Camera', '/api/live/status', ['session', 'recording'])
    check_api('OS Autopilot', '/api/autopilot', ['autopilot'])
    check_api('Video cho phòng thí nghiệm', '/api/os-lab/videos', ['videos'])
    check_api('Lịch sử phòng thí nghiệm', '/api/os-lab/runs', ['runs'])
    check_api('Trạng thái A/B', '/api/os-lab/batch/latest', ['batch'])

    if providers:
        for name in ('gemini', 'ollama'):
            status = providers['providers'].get(name, {})
            if isinstance(status, dict):
                if status.get('available'):
                    ok('AI ' + name, 'API báo có thể sử dụng; chưa chạy suy luận thật')
                else:
                    warn('AI ' + name, str(status.get('error') or 'Chưa sẵn sàng; kiểm tra cấu hình nếu cần dùng.'))
            else:
                warn('AI ' + name, 'Không đọc được trạng thái chi tiết.')

    if live:
        latest = live.get('telemetry', {}).get('latest')
        if not latest:
            warn('Lấy mẫu tài nguyên', 'Chưa có mẫu CPU/RAM; hãy mở lại System Monitor sau một vài giây.')
        else:
            ok('Lấy mẫu tài nguyên', 'Đã có mẫu từ máy chủ')

    for path in ('behavior_vision.sqlite3', 'os_lab.sqlite3'):
        check_database(path)

    try:
        free = shutil.disk_usage(ROOT).free
        if free < 1024 ** 3:
            warn('Dung lượng ổ đĩa', f'Còn {free / 1024 ** 3:.2f} GB; cần thêm trống để ghi video.')
        else:
            ok('Dung lượng ổ đĩa', f'Còn {free / 1024 ** 3:.1f} GB')
    except OSError as exc:
        warn('Dung lượng ổ đĩa', str(exc))

    print('\n' + '=' * 69)
    print(f'TỔNG: {len(passed)} đạt · {len(warnings)} cần xem · {len(failures)} lỗi.')
    print('Kết quả không thay thế kiểm thử Gemini, Ollama và camera với thiết bị thật.')
    if failures:
        print('Kiểm tra chương trình đang chạy, cổng APP_PORT và log Terminal.')
    elif warnings:
        print('Hệ thống trả lời các kiểm tra cơ bản; hãy xem kỹ các cảnh báo.')
    else:
        print('Kiểm tra chỉ đọc đạt. Tiếp tục checklist thao tác thật trong README.')
    return 1 if failures else 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print('\nĐã dừng kiểm tra.')
        sys.exit(130)
