"""Offline vision-language adapter using a loopback-only Ollama endpoint.

Ollama chat accepts images (JPEG bytes base64); video is *sampled*, never uploaded
as an MP4. This is an application VLM, not real-time 30-fps recognition.
"""
from __future__ import annotations
import base64
import json
import math
import logging
import os
import urllib.error
import urllib.parse
import urllib.request
import threading
import time
import re
from pathlib import Path
import numpy as np

import cv2
from analysis_core import normalize_result
from gemini_engine import AIError, GUIDANCE, SCHEMA


def _base_url():
    candidate = os.getenv('OLLAMA_URL', 'http://127.0.0.1:11434').strip().rstrip('/')
    parsed = urllib.parse.urlsplit(candidate)
    # Local AI must remain local; never send images to an arbitrary URL.
    if parsed.scheme != 'http' or parsed.hostname not in ('127.0.0.1', 'localhost', '::1') or parsed.username or parsed.password or parsed.query or parsed.fragment or parsed.path not in ('', '/'):
        raise AIError('configuration', 'OLLAMA_URL phải là http://127.0.0.1:11434 hoặc địa chỉ loopback tương đương.')
    return candidate


def model_name():
    return os.getenv('OLLAMA_MODEL', 'qwen3-vl:4b-instruct').strip() or 'qwen3-vl:4b-instruct'


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise AIError('configuration', 'Ollama nội bộ chuyển hướng sang địa chỉ khác. Đã hủy yêu cầu để bảo vệ video.')


def _request(path, payload=None, timeout=None):
    url = _base_url()+path
    data = json.dumps(payload, ensure_ascii=False).encode('utf-8') if payload is not None else None
    req = urllib.request.Request(url, data=data, headers={'Content-Type': 'application/json'}, method='POST' if data is not None else 'GET')
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())
        with opener.open(req, timeout=timeout or 3) as response:
            return json.load(response)
    except urllib.error.HTTPError as exc:
        text = exc.read(2048).decode('utf-8', errors='replace')
        if exc.code == 404:
            raise AIError('model', 'Không tìm thấy model Ollama. Hãy chạy: ollama pull '+model_name()) from exc
        if exc.code == 400 and 'context' in text.lower() and ('exceed' in text.lower() or 'token' in text.lower()):
            # An expected local limitation, not a network failure: retry with fewer real frames.
            raise AIError('context', 'Dữ liệu ảnh vượt giới hạn context của Ollama. Hệ thống sẽ tự giảm số ảnh để thử lại.') from exc
        raise AIError('provider', f'Ollama HTTP {exc.code}: {text[:250]}') from exc
    except (urllib.error.URLError, TimeoutError, ConnectionError) as exc:
        raise AIError('unavailable', 'Không kết nối được Ollama nội bộ. Hãy mở Ollama và kiểm tra cổng 11434.') from exc
    except (ValueError, UnicodeDecodeError) as exc:
        raise AIError('provider', 'Ollama trả dữ liệu không hợp lệ.') from exc


_STATUS_CACHE={}
_STATUS_LOCK=threading.RLock()

def status():
    name = model_name()
    with _STATUS_LOCK:
        if _STATUS_CACHE.get('model')==name and time.monotonic()-_STATUS_CACHE.get('at',0)<5:
            return dict(_STATUS_CACHE['value'])
    try:
        d = _request('/api/tags', timeout=2)
        names=[x.get('name','') for x in d.get('models', [])]
        present=name in names or (':' not in name and any(n.split(':')[0]==name for n in names))
        result={'available': True, 'installed': present, 'model': name, 'models': names[:25], 'error': None}
    except AIError as exc:
        result={'available': False, 'installed': False, 'model': name, 'models': [], 'error': str(exc)}
    with _STATUS_LOCK:_STATUS_CACHE.update(model=name,at=time.monotonic(),value=result)
    return dict(result)


class _InvalidJSONError(AIError):
    """Malformed JSON content; retry separately from HTTP/context failures."""


def _json_object(text):
    """Parse exactly one JSON object, allowing a fenced response, but never invent fields."""
    text = str(text or '').strip()
    if text.startswith('```'):
        lines = text.splitlines()
        if len(lines) >= 3 and lines[-1].strip() == '```':
            text = '\n'.join(lines[1:-1]).strip()
    try:
        value = json.loads(text)
        if isinstance(value, dict):
            return value
    except (ValueError, TypeError):
        pass
    # Remove harmless prose outside ONE complete JSON object. Invalid object remains invalid.
    start = text.find('{')
    if start >= 0:
        depth = 0; quoted = False; escaped = False
        for i in range(start, len(text)):
            ch = text[i]
            if escaped: escaped = False; continue
            if ch == '\\' and quoted: escaped = True; continue
            if ch == '"': quoted = not quoted; continue
            if not quoted:
                if ch == '{': depth += 1
                elif ch == '}':
                    depth -= 1
                    if depth == 0:
                        try:
                            value = json.loads(text[start:i + 1])
                            if isinstance(value, dict):
                                return value
                        except (ValueError, TypeError):
                            pass
                        break
    raise _InvalidJSONError('provider', 'Local AI không trả JSON hợp lệ.')


