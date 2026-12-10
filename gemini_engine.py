"""Gemini-first behavioral analysis: video, sampled camera frames, grounded Q&A.
Only observable actions and evidence; no facial-expression analysis.
"""
from __future__ import annotations
import json
import logging
import mimetypes
import os
import threading
import time
from pathlib import Path
from analysis_core import classify_error, normalize_result
from classification_v10 import BEHAVIOR_GROUPS, instructions, validate_ai_labels

SCHEMA = {
  'type': 'object',
  'properties': {
    'summary': {'type': 'string'}, 'people_count': {'type': 'integer'},
    'limitations': {'type': 'string'},
    'events': {'type': 'array', 'items': {
      'type': 'object', 'properties': {
        'start_time': {'type': 'number'}, 'end_time': {'type': 'number'},
        'subject': {'type': 'string'}, 'behavior': {'type': 'string'},
        'category': {'type': 'string', 'enum': list(BEHAVIOR_GROUPS)},
        'risk_status': {'type': 'string', 'enum': ['normal','review','priority','unverified']},
        'description': {'type': 'string'}, 'evidence': {'type': 'string'},
        'classification_reason': {'type': 'string'},
      }, 'required': ['start_time','end_time','subject','behavior','category','risk_status','description','evidence']
    }}
  }, 'required': ['summary','people_count','limitations','events']
}

GUIDANCE = '''Bạn là công cụ phân tích video cho một dự án học thuật.
Nhận diện hành động cụ thể nhưng CHỈ phân loại vào 5 nhóm hành vi được cung cấp bên dưới.
Viết tiếng Việt, tập trung vào hành động cụ thể chứ không liệt kê tư thế đơn giản khi không cần thiết.
category là nhóm hành vi do hệ thống quy định, không phải nhãn tự do.
Tình trạng risk_status: normal / review / priority / unverified.
Chỉ dùng priority khi bằng chứng hình ảnh đủ rõ về sự kiện cần người xem kiểm tra sớm. Không kết luận cá nhân có ý định xấu.
Mỗi event phải có thời điểm (giây tính từ đầu đoạn), chủ thể mô tả chung, hành vi ngắn, giải thích, và bằng chứng QUAN SÁT ĐƯỢC.
Nếu hình mờ hoặc chỉ có một khung hình, ghi unverified, không bịa tình tiết, không đoán diễn biến bị bỏ lỡ.
Không nhận diện biểu cảm hay cảm xúc; chỉ tập trung hành vi.
Không nhận dạng cá nhân, nhân khẩu học, khuôn mặt, tên, hoặc các thuộc tính nhạy cảm.
Không tạo số confidence %; không làm tròn phóng đại độ chính xác. Gộp các khoảng liên tiếp cùng một hoạt động.
Nếu không thấy sự kiện đáng tin cậy, trả events=[] và nói rõ trong summary/limitations.
Đầu ra phải đúng JSON schema.
''' + instructions()

class AIError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code

class ProviderGate:
    def __init__(self):
        self.lock = threading.RLock()
        self.until = 0.0
        self.code = None
        self.message = ''
        self.requests = 0
    def check(self):
        with self.lock:
            if time.monotonic() < self.until:
                raise AIError(self.code or 'cooldown', self.message or 'Gemini đang tạm dừng sau lỗi gần đây.')
    def call(self):
        with self.lock: self.requests += 1
    def success(self):
        with self.lock:
            self.until = 0
            self.code = None
            self.message = ''
    def fail(self, code, message):
        with self.lock:
            self.code, self.message = code, message
            self.until = time.monotonic() + {'permission':3600,'quota':600,'unavailable':60}.get(code, 0)
    def snapshot(self):
        with self.lock:
            left = max(0, int(self.until-time.monotonic()))
            return {'configured': bool(os.getenv('GEMINI_API_KEY','').strip()),
                    'model': os.getenv('GEMINI_MODEL','gemini-3.6-flash'),
                    'requests': self.requests, 'available': left==0,
                    'error_code': self.code if left else None,
                    'error': self.message if left else None, 'retry_after_sec':left}

provider_gate = ProviderGate()

def _client():
    key = os.getenv('GEMINI_API_KEY','').strip()
    if not key:
        raise AIError('configuration','Chưa cấu hình GEMINI_API_KEY. Hãy điền trong .env và khởi động lại website.')
    try:
        from google import genai
        from google.genai import types
    except ImportError as exc:
        raise AIError('configuration', 'Thiếu google-genai; chạy pip install -r requirements.txt.') from exc
    opts = types.HttpOptions(
        timeout=max(10000,int(os.getenv('GEMINI_HTTP_TIMEOUT_MS','90000'))),
        retry_options=types.HttpRetryOptions(
            attempts=max(1,min(3,int(os.getenv('GEMINI_RETRY_ATTEMPTS','2')))),
            initial_delay=2, exp_base=2, max_delay=10, jitter=.3,
            http_status_codes=[502,503,504]))
    return genai.Client(api_key=key, http_options=opts), types

