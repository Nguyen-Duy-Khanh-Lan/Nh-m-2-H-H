"""V9.4 regression cases that run offline with no Gemini key or webcam."""
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from analytics_v94 import overview, merge_live_events


def mk(start, end, label='Đang chạy', subject='Người A', risk='normal'):
    return dict(start_time=start,end_time=end,behavior=label,category='sport',subject=subject,risk_status=risk)


def test_merge_same_overlapping_behavior_without_losing_metadata():
    old=mk(1,4); old['verified']=True;old['review_decision']='uncertain'
    merged=merge_live_events([old],[mk(3.5,6)])
    assert len(merged)==1
    assert merged[0]['start_time']==1 and merged[0]['end_time']==6
    assert merged[0]['verified'] and merged[0]['review_decision']=='uncertain'


def test_separate_different_people_or_distant_times():
    old=[mk(1,2)]
    merged=merge_live_events(old,[mk(1,2,subject='Người B'),mk(30,31)])
    assert len(merged)==3


def test_risk_priority_never_downgraded():
    merged=merge_live_events([mk(1,2,risk='priority')],[mk(1.5,3,risk='normal')])
    assert merged[0]['risk_status']=='priority'


def test_analytics_counts_actual_only():
    sessions=[{'id':'a','kind':'camera','filename':'Camera','stored_filename':'a.mp4','size_bytes':1000,
               'analysis':{'events':[dict(mk(0,1),review_decision='confirmed',verified=True),
                                     dict(mk(4,5,risk='review'),review_decision='false_positive',verified=True)]}},
              {'id':'b','kind':'video','filename':'x.mp4','stored_filename':'b.mp4','size_bytes':2000,
               'analysis':{'events':[]}}]
    r=overview(sessions)
    assert r['sessions']==2 and r['total_events']==2
    assert r['category_counts']['sport']==2 and r['reviewed_events']==2
    assert r['decisions']['confirmed']==1 and r['decisions']['false_positive']==1
    assert r['stored_video_bytes']==3000 and r['recorded_camera_sessions']==1


def test_empty_analytics_no_fake_results():
    r=overview([{'id':'a','kind':'camera','analysis':None,'size_bytes':0}])
    assert r['total_events']==0 and not any(r['category_counts'].values())
