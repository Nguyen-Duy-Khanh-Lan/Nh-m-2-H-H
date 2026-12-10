import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import pytest
from evaluation_v95 import (normalize_ground_truth,LabelValidationError,iou,match_events,evaluate,summarize_evaluations)


def truth(events):
    return normalize_ground_truth({'complete':True,'events':events},20)


def label(a,b,cat='sport',alert=False,behavior='đánh cầu lông'):
    return {'start_time':a,'end_time':b,'category':cat,'alert':alert,'behavior':behavior}


def pred(a,b,cat='sport',risk='normal'):
    return {'start_time':a,'end_time':b,'category':cat,'risk_status':risk,'behavior':'hành động nhìn thấy'}


def test_iou_intersection_over_union_and_no_zero_duration():
    assert iou(pred(0,6),label(3,9)) == pytest.approx(3/9)
    assert iou(pred(0,0),label(0,10)) == 0
    assert iou(pred(8,9),label(0,1)) == 0


def test_matching_metrics_by_category_and_alerts():
    gt=truth([label(1,5,'sport',False),label(10,13,'review',True,'ngã')])
    prediction={'events':[pred(1,5,'sport'),pred(10,13,'review','priority'),pred(17,19,'normal','review')]}
    m=evaluate(prediction,gt)
    assert m['event']['tp']==2 and m['event']['fp']==1 and m['event']['fn']==0
    assert m['event']['precision']==pytest.approx(2/3,abs=0.0001)
    assert m['event']['recall']==1
    assert m['alerts']['tp']==1 and m['alerts']['false_alerts']==1 and m['alerts']['fn']==0
    assert m['matched_mean_iou']==1
    assert m['mean_abs_start_offset_sec']==0


def test_zero_truth_video_reports_false_positives():
    gt=truth([])
    m=evaluate({'events':[pred(2,4,'social','review')]},gt)
    assert m['event']['tp']==0 and m['event']['fp']==1 and m['event']['fn']==0
    assert m['event']['precision']==0 and m['event']['recall'] is None
    assert m['alerts']['false_alerts']==1 and m['alerts']['recall'] is None


def test_zero_zero_is_undefined_not_perfect():
    m=evaluate({'events':[]},truth([]))
    assert m['event']['precision'] is None
    assert m['event']['recall'] is None
    assert m['event']['f1'] is None
    assert m['alerts']['f1'] is None


def test_no_ground_truth_not_evaluated():
    assert evaluate({'events':[]},None) is None


def test_different_category_same_timestamp_does_not_match():
    m=evaluate({'events':[pred(2,5,'social')]},truth([label(2,5,'sport')]))
    assert m['event']['tp']==0 and m['event']['fp']==1 and m['event']['fn']==1
    assert m['event']['f1']==0


def test_false_alert_when_event_is_real_but_not_dangerous():
    m=evaluate({'events':[pred(2,5,'sport','review')]},truth([label(2,5,'sport',False)]))
    assert m['event']['tp']==1
    assert m['alerts']['false_alerts']==1


def test_duplicate_predictions_one_to_one():
    m=evaluate({'events':[pred(2,5),pred(2,5)]},truth([label(2,5)]))
    assert (m['event']['tp'],m['event']['fp'],m['event']['fn'])==(1,1,0)


def test_missed_detection():
    m=evaluate({'events':[]},truth([label(4,7,'work',True)]))
    assert m['event']['fn']==1 and m['alerts']['fn']==1
    assert m['event']['recall']==0 and m['event']['precision'] is None


def test_matching_augmenting_path_max_cardinality():
    a=[pred(0,6),pred(0,2)]
    b=[label(0,2),label(3,6)]
    m=match_events(a,b,threshold=.3)
    assert len(m)==2


@pytest.mark.parametrize('wrong',[{'complete':False,'events':[]},{'complete':True,'events':[label(-1,4)]},{'complete':True,'events':[label(3,2)]},{'complete':True,'events':[label(1,21)]},{'complete':True,'events':[dict(label(1,3),alert='yes')]},{'complete':True,'events':[dict(label(1,3),category='unknown_magic')]}])
def test_reject_invalid_ground_truth(wrong):
    with pytest.raises(LabelValidationError):normalize_ground_truth(wrong,20)


def test_bad_duration_and_nonfinite():
    with pytest.raises(LabelValidationError):normalize_ground_truth({'complete':True,'events':[]},0)
    with pytest.raises(LabelValidationError):normalize_ground_truth({'complete':True,'events':[label(float('nan'),2)]},20)


def test_micro_average_from_counts():
    m1=evaluate({'events':[pred(2,5,'sport')]},truth([label(2,5,'sport')]))
    m2=evaluate({'events':[]},truth([label(2,5,'sport')]))
    agg=summarize_evaluations([m1,m2])
    assert agg['labeled_sessions']==2
    assert agg['event']['tp']==1 and agg['event']['fn']==1
    assert agg['event']['precision']==1 and agg['event']['recall']==.5


def test_sqlite_annotations_are_separate_and_deleted_with_session(tmp_path,monkeypatch):
    import data_store
    monkeypatch.setattr(data_store,'DB_PATH',tmp_path/'test_v95.db')
    data_store.init_db()
    sid='c'*32
    data_store.put_session(id=sid,kind='video',status='completed',duration=20)
    gt=truth([label(1,5,'sport')])
    data_store.save_ground_truth(sid,gt)
    assert data_store.get_ground_truth(sid)['events'][0]['category']=='sport'
    assert sid in data_store.list_ground_truth_ids()
    data_store.delete_session(sid)
    assert data_store.get_ground_truth(sid) is None