def _chat(prompt, images=None, structured=True, schema=None):
    contents = [base64.b64encode(b).decode('ascii') for b in (images or [])]
    payload={'model':model_name(),'stream':False,'think':False,'messages':[{'role':'user','content':prompt, **({'images':contents} if contents else {})}],
             'options':{'temperature':0.1,'num_ctx':max(2048,min(8192,int(os.getenv('OLLAMA_NUM_CTX','8192')))),
                        'num_predict':max(256,min(2048,int(os.getenv('OLLAMA_MAX_OUTPUT_TOKENS','1200'))))},
             'keep_alive':'5m'}
    if structured:payload['format']=schema if schema is not None else SCHEMA
    # Keep model execution serialized to protect 6-GB VRAM when two features are used.
    import threading
    with _INFERENCE_LOCK:
        output = _request('/api/chat',payload,timeout=max(15,min(600,int(os.getenv('OLLAMA_TIMEOUT_SEC','240')))))
    message=str((output.get('message') or {}).get('content') or '').strip()
    if not message:raise AIError('provider','Ollama không trả nội dung.')
    if not structured:return message
    return _json_object(message)


_INFERENCE_LOCK=threading.RLock()


def _jpg(frame, limit=None):
    if limit is None:
        limit = max(256, min(768, int(os.getenv('OLLAMA_IMAGE_MAX_SIDE', '512'))))
    h,w=frame.shape[:2]
    if max(h,w)>limit:
        scale=limit/max(h,w)
        frame=cv2.resize(frame,(max(1,int(w*scale)),max(1,int(h*scale))))
    ok,jpeg=cv2.imencode('.jpg',frame,[int(cv2.IMWRITE_JPEG_QUALITY),75])
    if not ok:raise AIError('input','Không mã hóa được khung hình.')
    return jpeg.tobytes()


def sample_video(path, count=None):
    """Uniform time-sampled JPEGs with source timestamps; no automatic AI claims."""
    cap=cv2.VideoCapture(str(path))
    if not cap.isOpened():
        cap.release()
        raise AIError('input','Local AI không mở được video.')
    try:
        fps=float(cap.get(cv2.CAP_PROP_FPS) or 0)
        frames=int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        if fps<=0 or frames<=0 or not math.isfinite(fps):raise AIError('input','Video thiếu FPS hoặc số khung hình hợp lệ.')
        n=max(1,min(12,int(count or os.getenv('OLLAMA_VIDEO_FRAMES','6'))))
        picks=sorted(set(int(round((frames-1)*i/max(1,n-1))) for i in range(n)))
        items=[]
        for index in picks:
            cap.set(cv2.CAP_PROP_POS_FRAMES,index)
            ok,frame=cap.read()
            if ok and frame is not None:
                items.append({'t':round(index/fps,2),'jpeg':_jpg(frame)})
        if not items:raise AIError('input','Không trích được khung hình từ video.')
        return items
    finally:cap.release()


def sample_video_windows(path, count=None, window_seconds=None):
    """Split REAL video into contiguous time windows with timestamped sampled JPEGs.

    Bounded requests: never quietly process only the first N seconds of a longer
    video. Reject excessive window counts with an actionable error instead.
    """
    count = max(2, min(6, int(count or os.getenv('OLLAMA_VIDEO_FRAMES', '4'))))
    window_seconds = max(4.0, min(30.0, float(window_seconds or os.getenv('OLLAMA_WINDOW_SECONDS', '6'))))
    max_windows = max(1, min(50, int(os.getenv('OLLAMA_MAX_WINDOWS', '20'))))
    cap = cv2.VideoCapture(str(path))
    if not cap.isOpened():
        cap.release()
        raise AIError('input', 'Local AI không mở được video.')
    try:
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 0)
        frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        if fps <= 0 or frames <= 0 or not math.isfinite(fps):
            raise AIError('input', 'Video thiếu FPS hoặc số khung hình hợp lệ.')
        length = frames / fps
        total = max(1, math.ceil(length / window_seconds))
        if total > max_windows:
            raise AIError('input',
                f'Video cần {total} đoạn, vượt giới hạn {max_windows} đoạn của Local AI. '
                'Hãy tăng OLLAMA_MAX_WINDOWS nếu có đủ thời gian xử lý, hoặc dùng video ngắn hơn.')
        output = []
        for n in range(total):
            a = n * window_seconds
            b = min(length, (n + 1) * window_seconds)
            first = min(frames - 1, int(round(a * fps)))
            last = min(frames - 1, max(first, int(round(b * fps)) - 1))
            picks = sorted(set(int(round(first + (last - first) * i / max(1, count - 1)))
                               for i in range(count)))
            samples = []
            for index in picks:
                cap.set(cv2.CAP_PROP_POS_FRAMES, index)
                ok, frame = cap.read()
                if ok and frame is not None:
                    samples.append({'t': round(index / fps, 3), 'jpeg': _jpg(frame)})
            if not samples:
                raise AIError('input', f'Không đọc được khung hình của đoạn {n + 1}/{total}.')
            output.append({'start': round(a, 3), 'end': round(b, 3), 'samples': samples})
        return output
    finally:
        cap.release()



