"""V11.3 A/B orchestration tests. All AI callbacks are test doubles; not production measurements."""
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
import time
import unittest

import os_lab
from os_lab_batch import build_plan, ExperimentBatchController
from os_lab_controller import ExperimentController


def sample(sid, secs):
    return {'session_id':sid, 'filename':f'{sid}.mp4', 'path':Path('private')/f'{sid}.mp4', 'duration':secs, 'priority':0}


def wait_for(predicate, seconds=5):
    until=time.monotonic()+seconds
    while time.monotonic()<until:
        result=predicate()
        if result:return result
        time.sleep(.02)
    raise AssertionError('Timed out while waiting for a test callback')


class BatchPlanTests(unittest.TestCase):
    def test_workers_preserves_same_workload_and_changes_only_workers(self):
        plan=build_plan('workers',[sample('a',2),sample('b',5)],3)
        self.assertEqual(len(plan),6)
        self.assertEqual([(p['label'],p['round'],p['workers']) for p in plan],
                         [('A',1,1),('B',1,2),('B',2,2),('A',2,1),('A',3,1),('B',3,2)])
        self.assertTrue(all(p['provider']=='gemini' and p['policy']=='fifo' for p in plan))
        self.assertTrue(all([i['session_id'] for i in p['inputs']]==['a','b'] for p in plan))

    def test_engines_only_changes_provider(self):
        a,b=build_plan('engines',[sample('one',2)])
        self.assertEqual((a['provider'],b['provider']),('gemini','ollama'))
        self.assertEqual((a['workers'],b['workers']),(1,1))

    def test_inputs_selects_short_and_long(self):
        a,b=build_plan('inputs',[sample('short',4),sample('long',9)])
        self.assertEqual(a['inputs'][0]['session_id'],'short')
        self.assertEqual(b['inputs'][0]['session_id'],'long')
        self.assertEqual(a['provider'],b['provider'])

    def test_invalid_and_incomparable_settings(self):
        cases=[('workers',[sample('a',2)],1),('engines',[sample('a',2),sample('b',3)],1),
               ('inputs',[sample('a',8),sample('b',3)],1),('inputs',[sample('a',4),sample('a',4)],1),
               ('workers',[sample('a',2),sample('b',3)],2)]
        for args in cases:
            with self.subTest(args=args):
                with self.assertRaises(ValueError):build_plan(*args)


class BatchExecutionTests(unittest.TestCase):
    def setUp(self):
        self.temp=TemporaryDirectory()
        self.previous=os_lab.OS_DB
        os_lab.OS_DB=Path(self.temp.name)/'os_lab.sqlite3'
        os_lab.init_db()

    def tearDown(self):
        os_lab.OS_DB=self.previous
        self.temp.cleanup()

    def controller(self,analyzer):
        obj=ExperimentBatchController(ExperimentController(analyzer))
        obj.init_db()
        return obj

    def test_real_callbacks_and_persistence(self):
        actual=[]
        def fake_ai(path,duration,provider):actual.append((path.name,provider))
        batch=self.controller(fake_ai)
        plan=build_plan('workers',[sample('a',2),sample('b',3)])
        batch_id=batch.start('workers',plan,1)
        result=wait_for(lambda:batch.get(batch_id) if batch.get(batch_id)['status']!='running' else None)
        self.assertEqual(result['status'],'completed')
        self.assertEqual(result['finished_legs'],2)
        self.assertEqual(result['total_legs'],2)
        self.assertEqual(len(actual),4)
        self.assertEqual(result['results'][0]['run']['worker_limit'],1)
        self.assertEqual(result['results'][1]['run']['worker_limit'],2)
        self.assertNotIn('private/',str(result['plan']))
        self.assertNotIn('private/',str(result))
        self.assertEqual(batch.latest()['id'],batch_id)
        self.assertFalse(batch.busy())
        self.assertEqual(batch.reserved_session_ids(),set())

    def test_failure_stops_b_and_keeps_records(self):
        actual=[]
        def broken(path,duration,provider):
            actual.append(provider)
            raise RuntimeError('simulated AI failure')
        batch=self.controller(broken)
        bid=batch.start('engines',build_plan('engines',[sample('a',2)]))
        result=wait_for(lambda:batch.get(bid) if batch.get(bid)['status']!='running' else None)
        self.assertEqual(result['status'],'failed')
        self.assertEqual(actual,['gemini'])
        self.assertEqual(len(result['results']),1)
        self.assertEqual(result['results'][0]['run']['stats']['jobs_failed'],1)

    def test_cancel_does_not_interrupt_running_ai(self):
        started=Event();release=Event();executed=[]
        def slow_ai(path,duration,provider):
            started.set();release.wait(3);executed.append(provider)
        batch=self.controller(slow_ai)
        bid=batch.start('engines',build_plan('engines',[sample('a',2)]))
        self.assertTrue(started.wait(2))
        self.assertTrue(batch.busy())
        self.assertIn('a',batch.reserved_session_ids())
        batch.cancel()
        release.set()
        result=wait_for(lambda:batch.get(bid) if batch.get(bid)['status'] not in ('running','stopping') else None)
        self.assertEqual(result['status'],'cancelled')
        self.assertEqual(executed,['gemini'])
        self.assertEqual(len(result['results']),1)

    def test_restart_marks_batch_interrupted_without_replay(self):
        batch=self.controller(lambda *a,**kw:None)
        with os_lab.connect() as db:
            db.execute("INSERT INTO os_batches VALUES(?,?,?,?,?,?,?,?,?)",
                       ('a'*32,os_lab.utc_now(),os_lab.utc_now(),'running','workers',1,'[]','[]',None))
        restarted=self.controller(lambda *a,**kw:None)
        self.assertEqual(restarted.get('a'*32)['status'],'interrupted')
        self.assertEqual(restarted.get('a'*32)['finished_legs'],0)


if __name__=='__main__':unittest.main()
