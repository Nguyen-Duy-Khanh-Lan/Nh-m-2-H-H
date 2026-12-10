"""Human-in-the-loop review feed, computed only from persisted Gemini events.

`verified` means the operator reviewed an event; it does NOT mean that AI
classification was correct. This module never assigns labels or scores.
"""
from __future__ import annotations

REVIEW_STATES = {'review', 'priority'}


def review_overview(sessions, limit=120):
    """Summarize stored alert candidates and source sessions. No synthetic entries."""
    items = []
    for session in sessions:
        analysis = session.get('analysis') or {}
        for index, event in enumerate(analysis.get('events') or []):
            if not isinstance(event, dict) or event.get('risk_status') not in REVIEW_STATES:
                continue
            items.append({
                'session_id': session.get('id'),
                'kind': session.get('kind'),
                'filename': session.get('filename') or 'Camera AI',
                'session_status': session.get('status'),
                'created_at': session.get('created_at'),
                'event_index': index,
                'start_time': event.get('start_time', 0),
                'end_time': event.get('end_time', 0),
                'behavior': event.get('behavior', ''),
                'description': event.get('description', ''),
                'evidence': event.get('evidence', ''),
                'risk_status': event['risk_status'],
                'verified': event.get('verified') is True,
                'review_decision': event.get('review_decision'),
            })
    # Sessions are supplied newest-first by the repository; newest event within
    # each session comes first, while indices still match the stored event array.
    items.sort(key=lambda x: (x['created_at'] or '', float(x.get('start_time') or 0)), reverse=True)
    reviewed = sum(e['verified'] for e in items)
    priority = sum(e['risk_status'] == 'priority' for e in items)
    return {
        'total': len(items),
        'pending': len(items) - reviewed,
        'reviewed': reviewed,
        'priority': priority,
        'items': items[:max(0, int(limit))],
        'truncated': len(items) > limit,
        'source_sessions': len(sessions),
    }
