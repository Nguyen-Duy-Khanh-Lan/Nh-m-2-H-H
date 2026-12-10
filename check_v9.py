"""Diagnostic for Windows. Does not print API key. No Gemini call by default."""
import argparse
import os
import sys
from pathlib import Path
from dotenv import load_dotenv
root=Path(__file__).resolve().parent
load_dotenv(root/'.env',override=True)

parser=argparse.ArgumentParser(description='Kiểm tra môi trường Behavior Vision V9')
parser.add_argument('--api',action='store_true',help='Gửi một yêu cầu text nhỏ đến Gemini; có thể tiêu quota')
parser.add_argument('--camera',action='store_true',help='Mở webcam trong thời gian ngắn để kiểm tra')
args=parser.parse_args()
print('Python:',sys.version.split()[0])
print('ENV file:', 'Có' if (root/'.env').is_file() else 'Chưa có')
print('GEMINI_API_KEY:', 'Đã đặt' if os.getenv('GEMINI_API_KEY','').strip() else 'Chưa đặt')
print('GEMINI_MODEL:', os.getenv('GEMINI_MODEL','gemini-3.6-flash'))
for mod in ['flask','cv2','google.genai','psutil','dotenv']:
    try:
        import importlib
        importlib.import_module(mod)
        print(mod,': OK')
    except Exception as exc:
        print(mod,': lỗi',type(exc).__name__,str(exc)[:120])
if args.camera:
    import cv2
    idx=int(os.getenv('CAMERA_INDEX','0'))
    cap=cv2.VideoCapture(idx,cv2.CAP_DSHOW if os.name=='nt' else cv2.CAP_ANY)
    ok,frame=cap.read()
    print('CAMERA:', 'Đọc được khung hình' if ok else 'Không đọc được khung hình')
    cap.release()
if args.api:
    try:
        from gemini_engine import _client, _generate
        client,types=_client()
        response=_generate(['Trả lời duy nhất một từ: OK'],structured=False,client=client,types=types)
        print('GEMINI TEXT TEST:',response[:120])
    except Exception as exc:
        print('GEMINI TEXT TEST: FAILED',str(exc))
