"""V9.6: auditable performance summary from real persisted job measurements.

No guessed FPS, mock Gemini results, or invented benchmark values are used.
This single-process monitoring is designed for the local course project.
"""
from __future__ import annotations
from datetime import datetime, timezone
from statistics import mean, median
from typing import Any


def perf_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec='milliseconds')

def seconds_between(start: str | None, end: str | None) -> float | None:
    """UTC/offset timestamps; returns None for invalid or inconsistent times."""
    if not start or not end:
        return None
    try:
        value=(datetime.fromisoformat(end)-datetime.fromisoformat(start)).total_seconds()
        return round(value, 3) if value >= 0 else None
    except (ValueError, TypeError):
        return None


def percentile(values: list[float], percent: float) -> float | None:
    if not values:
        return None
    ordered=sorted(values)
    idx=(len(ordered)-1)*percent
    lower=int(idx)
    frac=idx-lower
    return round(ordered[lower]*(1-frac)+ordered[min(lower+1,len(ordered)-1)]*frac,3)


def _summary(values: list[float]) -> dict[str, float | int | None]:
    return {'samples':len(values), 'average':round(mean(values),3) if values else None,
            'median':round(median(values),3) if values else None,
            'p95':percentile(values,0.95), 'max':round(max(values),3) if values else None}


def build_overview(sessions: list[dict[str, Any]]) -> dict[str, Any]:
    videos=[s for s in sessions if s.get('kind')=='video']
    finished=[s for s in videos if s.get('status') in ('completed','failed')]
    successful=[s for s in finished if s.get('status')=='completed']
    failed=[s for s in finished if s.get('status')=='failed']
    waits=[float(s['queue_wait_sec']) for s in finished if s.get('queue_wait_sec') is not None and float(s['queue_wait_sec'])>=0]
    durations=[float(s['elapsed_sec']) for s in finished if s.get('elapsed_sec') is not None and float(s['elapsed_sec'])>=0]
    cpu=[float(s['cpu_sec']) for s in finished if s.get('cpu_sec') is not None and float(s['cpu_sec'])>=0]
    rss=[float(s['rss_peak_mb']) for s in finished if s.get('rss_peak_mb') is not None and float(s['rss_peak_mb'])>=0]
    waiting_overall=[s for s in videos if s.get('status')=='queued']
    running_overall=[s for s in videos if s.get('status')=='analyzing']
    records=[s for s in sessions if s.get('kind')=='camera' and s.get('stored_filename')]
    frame_counts=[int(s.get('recorded_frames') or 0) for s in records]
    drop_counts=[int(s.get('dropped_frames') or 0) for s in records]
    camera_fps=[round(int(s.get('recorded_frames') or 0)/float(s['duration']),2)
                for s in records if s.get('duration') and s.get('recorded_frames')]
    # This is sample throughput over a bounded history, not a current live rate.
    return {'scope':'Tối đa số phiên gần nhất được đọc từ SQLite, gồm cả các tác vụ V9.5 cũ (có thể thiếu queue_wait_sec).',
            'video_jobs':{'total':len(videos),'finished':len(finished),'successful':len(successful),
                          'failed':len(failed),'queued_now':len(waiting_overall),'running_now':len(running_overall),
                          'success_rate':round(100*len(successful)/len(finished),2) if finished else None},
            'queue_wait_sec':_summary(waits),'processing_sec':_summary(durations),
            'cpu_sec':_summary(cpu),'process_rss_mb_observed':_summary(rss),
            'recordings':{'saved_sessions':len(records),'frames_written':sum(frame_counts),
                          'frames_dropped':sum(drop_counts),'total_bytes':sum(int(s.get('size_bytes') or 0) for s in records),
                          'observed_fps':_summary(camera_fps)},
            'recent_jobs':[{'id':s['id'],'status':s.get('status'),'filename':s.get('filename'),
                            'queued_at':s.get('queued_at'),'started_at':s.get('started_at'),
                            'queue_wait_sec':s.get('queue_wait_sec'),'elapsed_sec':s.get('elapsed_sec'),
                            'cpu_sec':s.get('cpu_sec'),'rss_peak_mb':s.get('rss_peak_mb')}
                           for s in videos[:30]]}


def csv_rows(sessions: list[dict[str, Any]]) -> list[list]:
    cols=['id','kind','status','created_at','queued_at','started_at','completed_at',
          'queue_wait_sec','elapsed_sec','cpu_sec','rss_peak_mb','recorded_frames',
          'dropped_frames','duration','size_bytes','request_count']
    rows=[cols]
    for s in sessions:
        row=[]
        for key in cols:
            val=s.get(key)
            # Guard Excel/LibreOffice formula execution in text columns.
            if isinstance(val,str) and val.lstrip().startswith(('=','+','-','@')):
                val="'"+val
            row.append(val if val is not None else '')
        rows.append(row)
    return rows
