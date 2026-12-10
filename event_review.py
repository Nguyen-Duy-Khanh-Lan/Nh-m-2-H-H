"""Extract bounded evidence clips; Gemini performs second-pass analysis on user request."""
from __future__ import annotations
import tempfile
from pathlib import Path
import cv2
from ai_router import analyze_video


def extract_evidence(source, output, start, end, *, before=2, after=3, max_seconds=35):
    """Write an MP4 excerpt; return (actual_start, actual_end) from source timeline."""
    cap=cv2.VideoCapture(str(source))
    if not cap.isOpened():
        cap.release()
        raise ValueError('Không thể mở video gốc.')
    writer=None
    try:
        fps=float(cap.get(cv2.CAP_PROP_FPS) or 0)
        count=int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        if fps<=0 or count<=0:raise ValueError('Video không có FPS/thời lượng hợp lệ.')
        total=count/fps
        lo=min(total,max(0,float(start)-before))
        hi=min(total,max(lo+.1,float(end)+after),lo+max_seconds)
        start_frame=int(lo*fps)
        end_frame=min(count,int(hi*fps)+1)
        cap.set(cv2.CAP_PROP_POS_FRAMES,start_frame)
        captured=0
        for _ in range(start_frame,end_frame):
            ok,frame=cap.read()
            if not ok:break
            if writer is None:
                h,w=frame.shape[:2]
                writer=cv2.VideoWriter(str(output),cv2.VideoWriter_fourcc(*'mp4v'), fps,(w,h))
                if not writer.isOpened():raise RuntimeError('Không tạo được video bằng chứng MP4.')
            writer.write(frame);captured+=1
        if captured<2:raise ValueError('Không trích được đủ khung hình để phân tích sâu.')
        return round(start_frame/fps,2),round((start_frame+captured)/fps,2)
    finally:
        if writer:writer.release()
        cap.release()


def analyze_event_again(source, event, *, provider="gemini"):
    """Return a separate second-pass result. Never overwrite the original event."""
    with tempfile.TemporaryDirectory(prefix='behavior-evidence-') as folder:
        clip=Path(folder)/'evidence.mp4'
        lo,hi=extract_evidence(source,clip,event.get('start_time',0),event.get('end_time',0))
        focus=(str(event.get('behavior',''))+'; '+str(event.get('description','')))
        result=(analyze_video(clip,duration=hi-lo,focus=focus) if provider=='gemini' else
                analyze_video(clip,duration=hi-lo,focus=focus,provider=provider))
        for item in result.get('events') or []:
            item['start_time']=round(item['start_time']+lo,2)
            item['end_time']=round(item['end_time']+lo,2)
        result['clip_start']=lo
        result['clip_end']=hi
        result['note']='Phân tích bổ sung, không thay thế kết quả ban đầu; cần xem video gốc.'
        return result
