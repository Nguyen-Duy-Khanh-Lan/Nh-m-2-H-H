"""Read-only diagnostics for a *running* local BehaviorVision V11 instance.

Run from a second terminal while run_v11.bat remains open. Does not start
analysis, enable Autopilot, modify the DB, or transmit video/API keys.
"""
from __future__ import annotations

import json
import os
import sqlite3
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT=Path(__file__).resolve().parent
try:
    from dotenv import dotenv_values
    env=dotenv_values(ROOT/'.env')
except ImportError:
    env={}
port=str(os.environ.get('APP_PORT') or env.get('APP_PORT') or '5000')
base=f'http://127.0.0.1:{port}'
results=[]

def check(title, fn):
    try:
        details=fn()
        print(f'[OK] {title}' + (f' — {details}' if details else ''))
        results.append(True)
    except Exception as exc:
        print(f'[LỖI] {title} — {exc}')
        results.append(False)

def fetch(path, expected=None):
    url=base+path
    with urllib.request.urlopen(url,timeout=12) as response:
        if response.status!=200:raise RuntimeError(f'HTTP {response.status}')
        text=response.read(512000).decode('utf-8')
    if expected and expected not in text:
        raise RuntimeError(f'Không tìm thấy thành phần {expected!r}')
    return text

def api(path, required):
    data=json.loads(fetch(path))
    if data.get('ok') is not True:raise RuntimeError('Máy chủ không xác nhận thành công')
    missing=[field for field in required if field not in data]
    if missing:raise RuntimeError('Thiếu dữ liệu '+', '.join(missing))
    return data

def database(name):
    target=ROOT/name
    if not target.is_file():return 'Chưa có file, sẽ tạo khi dùng chức năng.'
    con=sqlite3.connect(f'file:{target.as_posix()}?mode=ro',uri=True,timeout=3)
    try:
        result=con.execute('PRAGMA quick_check').fetchone()[0]
        if result!='ok':raise RuntimeError('SQLite quick_check: '+str(result))
    finally:con.close()
    return 'SQLite quick_check = ok'

print('BehaviorVision V11 — KIỂM TRA NHANH (CHỈ ĐỌC)')
print('Máy chủ:',base)
print('Không chạy lệnh này để kiểm tra chính xác Gemini/Ollama hay webcam vật lý; phải thử riêng trên máy.\n')
check('Trang Camera AI',lambda:fetch('/','camera-engine') and '')
check('Trang Phân tích video',lambda:fetch('/analyze','video-engine') and '')
check('Trang Lịch sử & Báo cáo',lambda:fetch('/history','history-list') and '')
check('Trang System Monitor',lambda:fetch('/dashboard','bv-autopilot-toggle') and '')
check('Trang Thí nghiệm tài nguyên',lambda:fetch('/os-lab','os-history-section') and '')
check('Trạng thái bộ máy AI',lambda:('Gemini/Local AI có dữ liệu' if set(api('/api/ai/providers',['providers'])['providers']) >= {'gemini','ollama'} else (_ for _ in ()).throw(RuntimeError('Thiếu provider'))))
check('Danh sách phiên',lambda: f"{len(api('/api/sessions',['sessions'])['sessions'])} phiên được đọc")
check('Giám sát tài nguyên',lambda:api('/api/system',['system','queue','autopilot']) and 'CPU, RAM, worker được trả về')
check('Autopilot hoạt động',lambda: ('Đang bật' if api('/api/autopilot',['autopilot'])['autopilot']['enabled'] else 'Đang tắt (thủ công)'))
check('Báo cáo hiệu năng',lambda:api('/api/performance/overview',['video_jobs','queue']) and '')
check('Dữ liệu thí nghiệm',lambda:api('/api/os-lab/runs',['runs']) and '')
check('Dữ liệu SQLite phiên',lambda:database('behavior_vision.sqlite3'))
check('Dữ liệu SQLite thí nghiệm',lambda:database('os_lab.sqlite3'))
passed=sum(results)
print(f'\nKẾT QUẢ: {passed}/{len(results)} mục đạt.')
if passed!=len(results):
    print('Nếu máy chủ không kết nối được: hãy chạy run_v11.bat trước và giữ cửa sổ đó mở.')
    sys.exit(1)
print('Đây là kiểm tra API/đọc dữ liệu, chưa phải bằng chứng AI/camera thực tế đã chạy ổn định.')
