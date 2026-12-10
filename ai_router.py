"""Explicit, per-task provider routing. Never silently uploads local data to Gemini."""
from gemini_engine import AIError, provider_gate
import gemini_engine
import os
import ollama_engine

PROVIDERS=('gemini','ollama')


def valid_provider(value,default='gemini'):
    name=(value if value is not None else default)
    if not isinstance(name,str) or name not in PROVIDERS:
        raise AIError('input','Bộ máy AI phải là gemini hoặc ollama.')
    return name


def check(provider):
    p=valid_provider(provider)
    if p=='gemini':
        if not os.getenv('GEMINI_API_KEY','').strip():
            raise AIError('configuration', 'Chưa cấu hình GEMINI_API_KEY. Hãy nhập key trong .env.')
        provider_gate.check()
    else:
        info=ollama_engine.status()
        if not info['available']:raise AIError('unavailable',info['error'])
        if not info['installed']:raise AIError('model','Chưa tải '+info['model']+'. Hãy chạy ollama pull '+info['model'])
    return p


def analyze_video(path,duration=0,*,provider='gemini',focus=None):
    p=valid_provider(provider)
    return (gemini_engine.analyze_video(path,duration,focus=focus) if p=='gemini' else ollama_engine.analyze_video(path,duration,focus=focus))


def analyze_camera(samples,context_summary=None,*,provider='gemini'):
    p=valid_provider(provider)
    return (gemini_engine.analyze_camera(samples,context_summary=context_summary) if p=='gemini' else ollama_engine.analyze_camera(samples,context_summary=context_summary))


def ask_grounded(analysis,question,*,provider='gemini',video_path=None):
    p=valid_provider(provider)
    return (gemini_engine.ask_grounded(analysis,question) if p=='gemini' else ollama_engine.ask_grounded(analysis,question,video_path=video_path))


def status():
    return {'gemini':provider_gate.snapshot(),'ollama':ollama_engine.status()}


def model(provider):
    return gemini_engine.provider_gate.snapshot()['model'] if provider=='gemini' else ollama_engine.model_name()
