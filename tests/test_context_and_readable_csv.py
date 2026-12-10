"""Regression tests for local context fallback and user-readable *real-data* exports.
The simulated provider responses exist only in tests; the shipped UI never shows them.
"""
import csv
import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import ollama_engine
import os_lab
from gemini_engine import AIError


class LocalContextTests(unittest.TestCase):
    def test_video_retries_with_real_subset_and_matching_timestamps(self):
        frames = [{'t': float(i), 'jpeg': bytes([i + 1])} for i in range(6)]
        received = []
        def pretend_chat(prompt, images=None, structured=True):
            received.append((prompt, list(images)))
            if len(images) > 1:
                raise AIError('context', 'not enough context')
            return {'summary': 'Ảnh mẫu', 'people_count': 1, 'limitations': 'Chỉ một ảnh', 'events': []}
        with patch.object(ollama_engine, 'sample_video_windows', return_value=[{'start':0,'end':6,'samples':frames}]), \
             patch.object(ollama_engine, '_chat', side_effect=pretend_chat):
            with self.assertRaises(AIError) as cm:
                ollama_engine.analyze_video('fake.avi', 6)
        self.assertEqual(cm.exception.code,'insufficient_visual')
        self.assertEqual([len(i[1]) for i in received], [6, 3, 2, 1])
        self.assertIn('CHỈ CÓ MỘT KHUNG', received[-1][0])
        self.assertIn('5.0s', received[-1][0])
        self.assertNotIn('0.0s, 1.0s', received[-1][0])

    def test_non_context_failure_never_retried(self):
        frames = [{'t': float(i), 'jpeg': b'x'} for i in range(3)]
        with patch.object(ollama_engine, 'sample_video_windows', return_value=[{'start':0,'end':5,'samples':frames}]), \
             patch.object(ollama_engine, '_chat', side_effect=AIError('unavailable', 'Ollama offline')) as chat:
            with self.assertRaises(AIError) as cm:
                ollama_engine.analyze_video('fake.avi', 5)
        self.assertEqual(cm.exception.code, 'unavailable')
        self.assertEqual(chat.call_count, 1)

    def test_camera_retry_timestamps_use_selected_real_frames(self):
        frames = [{'t': float(i + 10), 'jpeg': bytes([i + 1])} for i in range(4)]
        received = []
        def pretend_chat(prompt, images=None, structured=True, schema=None):
            received.append((prompt, len(images)))
            if len(images) > 2: raise AIError('context', 'context size')
            if schema is ollama_engine.OBSERVATION_SCHEMA:
                return {'observations': []}
            return {'summary':'Ảnh camera', 'people_count':0,'events':[]}
        with patch.object(ollama_engine, '_chat', side_effect=pretend_chat):
            result=ollama_engine.analyze_camera(frames)
        self.assertEqual([i[1] for i in received], [4, 2, 2])
        self.assertEqual(result['input_frames'], 2)
        self.assertIn('Ảnh 1 = 0s; Ảnh 2 = 3.0s', received[-1][0])
        self.assertEqual(result['analysis_completeness'], 'no_events')

    def test_one_frame_context_failure_has_clear_error(self):
        frames = [{'t': 0.0, 'jpeg': b'x'}]
        with patch.object(ollama_engine,'sample_video_windows',return_value=[{'start':0,'end':1,'samples':frames}]), \
             patch.object(ollama_engine,'_chat',side_effect=AIError('context','context')):
            with self.assertRaises(AIError) as cm:
                ollama_engine.analyze_video('fake.avi',1)
        self.assertEqual(cm.exception.code, 'context')
        self.assertIn('OLLAMA_NUM_CTX',str(cm.exception))

    def test_real_http_400_context_retries_locally(self):
        """Real HTTP parsing + retries against a local test stub, never the cloud."""
        import json
        import os
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
        from threading import Thread
        frames = [{'t':float(i),'jpeg':b'one-real-frame'} for i in range(4)]
        seen=[]
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*args): pass
            def do_POST(self):
                data=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                seen.append(len(data['messages'][0]['images']))
                if seen[-1] > 2:
                    status=400
                    body=json.dumps({'error':'request (6934 tokens) exceeds the available context size (4096 tokens), try increasing it'}).encode()
                else:
                    status=200
                    body=json.dumps({'message':{'content':json.dumps({'summary':'Đã xem ảnh', 'people_count':0, 'events':[]})}}).encode()
                self.send_response(status)
                self.send_header('Content-Type','application/json')
                self.send_header('Content-Length',str(len(body)))
                self.end_headers()
                self.wfile.write(body)
        server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
        thread=Thread(target=server.serve_forever,daemon=True)
        thread.start()
        try:
            with patch.dict(os.environ, {'OLLAMA_URL':f'http://127.0.0.1:{server.server_port}'}), \
                 patch.object(ollama_engine,'sample_video_windows',return_value=[{'start':0,'end':4,'samples':frames}]):
                result=ollama_engine.analyze_video('test.avi',duration=4)
            self.assertEqual(seen,[4,2,2])  # last call rechecks 0 events with the same real frames
            self.assertEqual(result['input_frames'],2)
            self.assertEqual(result['context_retries'],1)
            self.assertEqual(result['provider'],'ollama')
        finally:
            server.shutdown();server.server_close();thread.join(timeout=2)

    def test_questions_retry_with_fewer_events_only_on_context(self):
        seen=[]
        def chat(prompt,images=None,structured=True):
            seen.append(prompt)
            if len(seen)==1:raise AIError('context','too long')
            return 'Không đủ dữ liệu'
        with patch.object(ollama_engine,'_chat',side_effect=chat):
            text=ollama_engine.ask_grounded({'summary':'tóm tắt','events':[{'behavior':'A'}]*40},'Gì đang xảy ra?')
        self.assertEqual(text,'Không đủ dữ liệu')
        self.assertEqual(len(seen),2)
        self.assertIn('đã rút gọn',seen[-1])


class ReadableCSVTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.original = os_lab.OS_DB
        os_lab.OS_DB = Path(self.temp.name)/'store.db'
        os_lab.init_db()

    def tearDown(self):
        os_lab.OS_DB = self.original
        self.temp.cleanup()

    def test_summary_has_real_schema_and_no_fake_when_empty(self):
        run = os_lab.monitor.start('experiment', 'gemini', workers=2)
        os_lab.monitor.finish(run)
        content = os_lab.export_summary_csv(run)
        rows = list(csv.reader(io.StringIO(content)))
        data = {row[0]:row[1] for row in rows[1:]}
        self.assertEqual(rows[0], ['Thông tin','Giá trị đo thực tế','Lưu ý'])
        self.assertEqual(data['AI dùng để xử lý'], 'Gemini')
        self.assertEqual(data['RAM Ollama cao nhất (MB)'], 'Không áp dụng')
        self.assertEqual(data['CPU toàn máy trung bình (%)'], '')
        self.assertEqual(data['Số video được đưa vào'], '0')

    def test_resource_time_series_remains_available(self):
        run = os_lab.monitor.start('experiment', 'gemini', workers=1)
        os_lab.monitor.finish(run)
        rows = list(csv.reader(io.StringIO(os_lab.export_csv(run))))
        self.assertEqual(rows[0][0], 'Giây từ lúc bắt đầu')
        self.assertEqual(len(rows), 1)

if __name__ == '__main__':
    unittest.main()
