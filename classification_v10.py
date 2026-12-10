"""Danh mục phân loại cố định cho Behavior Vision V10.

5 nhóm hành vi cố định. Phiên bản mới KHÔNG nhận diện biểu cảm.
"unknown" = không đủ bằng chứng (trạng thái kỹ thuật, KHÔNG phải nhãn thứ sáu).

Giữ khóa category cũ để các API / SQLite / công cụ đo OS vẫn tương thích.
"""
from __future__ import annotations

TAXONOMY_VERSION = 'V11.9-behavior-5-v1'
# Lưu ý: khóa 'sport', 'normal', ... là khóa tương thích dữ liệu cũ.
BEHAVIOR_GROUPS = {
    'sport':  ('HV01', 'Di chuyển và vận động', 'Đi bộ, chạy, nhảy, đứng lên, ngồi xuống hoặc vận động rõ ràng.'),
    'work':   ('HV02', 'Học tập và làm việc', 'Đọc, viết, sử dụng máy tính, thao tác với dụng cụ làm việc.'),
    'social': ('HV03', 'Giao tiếp và tương tác', 'Trò chuyện, bắt tay, trao vật, tương tác giữa các người.'),
    'normal': ('HV04', 'Sinh hoạt thường ngày', 'Ăn uống, dọn dẹp, các hoạt động sinh hoạt khác.'),
    'review': ('HV05', 'Sự kiện bất thường', 'Ngã hoặc sự kiện bất thường có bằng chứng cần xem lại.'),
}
UNKNOWN = 'unknown'
BEHAVIOR_CODES = {key: triple[0] for key, triple in BEHAVIOR_GROUPS.items()}
BEHAVIOR_LABELS = {key: triple[1] for key, triple in BEHAVIOR_GROUPS.items()}

def behavior_label(category):
    return BEHAVIOR_LABELS.get(category, 'Chưa đủ dữ liệu')

def validate_ai_labels(raw):
    """Only accept the five behavior groups in new AI events."""
    if not isinstance(raw, dict) or not isinstance(raw.get('events'), list):
        raise ValueError('Kết quả AI phải chứa danh sách events.')
    if len(raw['events']) > 120:
        raise ValueError('Kết quả AI có quá nhiều sự kiện.')
    for i, event in enumerate(raw['events'], 1):
        if not isinstance(event, dict):
            raise ValueError(f'Sự kiện {i} không phải đối tượng.')
        if event.get('category') not in BEHAVIOR_GROUPS:
            raise ValueError(f'Sự kiện {i} không thuộc một trong năm nhóm hành vi.')
    return raw


def instructions():
    groups = '\n'.join(f'- {code}: category="{key}" — {label}. Ví dụ: {examples}'
                       for key, (code, label, examples) in BEHAVIOR_GROUPS.items())
    return (
        '\nHỆ THỐNG CHỈ PHÂN LOẠI NĂM NHÓM HÀNH VI, KHÔNG PHÂN TÍCH BIỂU CẢM.\n'
        'Mọi sự kiện CÓ ĐỦ BẰNG CHỨNG chọn đúng MỘT nhóm hành vi:\n' + groups +
        '\nNếu không quan sát được hành động đáng tin cậy: trả events=[]; '
        'KHÔNG tạo hành động để lấp chỗ trống. '
        'Chỉ mô tả hành động, vật thể, mốc thời gian và bằng chứng. '
        'Không phân tích nét mặt, cảm xúc hoặc biểu cảm. '
        'Ưu tiên hoạt động CHÍNH khi có nhiều động tác nhỏ. '
        'HV05 chỉ dùng khi có bất thường quan sát được, không dùng cho hành động khó xếp nhóm. '
        'risk_status riêng biệt với HV05. Chỉ xuất JSON đúng cấu trúc.\n'
    )
