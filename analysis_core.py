"""Pure validation, grouping and evidence rules for Gemini output.
No labels from this module are treated as measured confidence or diagnoses.
"""
from __future__ import annotations
import math
from collections import Counter
from classification_v10 import (TAXONOMY_VERSION, BEHAVIOR_GROUPS, BEHAVIOR_CODES,
    BEHAVIOR_LABELS, UNKNOWN, behavior_label)

CATEGORIES = ("normal", "work", "sport", "social", "review", "unknown")
RISK_STATES = ("normal", "review", "priority", "unverified")


def _clean_text(value, limit=600):
    return str(value or "").strip()[:limit]


def _float(value, default=0.0):
    try:
        number = float(value)
        return number if math.isfinite(number) else default
    except (TypeError, ValueError):
        return default


def normalize_event(raw, duration=0, offset=0):
    if not isinstance(raw, dict):
        return None
    behavior = _clean_text(raw.get('behavior'), 150)
    if not behavior:
        return None
    a = max(0, _float(raw.get('start_time')))
    b = max(a, _float(raw.get('end_time'), a))
    if duration > 0:
        a, b = min(a, duration), min(b, duration)
    category = _clean_text(raw.get('category'), 40).lower()
    risk = _clean_text(raw.get('risk_status'), 40).lower()
    if category not in CATEGORIES: category = 'unknown'
    if risk not in RISK_STATES: risk = 'unverified'
    # Unknown evidence cannot be escalated to urgent without a visible explanation.
    evidence = _clean_text(raw.get('evidence'), 500)
    if risk == 'priority' and not evidence: risk = 'review'
    return {
        'taxonomy_version': TAXONOMY_VERSION,
        'behavior_group': BEHAVIOR_CODES.get(category),
        'category_label': behavior_label(category),
        'start_time': round(a + offset, 2), 'end_time': round(b + offset, 2),
        'subject': _clean_text(raw.get('subject'), 90) or 'Đối tượng trong video',
        'behavior': behavior, 'category': category, 'risk_status': risk,
        'description': _clean_text(raw.get('description'), 700),
        'evidence': evidence,
        'classification_reason': _clean_text(raw.get('classification_reason'), 450),
        'verified': False,
    }


def normalize_result(raw, duration=0, offset=0, source='gemini'):
    if not isinstance(raw, dict):
        raise ValueError('Kết quả AI không phải đối tượng JSON.')
    events = [normalize_event(e, duration, offset) for e in (raw.get('events') or [])[:120]]
    events = sorted((e for e in events if e), key=lambda e: (e['start_time'], e['end_time']))
    counts = Counter(e['category'] for e in events)
    return {
        'provider': source, 'summary': _clean_text(raw.get('summary'), 1500) or 'Không đủ thông tin để tóm tắt.',
        'people_count': max(0, min(100, int(_float(raw.get('people_count'), 0)))),
        'events': events, 'taxonomy_version': TAXONOMY_VERSION,
        'category_labels': dict(BEHAVIOR_LABELS),
        'category_stats': {key: counts.get(key, 0) for key in CATEGORIES},
        'unclassified_behavior_count': counts.get(UNKNOWN, 0),
        'event_count': len(events),
        'review_count': sum(e['risk_status'] in ('review', 'priority') for e in events),
        'priority_count': sum(e['risk_status'] == 'priority' for e in events),
        'analysis_limitations': _clean_text(raw.get('limitations'), 600) or 'Kết quả AI cần người dùng kiểm tra bằng video gốc.',
    }


def classify_error(error):
    message = str(error).lower()
    if '403' in message or 'permission_denied' in message or 'denied access' in message:
        return 'permission', 'Gemini 403: project không được cấp quyền. Kiểm tra quyền truy cập trong Google AI Studio; không thể sửa bằng cách thử lại liên tục.'
    if '429' in message or 'resource_exhausted' in message or 'quota' in message or 'rate limit' in message:
        return 'quota', 'Gemini 429: project đã chạm giới hạn sử dụng. Hãy kiểm tra quota và chỉ thử lại khi có hạn mức.'
    if '503' in message or 'unavailable' in message or '502' in message or '504' in message:
        return 'unavailable', 'Gemini tạm thời không khả dụng (502/503/504). Có thể thử lại sau.'
    if '404' in message or 'not found' in message:
        return 'model', 'Model hoặc API không được hỗ trợ với tài khoản hiện tại; kiểm tra GEMINI_MODEL.'
    if 'api key' in message or 'api_key' in message or '401' in message:
        return 'api_key', 'API key không hợp lệ hoặc thiếu quyền truy cập.'
    return 'provider', 'Gemini không phân tích thành công. Xem nhật ký ứng dụng để kiểm tra chi tiết.'
