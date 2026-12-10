"""V9.5 evaluation of Gemini event intervals against operator annotations.

Important: metrics are event-level, category-based, not semantic-action accuracy.
Matches are one-to-one, requiring both category agreement and temporal IoU.
No events/denominators => undefined (None), not 100%.
"""
from __future__ import annotations
import math
from collections import defaultdict

from analysis_core import CATEGORIES

MAX_LABELS = 250
MATCH_IOU = 0.3


class LabelValidationError(ValueError):
    pass


def normalize_ground_truth(raw, duration):
    """Validate manual annotations for an entirely labeled session, including negatives."""
    if not isinstance(raw, dict) or raw.get('complete') is not True:
        raise LabelValidationError('Hãy xác nhận đã gắn nhãn toàn bộ video trước khi lưu.')
    items = raw.get('events')
    if not isinstance(items, list) or len(items) > MAX_LABELS:
        raise LabelValidationError(f'Danh sách nhãn phải có tối đa {MAX_LABELS} sự kiện.')
    try: limit=float(duration)
    except (ValueError, TypeError): limit=0
    if not math.isfinite(limit) or limit <= 0:
        raise LabelValidationError('Video chưa có thời lượng hợp lệ nên không thể chấm theo thời gian.')
    events=[]
    for i,item in enumerate(items, 1):
        if not isinstance(item, dict):
            raise LabelValidationError(f'Nhãn {i} không đúng cấu trúc.')
        try:
            start=float(item.get('start_time'))
            end=float(item.get('end_time'))
        except (TypeError,ValueError):
            raise LabelValidationError(f'Nhãn {i}: thời gian phải là số.') from None
        if not (math.isfinite(start) and math.isfinite(end) and 0 <= start < end <= limit+0.000001):
            raise LabelValidationError(f'Nhãn {i}: phải có 0 ≤ bắt đầu < kết thúc ≤ thời lượng video ({limit:.1f}s).')
        category=item.get('category')
        if category not in CATEGORIES:
            raise LabelValidationError(f'Nhãn {i}: nhóm hành vi không hợp lệ.')
        behavior=str(item.get('behavior') or '').strip()
        if not behavior or len(behavior)>180:
            raise LabelValidationError(f'Nhãn {i}: mô tả hành vi phải có 1–180 ký tự.')
        if type(item.get('alert')) is not bool:
            raise LabelValidationError(f'Nhãn {i}: cần xác định có/không có sự kiện cần cảnh báo.')
        events.append({'start_time':round(start,3),'end_time':round(end,3),
                       'category':category,'behavior':behavior,'alert':item['alert']})
    notes=str(raw.get('notes') or '').strip()[:1200]
    return {'complete':True,'events':sorted(events,key=lambda e:(e['start_time'],e['end_time'])),
            'notes':notes, 'schema_version':1}


def iou(a,b):
    """Temporal intersection-over-union; zero-duration predictions cannot match."""
    try:
        a0,a1=float(a.get('start_time')),float(a.get('end_time'))
        b0,b1=float(b.get('start_time')),float(b.get('end_time'))
    except (ValueError,TypeError,AttributeError):
        return 0.0
    if not all(map(math.isfinite,(a0,a1,b0,b1))) or a1<=a0 or b1<=b0:
        return 0.0
    overlap=max(0,min(a1,b1)-max(a0,b0))
    union=max(a1,b1)-min(a0,b0)
    return overlap/union if union>0 else 0.0


def match_events(predicted, truth, match_by='category', threshold=MATCH_IOU):
    """Maximum-cardinality one-to-one matching with IoU-prioritized candidates."""
    if match_by not in ('category','alert'):
        raise ValueError('Unknown matching type')
    edges=[]
    for pi,p in enumerate(predicted):
        candidates=[]
        for ti,t in enumerate(truth):
            if match_by=='category' and p.get('category')!=t.get('category'):
                continue
            if match_by=='alert' and not (p.get('risk_status') in ('review','priority') and t.get('alert') is True):
                continue
            overlap=iou(p,t)
            if overlap >= threshold:
                candidates.append((ti,overlap))
        edges.append(sorted(candidates,key=lambda v:-v[1]))
    owner={}
    def visit(pi,seen):
        for ti,overlap in edges[pi]:
            if ti in seen:continue
            seen.add(ti)
            if ti not in owner or visit(owner[ti],seen):
                owner[ti]=pi
                return True
        return False
    for pi in sorted(range(len(predicted)),key=lambda j:(-edges[j][0][1] if edges[j] else 0,j)):
        visit(pi,set())
    result=[]
    for ti,pi in owner.items():
        result.append({'predicted_index':pi,'truth_index':ti,
                       'temporal_iou':round(iou(predicted[pi],truth[ti]),4),
                       'start_offset_sec':round(float(predicted[pi]['start_time'])-float(truth[ti]['start_time']),3)})
    return sorted(result,key=lambda v:v['truth_index'])


