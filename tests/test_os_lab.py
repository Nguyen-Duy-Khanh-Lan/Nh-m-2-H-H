"""Offline correctness tests; AI stubs here are ONLY for tests, never production."""
import sqlite3
import threading
import time
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import os_lab
from os_lab_controller import ExperimentController
from task_queue import JobScheduler


class OSQueueTests(unittest.TestCase):
    def test_fifo_order(self):
        seen=[]
        q=JobScheduler(lambda id_:seen.append(id_),max_workers=1,policy='fifo',start_paused=True)
        for id_ in ('a','b','c'):self.assertEqual(q.enqueue(id_)[0],True)
        q.start()
        self._join(q,seen)
        self.assertEqual(seen,['a','b','c'])

    def test_sjf_order_uses_estimates(self):
        seen=[]
        q=JobScheduler(lambda id_:seen.append(id_),max_workers=1,policy='sjf',start_paused=True)
        for name,cost in (('long',10),('short',1),('mid',5)):
            q.enqueue(name,expected_cost=cost)
        q.start();self._join(q,seen)
        self.assertEqual(seen,['short','mid','long'])

    def test_priority_order(self):
        seen=[]
        q=JobScheduler(lambda id_:seen.append(id_),max_workers=1,policy='priority',start_paused=True)
        q.enqueue('normal',priority=1)
        q.enqueue('urgent',priority=10)
        q.enqueue('regular',priority=3)
        q.start();self._join(q,seen)
        self.assertEqual(seen,['urgent','regular','normal'])

    def test_queue_legacy_api(self):
        hold=threading.Event()
        q=JobScheduler(lambda job:hold.wait(timeout=1),1,3)
        self.assertEqual(q.snapshot()['policy'],'fifo')
        self.assertTrue(q.enqueue('one')[0])
        self.assertFalse(q.enqueue('one')[0])
        hold.set();q.shutdown()

    def _join(self,q,seen):
        for _ in range(300):
            if len(seen)==3:break
            time.sleep(.01)
        q.shutdown()
        self.assertEqual(len(seen),3)


class OSLabStorageTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.original=os_lab.OS_DB
        os_lab.OS_DB=Path(self.temp.name)/'os_data.sqlite3'
        os_lab.init_db()

    def tearDown(self):
        os_lab.OS_DB=self.original
        self.temp.cleanup()

    def test_no_sample_no_fake_values(self):
        run_id=os_lab.monitor.start('experiment','gemini',sessions=['x'])
        os_lab.monitor.finish(run_id,'completed')
        result=os_lab.get_run(run_id,samples=True)
        self.assertEqual(result['samples'],[])
        self.assertIsNone(result['stats']['gpu_peak_observed'])
        self.assertIsNone(result['stats']['mean_wait_sec'])
        self.assertEqual(result['status'],'completed')
        self.assertEqual(result['host_info']['flask_pid'],__import__('os').getpid())

    def test_recorded_job_and_csv(self):
        run_id=os_lab.monitor.start('experiment','ollama',sessions=['s1'])
        job=os_lab.monitor.add_job(run_id,'s1','private-video.mp4',3,priority=2)
        os_lab.monitor.begin_job(job)
        time.sleep(.015)
        os_lab.monitor.finish_job(job,'completed')
        os_lab.monitor.finish(run_id)
        result=os_lab.get_run(run_id)
        self.assertEqual(result['stats']['jobs_completed'],1)
        self.assertIsNotNone(result['jobs'][0]['waiting_sec'])
        self.assertGreaterEqual(result['jobs'][0]['processing_sec'],0)
        self.assertIsNone(os_lab.get_run('bad-id'))
        data=os_lab.export_csv(run_id)
        self.assertIn('Flask',data)
        self.assertIn('private-video.mp4',os_lab.export_jobs_csv(run_id))

    def test_actual_process_sampling(self):
        run_id=os_lab.monitor.start('analysis','gemini',sessions=['g'])
        time.sleep(1.3)
        os_lab.monitor.finish(run_id)
        samples=os_lab.get_run(run_id,samples=True)['samples']
        self.assertGreaterEqual(len(samples),1, 'Expected >=1 real psutil sample')
        self.assertIsNotNone(samples[0]['machine_ram_pct'])
        self.assertIsNotNone(samples[0]['flask_rss_mb'])
        self.assertIsNone(samples[0]['recording_frames'])

    def test_camera_recorder_counters_recorded_not_invented(self):
        rid=os_lab.monitor.start('camera','gemini',recording_probe=lambda:{'frames_written':12,'frames_dropped':2})
        time.sleep(1.2)
        os_lab.monitor.finish(rid)
        samples=os_lab.get_run(rid,samples=True)['samples']
        self.assertGreater(len(samples),0)
        self.assertEqual(samples[0]['recording_frames'],12)
        self.assertEqual(samples[0]['dropped_frames'],2)
        self.assertGreater(samples[0]['recording_fps_observed'],0)

    def test_controller_runs_real_callback_in_background(self):
        passed=[]
        def fake_analyzer(path,duration,provider):
            passed.append((Path(path).name,provider))
        controller=ExperimentController(fake_analyzer)
        run=controller.start(inputs=[{'session_id':'one','path':'demo.mp4','filename':'demo.mp4','duration':5}],provider='gemini',workers=1)
        for _ in range(100):
            if os_lab.get_run(run)['status']!='running':break
            time.sleep(.03)
        self.assertEqual(os_lab.get_run(run)['status'],'completed')
        self.assertEqual(passed,[('demo.mp4','gemini')])

    def test_controller_priority_independent_of_fifo_order(self):
        seen=[]
        def fake_analyzer(path,duration,provider):seen.append(Path(path).name)
        controller=ExperimentController(fake_analyzer)
        tasks=[{'session_id':'a','path':'first.mp4','filename':'first.mp4','duration':10,'priority':0},
               {'session_id':'b','path':'urgent.mp4','filename':'urgent.mp4','duration':30,'priority':10},
               {'session_id':'c','path':'last.mp4','filename':'last.mp4','duration':2,'priority':5}]
        run=controller.start(inputs=tasks,provider='gemini',policy='priority',workers=1)
        for _ in range(100):
            if os_lab.get_run(run)['status']!='running':break
            time.sleep(.025)
        self.assertEqual(seen,['urgent.mp4','last.mp4','first.mp4'])

    def test_controller_failure_is_recorded_not_faked(self):
        def failing_analyzer(path,duration,provider):raise RuntimeError('AI not responding')
        controller=ExperimentController(failing_analyzer)
        run=controller.start(inputs=[{'session_id':'s','path':'x.mp4','filename':'x.mp4','duration':2}],provider='gemini',workers=1)
        for _ in range(100):
            if os_lab.get_run(run)['status']!='running':break
            time.sleep(.025)
        result=os_lab.get_run(run)
        self.assertEqual(result['status'],'completed_with_errors')
        self.assertEqual(result['jobs'][0]['status'],'failed')
        self.assertEqual(result['stats']['jobs_completed'],0)

    def test_local_overcommit_denied(self):
        ctrl=ExperimentController(lambda path,dur,provider:None)
        with self.assertRaises(ValueError):
            ctrl.start(inputs=[{'session_id':'s','path':'x','filename':'x','duration':1}],provider='ollama',workers=2)

    def test_interrupted_run_recovered(self):
        rid=os_lab.monitor.start('analysis','gemini')
        os_lab.init_db()
        self.assertEqual(os_lab.get_run(rid)['status'],'interrupted')
        os_lab.monitor.finish(rid,'completed')
        self.assertEqual(os_lab.get_run(rid)['status'],'interrupted')


if __name__ == '__main__':unittest.main()
