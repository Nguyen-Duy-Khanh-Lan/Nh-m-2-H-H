"""Independent offline OS performance benchmark; no Gemini calls and no fabricated data.

Examples:
  .venv\\Scripts\\python.exe benchmark_os_v96.py --video demo.mp4 --runs 6 --workers 1,2,3
Each job actually decodes the chosen local video using OpenCV. Separate worker
batches measure wall time, queue latency and throughput on this machine.
"""
from __future__ import annotations
import argparse
import csv
import json
import math
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime,timezone
from pathlib import Path
import cv2
import psutil


def decode_file(path: Path, submitted: float) -> dict:
    began=time.perf_counter()
    cap=cv2.VideoCapture(str(path))
    if not cap.isOpened():
        raise RuntimeError(f'OpenCV không mở được video: {path.name}')
    count=0
    try:
        while True:
            ok,_=cap.read()
            if not ok:break
            count+=1
    finally:cap.release()
    ended=time.perf_counter()
    return {'wait_sec':round(max(0,began-submitted),4),'processing_sec':round(ended-began,4),
            'frames_decoded':count,'completed_at_perf':ended}


def run_batch(path:Path, jobs:int, workers:int) -> dict:
    # Warm up nothing: every batch records actual decoding work. No request to Gemini.
    proc=psutil.Process()
    before_cpu=sum(proc.cpu_times()[:2]);before_rss=proc.memory_info().rss
    began=time.perf_counter()
    submitted=began
    with ThreadPoolExecutor(max_workers=workers,thread_name_prefix='v96-bench') as pool:
        futures=[pool.submit(decode_file,path,submitted) for _ in range(jobs)]
        items=[f.result() for f in futures]
    ended=time.perf_counter()
    wall=ended-began
    after_cpu=sum(proc.cpu_times()[:2]);after_rss=proc.memory_info().rss
    return {'workers':workers,'jobs':jobs,'wall_sec':round(wall,4),
            'throughput_jobs_per_sec':round(jobs/wall,4) if wall>0 else None,
            'mean_queue_wait_sec':round(sum(x['wait_sec'] for x in items)/jobs,4),
            'mean_decode_sec':round(sum(x['processing_sec'] for x in items)/jobs,4),
            'frames_decoded_total':sum(x['frames_decoded'] for x in items),
            'process_cpu_sec':round(max(0,after_cpu-before_cpu),4),
            'process_rss_before_mb':round(before_rss/1048576,2),
            'process_rss_after_mb':round(after_rss/1048576,2),
            'outcomes':items}


def main():
    parser=argparse.ArgumentParser(description='V9.6: đo giải mã video cục bộ và worker, không gọi Gemini')
    parser.add_argument('--video',required=True,help='Đường dẫn video được phép dùng để thử nghiệm')
    parser.add_argument('--runs',type=int,default=6,help='Số tác vụ giải mã mỗi cấu hình (1..30)')
    parser.add_argument('--workers',default='1,2,3',help='Ví dụ 1,2,3 (tối đa 4)')
    args=parser.parse_args()
    path=Path(args.video).expanduser().resolve()
    if not path.is_file():parser.error('Không tìm thấy file video.')
    if not (1<=args.runs<=30):parser.error('runs phải trong khoảng 1..30.')
    try:
        workers=[int(x.strip()) for x in args.workers.split(',')]
    except ValueError:parser.error('workers phải là danh sách số nguyên.')
    if not workers or any(n<1 or n>4 for n in workers) or len(set(workers))!=len(workers):
        parser.error('workers phải là các giá trị phân biệt từ 1 đến 4.')
    results=[run_batch(path,args.runs,n) for n in workers]
    payload={'benchmark_type':'local_opencv_decode_only','is_gemini_benchmark':False,
             'generated_at':datetime.now(timezone.utc).isoformat(timespec='seconds'),
             'video_filename':path.name,'video_size_bytes':path.stat().st_size,
             'note':'Đo giải mã video OpenCV, KHÔNG phải hiệu năng suy luận Gemini; số liệu thuộc máy chạy lệnh.',
             'results':results}
    out=Path(__file__).resolve().parent/'reports';out.mkdir(exist_ok=True)
    dest=out/'benchmark_v96.json'
    dest.write_text(json.dumps(payload,ensure_ascii=False,indent=2),encoding='utf-8')
    csvpath=out/'benchmark_v96.csv'
    keys=['workers','jobs','wall_sec','throughput_jobs_per_sec','mean_queue_wait_sec',
          'mean_decode_sec','frames_decoded_total','process_cpu_sec','process_rss_before_mb','process_rss_after_mb']
    with csvpath.open('w',newline='',encoding='utf-8-sig') as f:
        writer=csv.writer(f);writer.writerow(keys)
        for r in results:writer.writerow([r[k] for k in keys])
    for r in results:print(f"Worker {r['workers']}: {r['wall_sec']} s | {r['throughput_jobs_per_sec']} jobs/s | wait {r['mean_queue_wait_sec']} s")
    print(f'Kết quả: {dest} và {csvpath}')

if __name__=='__main__':main()
