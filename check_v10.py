"""Offline-friendly Windows preflight for Behavior Vision V10.0.
Run: python check_v10.py
"""
import os
import sys
import importlib.util
from pathlib import Path
from dotenv import load_dotenv
load_dotenv(Path(__file__).resolve().parent/'.env',override=True)

print('=== BEHAVIOR VISION V10.0 : ENVIRONMENT CHECK ===')
print('Python:',sys.version.split()[0])
for name in ('flask','cv2','psutil','dotenv','google.genai'):
    try:ok=importlib.util.find_spec(name) is not None
    except ModuleNotFoundError:ok=False
    print(name+':','OK' if ok else 'CHƯA CÀI')
print('Gemini:', 'Đã cấu hình key' if os.getenv('GEMINI_API_KEY','').strip() else 'Không có key (vẫn dùng được Local AI)')
try:
    import ollama_engine
    r=ollama_engine.status()
    print('Ollama URL:',os.getenv('OLLAMA_URL','http://127.0.0.1:11434'))
    print('Ollama kết nối:', 'OK' if r['available'] else r['error'])
    print('Model:',r['model'])
    print('Đã tải model:', 'Có' if r['installed'] else 'Chưa')
except Exception as exc:print('Ollama kiểm tra lỗi:',type(exc).__name__,str(exc))
try:
    from gpu_v10 import snapshot
    gpu=snapshot()
    print('GPU NVIDIA:',f"{gpu['gpu_util_percent']}% | VRAM {gpu['vram_used_mb']} / {gpu['vram_total_mb']} MB" if gpu['available'] else 'Không có số liệu (chạy nvidia-smi để kiểm tra)')
except Exception as exc:print('GPU kiểm tra lỗi:',type(exc).__name__)
print('Chú ý: kết quả kiểm tra cấu hình không chứng minh chất lượng suy luận của AI.')
