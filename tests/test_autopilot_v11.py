"""V11 tests: all metrics are controlled fixtures, no real AI/network needed."""
import time
import threading
import unittest
from unittest.mock import patch

from os_autopilot import OSAutopilot, AutopilotUnavailable
from task_queue import JobScheduler


def status(local=True,cloud=True):
    return {'ollama': {'available':local, 'installed':local},
            'gemini': {'configured':cloud,'available':cloud}}


class AutopilotRulesTests(unittest.TestCase):
    def setUp(self):
        self.jobs=[]
        self.queue=JobScheduler(self.jobs.append,max_workers=2,start_paused=True)
        self.controller=OSAutopilot(self.queue,manual_workers=1,auto_max_workers=2,
                                     ai_status=lambda:status(),camera_active=lambda:False,
                                     running_providers=lambda ids:['gemini']*len(ids),
                                     gpu_snapshot=lambda:{'available':True,'vram_used_mb':1200,'vram_total_mb':6000})
        self.metrics=patch.object(self.controller,'_resources',return_value={
            'cpu_percent':20.0,'ram_percent':40.0,'free_vram_mb':4800.0,'gpu_meter_available':True})
        self.metrics.start()

    def tearDown(self):
        self.metrics.stop()
        self.controller.set_mode(False)
        self.controller.shutdown()
        self.queue.shutdown()

    def test_off_default_manual_provider_preserved(self):
        self.assertFalse(self.controller.snapshot()['enabled'])
        x=self.controller.decide(manual_provider='gemini')
        self.assertEqual((x['mode'],x['provider'],x['workers']),('manual','gemini',1))
        self.assertFalse(self.controller.snapshot()['history'])

    def test_autopilot_prefers_local_and_conservative_worker(self):
        self.controller.set_mode(True)
        x=self.controller.decide(manual_provider='gemini',kind='video')
        self.assertEqual((x['provider'],x['workers']),('ollama',1))
        self.assertEqual(self.queue.snapshot()['worker_limit'],1)
        self.assertEqual(x['policy'],'fifo')
        self.assertIn('Ollama',x['reason'])

    def test_never_uses_cloud_without_explicit_consent(self):
        self.controller.ai_status=lambda:status(local=False,cloud=True)
        self.controller.set_mode(True)
        with self.assertRaises(AutopilotUnavailable):
            self.controller.decide(manual_provider='gemini')
        self.controller.set_mode(True,allow_gemini=True)
        self.assertEqual(self.controller.decide()['provider'],'gemini')

    def test_cloud_fallback_on_pressure_requires_consent(self):
        with patch.object(self.controller,'_resources',return_value={
            'cpu_percent':30.0,'ram_percent':92.0,'free_vram_mb':500.0,'gpu_meter_available':True}):
            self.controller.set_mode(True)
            self.assertEqual(self.controller.decide()['provider'],'ollama')
            self.controller.set_mode(True,allow_gemini=True)
            self.assertEqual(self.controller.decide()['provider'],'gemini')

    def test_scaling_when_cloud_has_queue_and_resources(self):
        self.controller.ai_status=lambda:status(local=False,cloud=True)
        self.controller.set_mode(True,allow_gemini=True)
        self.queue.enqueue('video_a',expected_cost=20)
        x=self.controller.decide(manual_provider='ollama',kind='video',duration=2)
        self.assertEqual(x['provider'],'gemini')
        self.assertEqual(x['workers'],2)
        self.assertEqual(x['policy'],'sjf')

    def test_camera_keeps_background_video_concurrency_at_one(self):
        self.controller.ai_status=lambda:status(local=False,cloud=True)
        self.controller.camera_active=lambda:True
        self.controller.set_mode(True,allow_gemini=True)
        self.queue.enqueue('video_a')
        d=self.controller.decide(kind='camera')
        self.assertEqual(d['workers'],1)
        self.assertEqual(d['policy'],'fifo')
        self.assertIn('Camera',d['reason'])

    def test_off_restores_original_worker_and_policy(self):
        self.controller.set_mode(True)
        self.queue.configure(policy='sjf',worker_limit=2)
        self.controller.set_mode(False)
        state=self.controller.snapshot()
        self.assertEqual(state['effective'],{'policy':'fifo','workers':1})
        self.assertFalse(state['enabled'])
        self.assertEqual(state['history'][0]['action'],'mode')

    def test_rejects_unexpected_type(self):
        with self.assertRaises(ValueError):self.controller.set_mode('true')
        with self.assertRaises(ValueError):self.controller.set_mode(True,allow_gemini='yes')

    def test_reconcile_never_increases_ollama_concurrency(self):
        self.controller.set_mode(True,allow_gemini=True)
        self.controller.running_providers=lambda ids:['ollama']*len(ids)
        self.queue.enqueue('a')
        self.queue.enqueue('b')
        self.controller.reconcile()
        self.assertEqual(self.queue.snapshot()['worker_limit'],1)


class ResizableWorkerPoolTests(unittest.TestCase):
    def test_nonpreemptive_worker_limit(self):
        started=[]
        started_two=threading.Event()
        gate=threading.Event()
        def work(name):
            started.append(name)
            if len(started)>=2:started_two.set()
            gate.wait(timeout=2)
        q=JobScheduler(work,max_workers=2,max_queue=4)
        q.configure(worker_limit=1)
        q.enqueue('A');q.enqueue('B')
        deadline=time.monotonic()+1
        while len(started)==0 and time.monotonic()<deadline:time.sleep(.01)
        self.assertEqual(len(started),1)
        self.assertEqual(q.snapshot()['worker_limit'],1)
        q.configure(worker_limit=2)
        self.assertTrue(started_two.wait(timeout=1),'Scaling up should allow another job')
        self.assertEqual(q.snapshot()['running'],2)
        q.configure(worker_limit=1)
        self.assertEqual(q.snapshot()['running'],2,'Scaling down never preempts running jobs')
        gate.set();q.shutdown()

    def test_config_validation(self):
        q=JobScheduler(lambda job:None,max_workers=2)
        for x in (0,3,'2',True):
            with self.assertRaises(ValueError):q.configure(worker_limit=x)
        with self.assertRaises(ValueError):q.configure(policy='unknown')


if __name__=='__main__':
    unittest.main()
