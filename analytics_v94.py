"""V9.4: descriptive analytics from persisted Gemini outputs only.

No synthetic detections, confidence numbers or automated correctness judgments.
"""
from collections import Counter
from classification_v10 import TAXONOMY_VERSION, BEHAVIOR_GROUPS, BEHAVIOR_LABELS

KNOWN_CATEGORIES = ('normal', 'work', 'sport', 'social', 'review', 'unknown')
KNOWN_RISKS = ('normal', 'review', 'priority', 'unverified')


def overview(sessions):
    categories=Counter()
    risks=Counter()
    kind=Counter()
    decisions=Counter()
    by_session=[]
    event_total=0
    reviewed=0
    total_bytes=0
    saved_camera=0
    fixed_categories=Counter()
    legacy_event_count=0
    for s in sessions:
        kind[s.get('kind') or 'unknown']+=1
        total_bytes+=max(0,int(s.get('size_bytes') or 0))
        if s.get('kind')=='camera' and s.get('stored_filename'):
            saved_camera+=1
        events=(s.get('analysis') or {}).get('events') or []
        count=0
        for e in events:
            if not isinstance(e,dict):continue
            cat=e.get('category','unknown')
            risk=e.get('risk_status','unverified')
            categories[cat if cat in KNOWN_CATEGORIES else 'unknown']+=1
            if cat in BEHAVIOR_GROUPS:
                fixed_categories[cat] += 1
            if e.get('taxonomy_version') != TAXONOMY_VERSION:
                legacy_event_count += 1
            risks[risk if risk in KNOWN_RISKS else 'unverified']+=1
            if e.get('verified') is True:
                reviewed+=1
            decision=e.get('review_decision')
            if decision in ('confirmed','false_positive','uncertain'):
                decisions[decision]+=1
            count+=1
        event_total+=count
        if count:
            by_session.append({'id':s.get('id'),'kind':s.get('kind'),'filename':s.get('filename'),
                               'created_at':s.get('created_at'),'events':count})
    return {
        'sessions':len(sessions),'by_kind':dict(kind),'total_events':event_total,
        'category_counts':{k:categories.get(k,0) for k in KNOWN_CATEGORIES},
        'fixed_category_counts':{k:fixed_categories.get(k,0) for k in BEHAVIOR_GROUPS},
        'fixed_category_labels':dict(BEHAVIOR_LABELS),
        'legacy_event_count':legacy_event_count,
        'risk_counts':{k:risks.get(k,0) for k in KNOWN_RISKS},
        'reviewed_events':reviewed,'decisions':{k:decisions.get(k,0) for k in ('confirmed','false_positive','uncertain')},
        'recorded_camera_sessions':saved_camera,'stored_video_bytes':total_bytes,
        'recent_event_sessions':by_session[:8],
        'notes':'Thống kê đếm sự kiện Gemini đã lưu. Không phải số người duy nhất hoặc độ chính xác của AI.'
    }


def merge_live_events(previous, incoming, *, window_sec=2.5, max_events=250):
    """Join obviously overlapping *same* descriptions, without hiding distinct actions.

    Preserve original event start, review status and deep analysis; expand end if the
    same event appears twice in adjacent overlapping Gemini windows.
    """
    prior=[dict(e) for e in (previous or []) if isinstance(e,dict)]
    for event in incoming or []:
        if not isinstance(event,dict):continue
        row=dict(event)
        try:
            start=max(0,float(row.get('start_time',0)))
            end=max(start,float(row.get('end_time',start)))
        except (TypeError,ValueError):continue
        row['start_time']=start;row['end_time']=end
        key=str(row.get('behavior') or '').strip().casefold()
        if not key:
            continue
        match=None
        for past in reversed(prior[-12:]):
            try:past_start=float(past.get('start_time',0));past_end=float(past.get('end_time',past_start))
            except (TypeError,ValueError):continue
            if (str(past.get('behavior') or '').strip().casefold()!=key
                or str(past.get('subject') or '').strip().casefold()!=str(row.get('subject') or '').strip().casefold()
                or past.get('category')!=row.get('category')
                or past.get('provider','gemini')!=row.get('provider','gemini')):
                continue
            if start<=past_end+window_sec and end>=past_start-window_sec:
                match=past;break
        if match is None:
            prior.append(row)
        else:
            match['start_time']=min(float(match['start_time']),start)
            match['end_time']=max(float(match['end_time']),end)
            # Never downgrade the alert priority based on a weaker second reading.
            priority={'unverified':0,'normal':1,'review':2,'priority':3}
            if priority.get(row.get('risk_status'),0)>priority.get(match.get('risk_status'),0):
                match['risk_status']=row['risk_status']
            for field in ('evidence','description'):
                if not match.get(field) and row.get(field):match[field]=row[field]
    return prior[-max_events:]
