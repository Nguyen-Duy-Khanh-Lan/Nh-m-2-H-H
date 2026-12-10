"""Best-effort NVIDIA GPU telemetry; missing nvidia-smi yields null, not fake zeros."""
from __future__ import annotations
import subprocess
import threading
import time

_LOCK=threading.Lock()
_CACHE={}


def snapshot():
    with _LOCK:
        if time.monotonic()-_CACHE.get('timestamp',0)<5:
            return dict(_CACHE.get('data',{}))
        data={'available':False,'gpu_util_percent':None,'vram_used_mb':None,'vram_total_mb':None,'error':None}
        try:
            proc=subprocess.run(['nvidia-smi','--query-gpu=utilization.gpu,memory.used,memory.total',
                                 '--format=csv,noheader,nounits'],capture_output=True,text=True,timeout=2,check=True)
            line=proc.stdout.strip().splitlines()[0]
            util,used,total=[float(x.strip()) for x in line.split(',')[:3]]
            data.update(available=True,gpu_util_percent=util,vram_used_mb=used,vram_total_mb=total)
        except (OSError,subprocess.SubprocessError,ValueError,IndexError) as exc:
            data['error']='Không có số liệu NVIDIA GPU; kiểm tra nvidia-smi hoặc trình điều khiển.'
        _CACHE.update(timestamp=time.monotonic(),data=data)
        return dict(data)