def _focused_empty_window_frames(path, start, end, count=4):
    """Resample REAL source frames within the more visually changing half.

    Used only after the first pass returns no events. It is a sampling heuristic,
    NOT evidence of motion or an automatic event classification. Failure safely
    falls back to the already decoded original frames.
    """
    if end - start < 5.5:
        return []
    cap = cv2.VideoCapture(str(path))
    if not cap.isOpened():
        cap.release()
        return []
    try:
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 0)
        total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        if not 0 < fps < 1000 or total <= 0 or not math.isfinite(fps):
            return []

        def read_at(second):
            index = min(total - 1, max(0, int(round(second * fps))))
            cap.set(cv2.CAP_PROP_POS_FRAMES, index)
            ok, frame = cap.read()
            return (index / fps, frame) if ok and frame is not None else (None, None)

        mid = (start + end) / 2.0
        scores = []
        for left, right in ((start, mid), (mid, end)):
            previous = None
            changes = []
            for n in range(5):
                _, frame = read_at(left + (right - left) * n / 4)
                if frame is None:
                    continue
                gray = cv2.cvtColor(cv2.resize(frame, (64, 48)), cv2.COLOR_BGR2GRAY)
                if previous is not None:
                    changes.append(float(cv2.absdiff(gray, previous).mean()))
                previous = gray
            # A sudden scene cut, edit or camera jump can look much more active
            # than an actual action. Penalize those jumps rather than seeking
            # the highest difference. This is only a frame-selection heuristic.
            scene_cuts = sum(change >= 40 for change in changes)
            moderate_motion = sum(min(change, 30) for change in changes if 1.5 <= change < 40)
            scores.append(moderate_motion / max(1, len(changes)) - 12 * scene_cuts)

        # Prefer coherent evidence to a dramatic cut; equal scores favor the
        # earlier half. Never infer an action from these change scores alone.
        a, b = (mid, end) if scores[1] > scores[0] else (start, mid)
        frames = []
        for n in range(max(2, min(6, int(count)))):
            t, frame = read_at(a + (b - a) * n / (max(2, min(6, int(count))) - 1))
            if frame is not None:
                frames.append({'t': round(t, 3), 'jpeg': _jpg(frame)})
        return frames if len(frames) >= 2 else []
    except (ValueError, cv2.error, OSError):
        return []
    finally:
        cap.release()


