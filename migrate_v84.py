"""Optional non-destructive import of V8.4 Gemini-only completed sessions.
Usage: python migrate_v84.py --source D:\\BehaviorMonitor_V8_4 --dry-run
       python migrate_v84.py --source D:\\BehaviorMonitor_V8_4
Copies only saved Gemini results; does not copy .env or extract sensitive attributes.
"""
import argparse
import json
import shutil
import uuid
from pathlib import Path
from dotenv import load_dotenv
root=Path(__file__).resolve().parent
load_dotenv(root/'.env',override=True)
from analysis_core import normalize_result
from data_store import init_db, put_session, get_session, update_session

parser=argparse.ArgumentParser()
parser.add_argument('--source',required=True,help='Thư mục V8.4 có analysis_results và uploads')
parser.add_argument('--dry-run',action='store_true')
args=parser.parse_args()
source=Path(args.source)
results=source/'analysis_results'
if not results.is_dir():raise SystemExit('Không tìm thấy analysis_results trong thư mục V8.4.')
init_db()
count=skip=0
for file in sorted(results.glob('*.json')):
    try:
        s=json.loads(file.read_text(encoding='utf-8'))
        if s.get('status')!='completed' or not isinstance(s.get('analysis'),dict):
            skip+=1;continue
        a=s['analysis']
        # Import only genuine Gemini events, not pre-calculated Local Pose outputs.
        provider=str(a.get('provider','')).lower()
        if 'gemini' not in provider:
            skip+=1;continue
        old_id=s.get('id','')
        sid=old_id if len(str(old_id))==32 and all(c in '0123456789abcdef' for c in old_id) else uuid.uuid4().hex
        if get_session(sid):skip+=1;continue
        origin=s.get('stored_filename','')
        original=source/'uploads'/str(origin)
        if not original.is_file():skip+=1;continue
        ext=original.suffix.lower().lstrip('.')
        if ext not in ('mp4','mov','avi','mkv','webm','m4v'):skip+=1;continue
        meta=s.get('metadata') or {}
        duration=float(meta.get('duration') or 0)
        events=[]
        for e in a.get('events',[]):
            if not isinstance(e,dict):continue
            oldcat=str(e.get('category','unknown')).lower()
            category={'dangerous':'review','work':'work','sport':'sport','normal':'normal'}.get(oldcat,'unknown')
            risk='review' if (oldcat=='dangerous' or e.get('risk_level')=='high') else 'unverified'
            events.append({'start_time':e.get('start_time',0),'end_time':e.get('end_time',0),
                'subject':e.get('subject',''),'behavior':e.get('behavior',''),
                'category':category,'risk_status':risk,'description':e.get('description',''),
                'evidence':e.get('description',''), 'visible_expression':''})
        analysis=normalize_result({'summary':a.get('summary',''), 'people_count':a.get('people_count',0),
                  'limitations':'Kết quả nhập từ V8.4; cần xem lại nhãn cảnh báo.', 'events':events},duration)
        if args.dry_run:
            print('SẼ NHẬP:',file.name,'=>',len(analysis['events']),'sự kiện');count+=1;continue
        stored=f'{sid}.{ext}'
        dest=root/'uploads'/stored
        dest.parent.mkdir(exist_ok=True)
        shutil.copy2(original,dest)
        put_session(id=sid,kind='video',filename=s.get('original_filename',stored),stored_filename=stored,
                    status='completed',duration=duration,fps=meta.get('fps',0),size_bytes=dest.stat().st_size)
        update_session(sid,analysis=analysis,completed_at=s.get('completed_at'))
        count+=1
    except Exception as exc:
        skip+=1;print('BỎ QUA:',file.name,type(exc).__name__)
print(f'Hoàn tất: {count} phiên {"có thể nhập" if args.dry_run else "đã nhập"}, bỏ qua {skip}.')