def _generate(parts, *, structured=True, client=None, types=None):
    provider_gate.check()
    if client is None: client, types = _client()
    cfg = {'temperature':.1}
    if structured:
        cfg.update(response_mime_type='application/json', response_json_schema=SCHEMA)
    provider_gate.call()
    try:
        response = client.models.generate_content(
            model=os.getenv('GEMINI_MODEL','gemini-3.6-flash'),
            contents=parts, config=types.GenerateContentConfig(**cfg))
        output = getattr(response,'parsed',None)
        if structured:
            if not isinstance(output,dict):
                output = json.loads((response.text or '').strip())
            if not isinstance(output,dict):
                raise ValueError('Không nhận được object JSON từ Gemini')
        else:
            output = str(getattr(response,'text','') or '').strip()
            if not output: raise ValueError('Gemini trả lời rỗng')
        provider_gate.success()
        return output
    except Exception as exc:
        code,msg = classify_error(exc)
        provider_gate.fail(code,msg)
        logging.warning('Gemini request failed (%s): %s', code, type(exc).__name__)
        raise AIError(code,msg) from exc

def analyze_video(path, duration=0, *, focus=None):
    """Analyze actual uploaded video, not sample/local pose; never fabricates events."""
    client, types = _client()
    path = str(path)
    mime = mimetypes.guess_type(path)[0] or 'video/mp4'
    prompt = GUIDANCE+'\nĐây là video tải lên. Mốc thời gian tính từ đầu video. Phân tích sự kiện chính với dữ liệu nhìn thấy.'
    if focus:
        prompt += ('\nĐây là đoạn video được kiểm tra lại. Nhận định lần đầu chỉ là giả thuyết: '
                   + str(focus)[:350] + '. Hãy đánh giá độc lập từ hình ảnh, không mặc định nhận định trước đúng. '
                   + 'Chỉ mô tả những gì thực sự thấy, nêu trường hợp không đủ bằng chứng.')
    size = Path(path).stat().st_size
    inline = float(os.getenv('GEMINI_INLINE_MAX_MB','12'))*1024**2
    remote = None
    try:
        if size <= inline:
            # from_bytes works on current google-genai SDK; safer without HTTP-hosted URI.
            parts=[types.Part.from_bytes(data=Path(path).read_bytes(), mime_type=mime), prompt]
        else:
            provider_gate.check()
            remote = client.files.upload(file=path)
            deadline=time.monotonic()+180
            while getattr(getattr(remote,'state',None),'name','ACTIVE') == 'PROCESSING':
                if time.monotonic()>deadline: raise AIError('timeout','Hết thời gian chờ Gemini tiếp nhận video.')
                time.sleep(2)
                remote = client.files.get(name=remote.name)
            if getattr(getattr(remote,'state',None),'name','ACTIVE') == 'FAILED':
                raise AIError('provider','Gemini không xử lý được file video tải lên.')
            parts=[remote,prompt]
        return normalize_result(validate_ai_labels(_generate(parts,client=client,types=types)), duration=duration)
    except AIError:
        raise
    except Exception as exc:
        code,msg=classify_error(exc)
        provider_gate.fail(code,msg)
        raise AIError(code,msg) from exc
    finally:
        # Best-effort remote cleanup; avoids keeping uploaded video in provider storage.
        if remote is not None:
            try: client.files.delete(name=remote.name)
            except Exception: logging.warning('Could not delete Gemini remote temporary upload')

def analyze_camera(samples, context_summary=None):
    """samples = [{jpeg: bytes, t: float}]; result timestamps in camera session seconds."""
    if not samples: raise AIError('input','Camera chưa có khung hình để phân tích.')
    client,types = _client()
    first_t=float(samples[0]['t']); last_t=float(samples[-1]['t'])
    span=max(0, last_t-first_t)
    context_note=('', '\nTóm tắt cửa sổ trước, CHỈ để hiểu bối cảnh (không phải bằng chứng cho cửa sổ hiện tại): '+str(context_summary)[:400])[bool(context_summary)]
    parts=[GUIDANCE+context_note+f'\nĐây là {len(samples)} ảnh lấy mẫu tuần tự từ camera tại thời điểm '
           + ', '.join(f'{float(s["t"])-first_t:.1f}s' for s in samples)
           + '. Không suy đoán những gì xảy ra giữa hai ảnh. Trả start_time/end_time tương đối từ ảnh đầu.']
    for s in samples:
        parts.append(types.Part.from_bytes(data=s['jpeg'],mime_type='image/jpeg'))
    return normalize_result(validate_ai_labels(_generate(parts,client=client,types=types)),duration=span,offset=first_t)

def ask_grounded(analysis, question):
    question=str(question or '').strip()[:700]
    if not question: raise AIError('input','Vui lòng nhập câu hỏi.')
    compact={'summary':analysis.get('summary'), 'events':analysis.get('events',[])[:100],
             'analysis_limitations':analysis.get('analysis_limitations','')}
    client, types = _client()
    prompt=('Bạn trả lời chỉ dựa trên dữ liệu đã phân tích sau đây, không xem trực tiếp video. '
            'Nếu chưa có bằng chứng, nêu rõ chưa xác định. Không thêm sự kiện không có trong dữ liệu. '
            'Nêu mốc thời gian khi có thể; chỉ trả tiếng Việt, ngắn gọn. '
            'Không suy đoán trạng thái tinh thần từ nét mặt.\n'
            +json.dumps(compact, ensure_ascii=False)+'\nCâu hỏi: '+question)
    return _generate([prompt],structured=False,client=client,types=types)