def _evenly_spaced(items, count):
    """Take actual observed frames only; never construct artificial video evidence."""
    if count >= len(items):
        return list(items)
    count = max(1, int(count))
    if count == 1:
        return [items[len(items) // 2]]
    indexes = sorted(set(round(i * (len(items) - 1) / (count - 1)) for i in range(count)))
    return [items[i] for i in indexes]


def _reduce_jpeg_resolution(samples, max_side=320):
    """Rescale actual JPEG images only; does not generate new visual evidence."""
    result=[]
    for item in samples:
        try:
            img=cv2.imdecode(np.frombuffer(item['jpeg'],dtype=np.uint8),cv2.IMREAD_COLOR)
            if img is None:
                return None
            old_size=max(img.shape[:2])
            if old_size<=max_side:
                return None
            data=_jpg(img,max_side)
            result.append({**item,'jpeg':data})
        except (ValueError,cv2.error):
            return None
    return result


def _analyze_with_context_fallback(samples, make_prompt, diagnostics=None):
    """Retry ONLY if Ollama explicitly rejects image tokens for context size.

    No mock result, no automatic cloud fallback, and no retry for other errors.
    Each retry keeps timestamps matched with the actual JPEGs selected.
    """
    selected = list(samples)
    retries = 0
    downsized = False
    json_retries = 0
    strict_note = ''
    while True:
        try:
            result = _chat(make_prompt(selected) + strict_note, [item['jpeg'] for item in selected])
            from classification_v10 import validate_ai_labels
            try: validate_ai_labels(result)
            except ValueError as label_exc:
                raise _InvalidJSONError('provider', 'AI trả nhãn không đúng bộ 5×5.') from label_exc
            if diagnostics is not None:
                diagnostics['json_retries'] = json_retries
            return result, selected, retries
        except _InvalidJSONError as exc:
            if json_retries >= 1:
                raise AIError('provider',
                    'Local AI trả JSON sai định dạng sau hai lần thử. '
                    'Hãy giảm số ảnh mỗi đoạn hoặc kiểm tra cấu hình model.') from exc
            json_retries += 1
            strict_note = ('\nYÊU CẦU THỬ LẠI: Chỉ trả về MỘT đối tượng JSON hợp lệ đúng schema, '
                           'không thêm Markdown, không thêm giải thích ngoài JSON. '
                           'Giữ mô tả ngắn gọn và sự kiện có bằng chứng.')
            logging.warning('Ollama invalid JSON, retrying same real frames once.')
        except AIError as exc:
            if exc.code != 'context':
                raise
            if len(selected) <= 1:
                raise AIError('context',
                    'Local AI vẫn vượt giới hạn ngữ cảnh ngay cả với một ảnh. '
                    'Hãy thử OLLAMA_NUM_CTX=8192 trong .env rồi khởi động lại Flask; '
                    'nếu máy thiếu VRAM, thử qwen3-vl:2b.') from exc
            # Preserve at least two frames for a temporal observation where feasible.
            if len(selected) == 2 and not downsized:
                resized = _reduce_jpeg_resolution(selected)
                downsized = True
                if resized:
                    selected = resized
                    retries += 1
                    logging.warning('Ollama context overflow; retrying same two real frames at lower resolution.')
                    continue
            next_count = max(2, len(selected)//2) if len(selected)>2 else 1
            logging.warning('Ollama context overflow; retrying with %s real frames (was %s).',
                            next_count, len(selected))
            selected = _evenly_spaced(selected, next_count)
            retries += 1


def _one_frame_note(selected):
    if len(selected) == 1:
        return ('\nCHỈ CÓ MỘT KHUNG HÌNH. Không thể kết luận chuyển động, '
                'hành động theo thời gian hay những gì xảy ra ngoài khung hình. '
                'Chỉ mô tả đối tượng, tư thế hoặc nét mặt nhìn thấy rõ; '
                'nêu rõ giới hạn trong limitations.')
    return ''


def _append_retry_limitations(result, used_frames, retries):
    if retries:
        explanation = ('Do giới hạn bộ nhớ ngữ cảnh Ollama, kết quả chỉ dựa trên '
                       f'{used_frames} khung hình có thật; có thể bỏ sót diễn biến giữa các ảnh.')
        if used_frames == 1:
            explanation += ' Không đủ dữ liệu để khẳng định hành động chuyển động theo thời gian.'
        previous = str(result.get('analysis_limitations') or '').strip()
        result['analysis_limitations'] = (previous + ' ' + explanation).strip()[:900]
    return result


def _merge_adjacent_events(events):
    """Merge strictly adjacent, clearly identical events from consecutive windows."""
    events = sorted(events, key=lambda e: (e['start_time'], e['end_time']))
    merged = []
    for event in events:
        if merged and (event.get('behavior','').casefold() == merged[-1].get('behavior','').casefold()
                       and event.get('category') == merged[-1].get('category')
                       and event.get('subject') == merged[-1].get('subject')
                       and 0 <= event['start_time'] - merged[-1]['end_time'] <= 0.4):
            previous = merged[-1]
            previous['end_time'] = max(previous['end_time'], event['end_time'])
            for field, maxchars in (('description',700), ('evidence',500)):
                extra = (event.get(field) or '').strip()
                if extra and extra not in previous.get(field, ''):
                    previous[field] = (previous.get(field,'') + ' ' + extra).strip()[:maxchars]
        else:
            merged.append(dict(event))
    return merged


# Small, independent observation/classification schemas. Called only when a normal
# video window returned no events, not on every successful window.
OBSERVATION_SCHEMA = {
    'type': 'object', 'properties': {
        'observations': {'type': 'array', 'items': {
            'type': 'object', 'properties': {
                'start_time': {'type': 'number'}, 'end_time': {'type': 'number'},
                'subject': {'type': 'string'}, 'behavior': {'type': 'string'},
                'description': {'type': 'string'}, 'evidence': {'type': 'string'}},
            'required': ['start_time', 'end_time', 'subject', 'behavior',
                         'description', 'evidence']}}
    }, 'required': ['observations']
}
CLASSIFICATION_SCHEMA = {
    'type': 'object', 'properties': {
        'assignments': {'type': 'array', 'items': {
            'type': 'object', 'properties': {
                'category': {'type': 'string', 'enum': ['sport','work','social','normal','review']},
                'risk_status': {'type': 'string', 'enum': ['normal','review','priority','unverified']},
                'classification_reason': {'type': 'string'}},
            'required': ['category','risk_status','classification_reason']}}
    }, 'required': ['assignments']
}



def _recover_empty_window(selected, window_length, diagnostics=None, *, window_start=None):
    """A bounded 2-stage *real visual* recheck of an empty AI result.

    Observe first with real frames, then classify only observed actions by text.
    Both outputs are validated; the text classifier cannot add observations.
    Visible ongoing activities may be recorded at an observed instant, but a
    single frame cannot prove a movement or its duration. No invented events.
    """
    if len(selected) < 2:
        return []
    diagnostics = diagnostics if diagnostics is not None else {}
    origin = float(selected[0]['t']) if window_start is None else float(window_start)
    timestamps = [round(max(0, float(item['t']) - origin), 2) for item in selected]
    original_timestamps = list(timestamps)
    observe_prompt = (
        'Quan sát NHỮNG ẢNH THẬT theo đúng thứ tự ảnh đính kèm: '
        + '; '.join(f'Ảnh {i+1} = {t}s' for i,t in enumerate(timestamps))
        + '. Đây không phải toàn bộ các khung hình liên tục. '
        'Không gộp các cảnh khác nhau thành một sự kiện. '
        'Trong evidence chỉ ra ít nhất một số ảnh và chi tiết cụ thể quan sát được. '
        'Hãy ghi tối đa 3 HÀNH ĐỘNG hoặc HOẠT ĐỘNG rõ trong ảnh thật: '
        'ví dụ viết, ăn, đọc sách, cầm vật, đi, chạy hoặc tương tác nếu có bằng chứng. '
        'Hoạt động đang diễn ra có thể nhận biết tại một thời điểm khi thao tác và '
        'đối tượng đủ rõ; khi đó start_time=end_time bằng thời điểm ảnh quan sát. '
        'Chỉ mô tả CHUYỂN ĐỘNG khi có sự thay đổi rõ ở nhiều ảnh. '
        'Ảnh rời rạc không có nghĩa phải trả [] nếu hành động được nhìn thấy trực tiếp. '
        'Không suy diễn nội dung không có trong ảnh và không đoán khoảng thời gian giữa các ảnh. '
        'Mốc thời gian từ 0 đến ' + str(round(window_length, 2)) + ' giây. '
        'Nếu không thấy hành động, trả observations=[]. '
        'JSON đúng schema, không giải thích bên ngoài.'
    )
    try:
        observations = _chat(observe_prompt, [x['jpeg'] for x in selected], schema=OBSERVATION_SCHEMA)
    except AIError as exc:
        if exc.code != 'context':
            diagnostics['observation_error'] = exc.code
            return []
        # The secondary check also needs its own bounded context fallback:
        # large images may overflow even if the main request returned JSON.
        small = _reduce_jpeg_resolution(selected, max_side=320)
        if small:
            selected = small
        else:
            selected = _evenly_spaced(selected, max(2, len(selected) // 2))
        diagnostics['observation_context_retries'] = 1
        origin = float(selected[0]['t']) if window_start is None else float(window_start)
        timestamps = [round(max(0, float(item['t']) - origin), 2) for item in selected]
        # Keep the same instructions; only use real timestamps from the new images.
        retry_prompt = observe_prompt.replace(
            '; '.join(f'Ảnh {i+1} = {t}s' for i,t in enumerate(original_timestamps)),
            '; '.join(f'Ảnh {i+1} = {t}s' for i,t in enumerate(timestamps)))
        try:
            observations = _chat(retry_prompt, [x['jpeg'] for x in selected], schema=OBSERVATION_SCHEMA)
        except AIError as retry_exc:
            diagnostics['observation_error'] = retry_exc.code
            return []
    rows = observations.get('observations') if isinstance(observations, dict) else None
    if not isinstance(rows, list):
        return []
    clean = []
    for row in rows[:3]:
        if not isinstance(row, dict):
            continue
        name = str(row.get('behavior') or '').strip()[:150]
        evidence = str(row.get('evidence') or '').strip()[:500]
        description = str(row.get('description') or '').strip()[:700]
        try:
            a, b = float(row.get('start_time')), float(row.get('end_time'))
        except (TypeError, ValueError):
            continue
        if not (math.isfinite(a) and math.isfinite(b) and 0 <= a <= b <= window_length + 0.2):
            continue
        if not name or not evidence or not description:
            continue
        clean.append({'start_time':a, 'end_time':b, 'subject':str(row.get('subject') or 'Đối tượng')[:90],
                      'behavior':name, 'description':description, 'evidence':evidence})
    diagnostics['observations_found'] = len(clean)
    if not clean:
        return []
    from classification_v10 import instructions, validate_ai_labels
    classification_prompt = (
        'Chỉ PHÂN LOẠI chính xác ' + str(len(clean)) + ' hành động ĐÃ QUAN SÁT dưới đây. '
        'Không tạo thêm sự kiện, không thay đổi mô tả, bằng chứng hay thời gian. '
        'Trả assignments theo đúng thứ tự, đúng ' + str(len(clean)) + ' phần tử. '
        'Chọn category đúng một trong năm khóa do hệ thống quy định; '
        'Chỉ chọn nhóm hành vi, không phân tích nét mặt. JSON đúng schema.\n'
        + instructions() + '\nQuan sát có bằng chứng: '
        + json.dumps(clean, ensure_ascii=False)
    )
    # A small VLM can sometimes return too few assignments or invalid JSON.
    # Retry the *classification only* once; never synthesize an observation.
    assignments = None
    for attempt in range(2):
        retry_suffix = ('\nTHỬ LẠI: Chỉ trả đúng danh sách assignments gồm '
                        + str(len(clean)) + ' mục theo thứ tự. Không thêm mục mới.') if attempt else ''
        try:
            assigned = _chat(classification_prompt + retry_suffix, schema=CLASSIFICATION_SCHEMA)
        except AIError as exc:
            diagnostics['classification_error'] = exc.code
            if attempt == 0 and exc.code in ('provider', 'context'):
                continue
            return []
        assignments = assigned.get('assignments') if isinstance(assigned, dict) else None
        if (isinstance(assignments, list) and len(assignments) == len(clean)
                and all(isinstance(row, dict) and row.get('category') in ('sport', 'work', 'social', 'normal', 'review')
                        for row in assignments)):
            if attempt:
                diagnostics['classification_retries'] = attempt
            break
        diagnostics['classification_error'] = 'invalid_assignments'
        assignments = None
    if assignments is None:
        return []
    results = []
    for row, classes in zip(clean, assignments):
        if not isinstance(classes, dict):
            return []
        e = {**row, 'category':classes.get('category'),
             'risk_status':classes.get('risk_status','normal'),
             'classification_reason':str(classes.get('classification_reason') or '')[:450]}
        results.append(e)
    try:
        validate_ai_labels({'events':results})
    except ValueError:
        diagnostics['classification_error'] = 'invalid_labels'
        return []
    diagnostics['recovered_events'] = len(results)
    return results


def analyze_video(path, duration=0, *, focus=None):
    """Analyze each REAL consecutive video window; preserve full-video timeline.

    Never silently fall back to 1 image for the *whole video*. A window reduced
    to one frame is flagged as insufficient temporal evidence and contributes
    no motion events. If all windows are insufficient, return an explicit error.
    """
    windows = sample_video_windows(path)
    summaries = []
    events = []
    details = []
    limitations = []
    total_context_retries = 0
    total_json_retries = 0
    used_frames_total = 0
    good_windows = 0
    recovered_events_total = 0
    observation_rechecks = 0
    people_count = 0
    for number, window in enumerate(windows, start=1):
        a, b = window['start'], window['end']
        samples = window['samples']
        diagnostics = {}
        def prompt_for(selected):
            relative = [round(float(frame['t']) - a, 2) for frame in selected]
            prompt = (GUIDANCE +
                '\nĐây là đoạn ' + str(number) + '/' + str(len(windows)) +
                ' của một video, từ ' + str(round(a, 2)) + ' đến ' + str(round(b,2)) + ' giây.' +
                '\nĐÂY LÀ CÁC ẢNH RỜI RẠC theo đúng thứ tự đã gửi: ' +
                '; '.join(f'Ảnh {i+1} = {t}s' for i,t in enumerate(relative)) +
                '. Không coi các ảnh là một chuỗi chuyển động liên tục.' +
                ' Mọi start_time/end_time phải tương đối từ đầu đoạn, từ 0 đến ' +
                str(round(b-a,2)) + '. KHÔNG dùng thời gian tuyệt đối.' +
                '\nCHỈ ghi sự kiện khi bằng chứng nhìn thấy trong ảnh. '
                'Mọi sự kiện cần nói rõ ảnh số mấy và chi tiết nào làm bằng chứng; '
                'không ghép người hoặc vật từ hai cảnh khác nhau thành một hành động. '
                'Nếu có chuyển cảnh/ảnh ghép/video cắt dựng, hãy coi các cảnh độc lập; '
                'không suy diễn người ở cảnh A sang cảnh B. '
                'Ưu tiên hoạt động đang diễn ra có thao tác nhìn thấy trực tiếp '
                '(ví dụ dọn dẹp, thao tác đồ vật, đọc, viết, ăn, thể thao), '
                'không bắt buộc phải thấy toàn bộ chuyển động mới nhận diện một hoạt động. '
                'Nếu chỉ một ảnh chứng minh hoạt động, đặt start_time=end_time ở giây của ảnh đó. '
                'Nếu nhiều ảnh thực sự cho thấy thay đổi của cùng đối tượng, có thể mô tả chuyển động. '
                'Không tự điền events để đủ số lượng. Trong mỗi đoạn nêu tối đa bốn sự kiện có bằng chứng.')
            if focus:
                prompt += '\nGợi ý kiểm tra (KHÔNG là bằng chứng): ' + str(focus)[:200]
            return prompt + _one_frame_note(selected)
        try:
            raw, selected, retries = _analyze_with_context_fallback(samples, prompt_for, diagnostics)
        except AIError as exc:
            # Failed sections cannot silently disappear: preserve failure as an error.
            raise AIError(exc.code, f'Local AI không xử lý được đoạn {number}/{len(windows)} '
                          f'({a:.0f}–{b:.0f}s): {exc}') from exc
        total_context_retries += retries
        total_json_retries += diagnostics.get('json_retries', 0)
        used_frames_total += len(selected)
        details.append({'start_sec':a, 'end_sec':b, 'frames':len(selected),
                        'context_retries':retries,
                        'json_retries':diagnostics.get('json_retries',0)})
        if len(selected) == 1 and b - a >= 1:
            limitations.append(f'Đoạn {number} ({a:.0f}–{b:.0f}s) chỉ còn một ảnh sau khi giảm context: '
                               'không đủ dữ liệu để kết luận chuyển động.')
            continue
        # Enforce the same fixed labels that Gemini must also use.
        from classification_v10 import validate_ai_labels
        validate_ai_labels(raw)
        if not (raw.get('events') or []) and len(selected) >= 2:
            # Original 8-second / 4-frame inputs may miss brief actions. Use
            # REAL frames sampled more densely from the visually changing half
            # for the existing two-stage observation/classification recheck.
            # No extra recheck is performed for successful windows.
            retry_samples = selected
            if str(os.getenv('OLLAMA_FOCUSED_RECHECK', '1')).strip() not in ('0', 'false', 'False'):
                focused = _focused_empty_window_frames(path, a, b, count=min(4, len(selected)))
                if focused:
                    retry_samples = focused
                    diagnostics['focused_recheck'] = True
            diagnostics['recheck_frames'] = len(retry_samples)
            recovered = _recover_empty_window(retry_samples, b-a, diagnostics, window_start=a)
            if recovered:
                raw['events'] = recovered
                raw['summary'] = ('Quan sát bổ sung: ' + ', '.join(
                    str(item.get('behavior', '')).strip() for item in recovered if item.get('behavior')) + '.')[:600]
        norm = normalize_result(raw, duration=max(0,b-a), offset=a, source='ollama')
        if diagnostics.get('observations_found') is not None:
            observation_rechecks += 1
        recovered_events_total += diagnostics.get('recovered_events', 0)
        details[-1].update({key: diagnostics[key] for key in ('observations_found','recovered_events','classification_error','observation_error','focused_recheck','recheck_frames','observation_context_retries') if key in diagnostics})
        good_windows += 1
        people_count = max(people_count, norm.get('people_count',0))
        # Build the history summary from accepted events, rather than a VLM
        # narrative which may mix separate scenes or contradict its own events.
        if norm.get('events'):
            behaviors = list(dict.fromkeys(str(e['behavior']).strip() for e in norm['events']))
            summaries.append(f'{a:.0f}–{b:.0f}s: ' + ', '.join(behaviors[:4]) + '.')
        else:
            summaries.append(f'{a:.0f}–{b:.0f}s: Chưa xác nhận được hành vi qua ảnh mẫu.')
        events.extend(norm.get('events') or [])
        notice = str(raw.get('limitations') or '').strip()
        if notice: limitations.append(f'Đoạn {number}: {notice[:180]}')
    if good_windows == 0:
        raise AIError('insufficient_visual',
            'Local AI chỉ còn một ảnh trong mỗi đoạn nên không đủ bằng chứng theo thời gian. '
            'Hãy tăng OLLAMA_NUM_CTX=8192 hoặc giảm OLLAMA_VIDEO_FRAMES/OLLAMA_IMAGE_MAX_SIDE.')
    all_events = _merge_adjacent_events(events)
    # normalize_result recalculates stats once across the whole video's real events.
    total_duration = float(duration or windows[-1]['end'])
    result = normalize_result({
        'summary': ' '.join(summaries)[:1500] or 'Không quan sát thấy sự kiện đủ rõ.',
        'people_count':people_count,
        'events':all_events,
        'limitations':' '.join(limitations)[:600] or 'Đầu vào là những ảnh mẫu từ từng đoạn video.'
    }, duration=total_duration, source='ollama')
    if not all_events:
        result['analysis_limitations'] = (
            'Đã hoàn tất suy luận nhưng CHƯA nhận diện được hành vi từ các ảnh mẫu. '
            'Điều này không có nghĩa video không có hoạt động. '
            + result['analysis_limitations'])[:800]
    if good_windows < len(windows):
        result['analysis_limitations'] = (
            f'Chỉ phân tích được {good_windows}/{len(windows)} đoạn có đủ ít nhất hai ảnh. '
            + result['analysis_limitations'])[:800]
    result.update({'model':model_name(), 'input_frames':used_frames_total,
                   'window_count':len(windows), 'processed_windows':good_windows,
                   'context_retries':total_context_retries, 'json_retries':total_json_retries,
                   'window_diagnostics':details,
                   'observation_rechecks':observation_rechecks,
                   'recovered_events':recovered_events_total,
                   'analysis_completeness':('no_events' if not all_events else
                                            'complete' if good_windows==len(windows) else 'partial')})
    return result


def analyze_camera(samples, context_summary=None):
    if not samples:
        raise AIError('input', 'Camera chưa có khung hình.')
    max_images = max(1, min(8, int(os.getenv('OLLAMA_CAMERA_FRAMES', '4'))))
    candidates = list(samples[-max_images:])
    def prompt_for(selected):
        first = float(selected[0]['t'])
        times = [round(float(x['t'])-first, 2) for x in selected]
        prompt = GUIDANCE + ('\nNgữ cảnh cũ chỉ để tham khảo, không là bằng chứng: '
                             + str(context_summary)[:280] if context_summary else '')
        prompt += '\nĐây là các ẢNH RỜI RẠC camera ở ' + ', '.join(str(t)+'s' for t in times)
        prompt += '. Thời gian sự kiện tương đối từ ảnh đầu, không bịa thời gian giữa các ảnh.'
        return prompt + _one_frame_note(selected)
    answer, used, retries = _analyze_with_context_fallback(candidates, prompt_for)
    first = float(used[0]['t'])
    times = [round(float(x['t'])-first, 2) for x in used]
    from classification_v10 import validate_ai_labels
    validate_ai_labels(answer)
    camera_diagnostics = {}
    if not (answer.get('events') or []) and len(used) >= 2:
        # Camera should also get one bounded visual recheck. Never use prior
        # analysis text as evidence or automatically invent a fixed label.
        recovered = _recover_empty_window(
            used, max(times), camera_diagnostics, window_start=first)
        if recovered:
            answer['events'] = recovered
            answer['summary'] = ('Quan sát camera: ' + ', '.join(
                str(event.get('behavior', '')).strip() for event in recovered) + '.')[:600]
        else:
            answer['summary'] = 'Chưa xác nhận được hành vi từ các ảnh camera được cung cấp.'
    result = normalize_result(answer, duration=max(times), offset=first, source='ollama')
    result['analysis_completeness'] = 'complete' if result['events'] else 'no_events'
    if not result['events']:
        result['analysis_limitations'] = (
            'AI đã xử lý xong nhưng chưa nhận diện được hành vi; không có nghĩa camera không có hoạt động. '
            + result['analysis_limitations'])[:800]
    return {**_append_retry_limitations(result, len(used), retries),
            'model': model_name(), 'input_frames': len(used), 'context_retries': retries,
            'recheck_diagnostics': camera_diagnostics}


def _visual_question(question):
    """Only re-open source video for questions likely to need fresh visual facts."""
    q = str(question or '').casefold()
    return any(term in q for term in (
        'bao nhiêu người', 'mấy người', 'đếm người', 'mặc gì', 'áo màu',
        'quần màu', 'màu gì', 'vật gì', 'có con', 'con gì', 'bên trái',
        'bên phải', 'trông như', 'xuất hiện ở đâu', 'thấy những gì',
        'bao nhiêu con', 'vật thể', 'trong khung hình'))


def _visual_answer(path, question, analysis):
    """Read a few ORIGINAL frames on explicit Q&A, never re-use invented descriptions."""
    frames = sample_video(path, count=max(2, min(4, int(os.getenv('OLLAMA_QA_FRAMES', '3')))))
    selected = _evenly_spaced(frames, min(3, len(frames)))
    base = (
        'Bạn chỉ thấy các ảnh tĩnh có thật tại các giây: '
        + ', '.join(str(x['t']) for x in selected)
        + '. Trả lời câu hỏi tiếng Việt dựa trên những ảnh được cung cấp. '
        'Nếu hỏi số người, chỉ nêu số người nhìn thấy trong các ảnh này, '
        'không khẳng định số người duy nhất trên toàn video. '
        'Không đoán phần bị che, sự kiện giữa các ảnh hoặc danh tính. '
        'Trả lời 1–3 câu tự nhiên; nếu thiếu bằng chứng thì nói rõ. '
        + '\nCâu hỏi: ' + question
    )
    retries = 0
    while True:
        try:
            answer = _chat(base, images=[x['jpeg'] for x in selected], structured=False)
            return (answer.strip() + '\n(Ghi chú: trả lời dựa trên '
                    + str(len(selected)) + ' ảnh mẫu, không phải toàn bộ khung hình video.)')
        except AIError as exc:
            if exc.code != 'context' or len(selected) <= 1:
                raise
            retries += 1
            selected = _evenly_spaced(selected, len(selected)-1)


def ask_grounded(analysis, question, *, video_path=None):
    question = str(question or '').strip()[:700]
    if not question:
        raise AIError('input', 'Vui lòng nhập câu hỏi.')
    analysis = analysis or {}
    # If a question needs specific visual facts not stored in the analysis, the
    # server can re-open ONLY the current session's verified uploaded source.
    # Never send the source to Gemini, and never infer video contents from its name.
    if video_path is not None and _visual_question(question):
        path = Path(video_path)
        if path.is_file():
            try:
                return _visual_answer(path, question, analysis)
            except AIError as exc:
                if exc.code not in ('context', 'input'):
                    raise
                # Fall through to textual evidence when visual Q&A is too large.
    compact = {
        'summary': analysis.get('summary'),
        'people_count': analysis.get('people_count'),
        'event_count': analysis.get('event_count'),
        'events': (analysis.get('events') or [])[:24],
        'limitations': analysis.get('analysis_limitations',''),
    }
    prompt = ('Chỉ trả lời tiếng Việt dựa trên kết quả video đã lưu; bạn KHÔNG xem trực tiếp video. '
              'Đây là dữ liệu từ một phép lấy mẫu và có thể thiếu sự kiện. '
              'people_count nếu có là số lượng được ước tính từ các khung quan sát, '
              'không chứng minh tổng số người duy nhất trong video. '
              'Trả lời rõ, ngắn, dẫn mốc thời gian khi có. '
              'Nếu thiếu bằng chứng, nói rõ không thể xác định, không bịa. '
              'Không suy đoán danh tính hoặc cảm xúc thật.\n'
              'Dữ liệu: ' + json.dumps(compact, ensure_ascii=False) + '\nCâu hỏi: ' + question)
    try:
        return _chat(prompt, structured=False)
    except AIError as exc:
        if exc.code != 'context':
            raise
        compact['events'] = (analysis.get('events') or [])[:5]
        compact['summary'] = str(analysis.get('summary') or '')[:500]
        compact['limitations'] = str(analysis.get('analysis_limitations') or '')[:200]
        shorter = ('Chỉ trả lời theo bằng chứng được cung cấp. Nếu thiếu dữ liệu, hãy nói rõ. '
                   'Dữ liệu đã rút gọn để tránh vượt giới hạn context: '
                   + json.dumps(compact, ensure_ascii=False) + '\nCâu hỏi: ' + question)
        try:
            return _chat(shorter, structured=False)
        except AIError as second:
            if second.code == 'context':
                raise AIError('context', 'Hỏi đáp Local AI vượt context ngay cả sau khi rút gọn dữ liệu.') from second
            raise
