"""Unit tests for pure safety/behavior logic and concurrent persistence.
Run with python -m unittest discover -s tests -v.
"""
import json
import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from analysis_core import normalize_result, classify_error, normalize_event
from task_queue import JobScheduler
from gemini_engine import ProviderGate, AIError

class AnalysisTest(unittest.TestCase):
    def test_no_events(self):
        result=normalize_result({'summary':'Không thấy sự kiện rõ', 'events':[]},duration=10)
        self.assertEqual(result['event_count'],0)
        self.assertEqual(result['priority_count'],0)
    def test_categories(self):
        x=normalize_result({'summary':'ok','events':[{'start_time':1,'end_time':3,'behavior':'Bắt tay','category':'social','risk_status':'normal'}]},duration=10)
        self.assertEqual(x['category_stats']['social'],1)
    def test_no_fake_confidence(self):
        x=normalize_result({'events':[{'start_time':1,'end_time':2,'behavior':'Đi bộ','confidence':99}]},10)
        self.assertNotIn('confidence',x['events'][0])
    def test_priority_needs_evidence(self):
        x=normalize_event({'behavior':'Một người ngã','risk_status':'priority','evidence':''},10)
        self.assertEqual(x['risk_status'],'review')
    def test_time_clamp(self):
        x=normalize_event({'behavior':'Đi lại','start_time':-20,'end_time':99},10)
        self.assertEqual((x['start_time'],x['end_time']),(0,10))
    def test_expression_observation(self):
        x=normalize_event({'behavior':'Trò chuyện','visible_expression':'Mỉm cười'},2)
        self.assertNotIn('visible_expression',x)
    def test_non_finite_time(self):
        x=normalize_event({'behavior':'Đứng','start_time':float('nan')},10)
        self.assertEqual(x['start_time'],0)
    def test_invalid_event_dropped(self):
        self.assertEqual(normalize_result({'events':[{},None,'abc']})['event_count'],0)
    def test_offset_camera(self):
        x=normalize_result({'events':[{'behavior':'Đi bộ','start_time':0,'end_time':2}]},duration=3,offset=8)
        self.assertEqual((x['events'][0]['start_time'],x['events'][0]['end_time']),(8,10))
    def test_risk_counts(self):
        x=normalize_result({'events':[{'behavior':'Ngã','risk_status':'review'},{'behavior':'Khói','risk_status':'priority','evidence':'Thấy khói rõ'}]})
        self.assertEqual((x['review_count'],x['priority_count']),(2,1))
    def test_permission(self):
        self.assertEqual(classify_error('403 PERMISSION_DENIED')[0],'permission')
    def test_quota(self):
        self.assertEqual(classify_error('429 RESOURCE_EXHAUSTED')[0],'quota')
    def test_503(self):
        self.assertEqual(classify_error('503 UNAVAILABLE')[0],'unavailable')
    def test_unknown_error(self):
        self.assertEqual(classify_error('unexpected')[0],'provider')

class GateTest(unittest.TestCase):
    def test_gate_permanent_error_has_pause(self):
        gate=ProviderGate();gate.fail('permission','denied')
        self.assertFalse(gate.snapshot()['available'])
        with self.assertRaises(AIError):gate.check()
        gate.success();self.assertTrue(gate.snapshot()['available'])
    def test_request_count(self):
        gate=ProviderGate();gate.call();gate.call()
        self.assertEqual(gate.snapshot()['requests'],2)

class QueueTest(unittest.TestCase):
    def test_sequential_and_no_duplicate(self):
        lock=threading.Lock();done=[];evt=threading.Event()
        def worker(n):
            with lock:done.append(n)
            evt.set()
        q=JobScheduler(worker,1,3)
        self.assertEqual(q.enqueue('a'),(True,'queued'))
        self.assertTrue(evt.wait(timeout=2))
        self.assertEqual(done,['a'])
    def test_bounded(self):
        blocking=threading.Event();began=threading.Event()
        def work(x):began.set();blocking.wait(2)
        q=JobScheduler(work,1,1)
        self.assertTrue(q.enqueue('a')[0]);self.assertTrue(began.wait(1))
        self.assertTrue(q.enqueue('b')[0])
        self.assertEqual(q.enqueue('c'),(False,'full'))
        self.assertFalse(q.enqueue('b')[0]);blocking.set()

class StorageTest(unittest.TestCase):
    def test_sqlite_sessions(self):
        import data_store
        old=data_store.DB_PATH
        with tempfile.TemporaryDirectory() as td:
            data_store.DB_PATH=Path(td)/'test.sqlite3'
            try:
                data_store.init_db();data_store.put_session(id='x',kind='video',status='uploaded')
                data_store.update_session('x',status='completed',analysis={'summary':'ok','events':[]})
                self.assertEqual(data_store.get_session('x')['analysis']['summary'],'ok')
                self.assertEqual(len(data_store.list_sessions()),1)
                data_store.delete_session('x')
                self.assertIsNone(data_store.get_session('x'))
            finally:data_store.DB_PATH=old

if __name__=='__main__':unittest.main()