def _ratio(num,denom):
    return round(num/denom,4) if denom else None


def _score(tp,fp,fn):
    p=_ratio(tp,tp+fp)
    r=_ratio(tp,tp+fn)
    f=round(2*p*r/(p+r),4) if p is not None and r is not None and (p+r)>0 else (0.0 if p is not None and r is not None else None)
    return {'tp':tp,'fp':fp,'fn':fn,'precision':p,'recall':r,'f1':f}


def evaluate(prediction, ground_truth, threshold=MATCH_IOU):
    if not ground_truth or ground_truth.get('complete') is not True:
        return None
    pred=[p for p in (prediction or {}).get('events',[]) if isinstance(p,dict)]
    gt=ground_truth['events']
    matches=match_events(pred,gt,'category',threshold)
    matched_pred={m['predicted_index'] for m in matches}
    matched_truth={m['truth_index'] for m in matches}
    overall=_score(len(matches),len(pred)-len(matches),len(gt)-len(matches))
    categories=[]
    for cat in CATEGORIES:
        ps=[i for i,p in enumerate(pred) if p.get('category')==cat]
        ts=[i for i,t in enumerate(gt) if t['category']==cat]
        if not ps and not ts:continue
        tp=sum(pred[i].get('category')==cat for i in matched_pred)
        categories.append({'category':cat,**_score(tp,len(ps)-tp,len(ts)-tp)})
    pred_alert=[p for p in pred if p.get('risk_status') in ('review','priority')]
    truth_alert=[t for t in gt if t.get('alert')]
    alert_matches=match_events(pred_alert,truth_alert,'alert',threshold)
    alert_score=_score(len(alert_matches),len(pred_alert)-len(alert_matches),len(truth_alert)-len(alert_matches))
    alert_score['false_alerts']=alert_score['fp']
    matched_temporal=[m['temporal_iou'] for m in matches]
    drift=[abs(m['start_offset_sec']) for m in matches]
    return {'matching':'category + temporal IoU, one-to-one', 'iou_threshold':threshold,
            'predicted_events':len(pred),'ground_truth_events':len(gt),
            'event':overall, 'categories':categories,'alerts':alert_score,
            'matched_mean_iou':round(sum(matched_temporal)/len(matches),4) if matches else None,
            'mean_abs_start_offset_sec':round(sum(drift)/len(drift),3) if drift else None,
            'matched_pairs':matches,
            'unmatched_predictions':sorted(set(range(len(pred)))-matched_pred),
            'missed_ground_truth':sorted(set(range(len(gt)))-matched_truth),
            'notes':['Các điểm đo chỉ đúng cho video/phiên được gắn nhãn đầy đủ, không phải độ chính xác tổng quát của Gemini.',
                     'Ghép theo nhóm hành vi và IoU thời gian, không chấm đúng ngữ nghĩa từng mô tả hành động.',
                     'Cảnh báo được chấm riêng dựa trên nhãn cần chú ý do người gắn nhãn đánh giá.',
                     'Chỉ số không xác định được để trống, không thay bằng 100%.']}


def summarize_evaluations(rows):
    """Micro-average across fully annotated sessions only."""
    total={k:{'tp':0,'fp':0,'fn':0} for k in ('event','alerts')}
    for row in rows:
        for key in total:
            for c in total[key]:total[key][c]+=row[key][c]
    return {'labeled_sessions':len(rows), 'event':_score(**total['event']),
            'alerts':_score(**total['alerts']),
            'note':'Micro average theo tổng TP/FP/FN của các phiên đã gắn nhãn; không suy ra cho video chưa được kiểm thử.'}
