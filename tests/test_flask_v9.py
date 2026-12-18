"""Flask integration tests: run when Flask is installed.
Never calls Gemini. A fake provider is injected only into test code.
"""
import io
import os
import sys
import tempfile
import time
import unittest
from unittest import mock
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
try:
    import flask
except ImportError:
    flask=None

@unittest.skipUnless(flask is not None,'Flask is not installed in the test environment')
class FlaskTest(unittest.TestCase):
    def setUp(self):
        import app
        import data_store
        self.appmod=app;self.data_store=data_store
        self.old_db=data_store.DB_PATH;self.old_uploads=app.UPLOADS;self.old_analyze=app.analyze_video
        self.tmp=tempfile.TemporaryDirectory()
        data_store.DB_PATH=Path(self.tmp.name)/'v9.sqlite3'
        app.UPLOADS=Path(self.tmp.name)/'uploads';app.UPLOADS.mkdir()
        data_store.init_db()
        app.analyze_video=lambda path,duration=0:{'provider':'gemini', 'summary':'Mock TEST ONLY',
            'events':[{'start_time':1,'end_time':2,'behavior':'Trò chuyện','category':'social','risk_status':'normal','evidence':'Cử chỉ','verified':False}],
            'event_count':1,'review_count':0,'priority_count':0,
            'category_stats':{'social':1},'analysis_limitations':'TEST ONLY'}
        self.client=app.app.test_client()
    def tearDown(self):
        self.data_store.DB_PATH=self.old_db
        self.appmod.UPLOADS=self.old_uploads
        self.appmod.analyze_video=self.old_analyze
        self.tmp.cleanup()
    def test_pages(self):
        for page in ['/','/analyze','/history','/dashboard']:
            with self.subTest(page=page):self.assertEqual(self.client.get(page).status_code,200)
    def test_empty_service(self):
        self.assertEqual(self.client.get('/api/system').status_code,200)
        self.assertEqual(self.client.get('/api/sessions').get_json()['sessions'],[])
    def test_upload_queue_result_export_delete(self):
        import cv2
        import numpy as np
        videofile=Path(self.tmp.name)/'sample.mp4'
        writer=cv2.VideoWriter(str(videofile),cv2.VideoWriter_fourcc(*'mp4v'),10,(160,120))
        if not writer.isOpened():self.skipTest('OpenCV MP4 codec not available')
        for _ in range(20):writer.write(np.zeros((120,160,3),dtype=np.uint8))
        writer.release()
        with open(videofile,'rb') as f:
            upload=self.client.post('/api/video/upload',data={'video':(io.BytesIO(f.read()),'clip.mp4')},content_type='multipart/form-data')
        self.assertEqual(upload.status_code,200,upload.get_data(as_text=True))
        s=upload.get_json()['session'];sid=s['id']
        response=self.client.get(f'/api/session/{sid}/video')
        self.assertEqual(response.status_code,200)
        response.close()
        with mock.patch.dict(os.environ,{'GEMINI_API_KEY':'test-stub-not-real'}):
            post=self.client.post(f'/api/video/analyze/{sid}')
        self.assertEqual(post.status_code,202,post.get_data(as_text=True))
        for _ in range(100):
            result=self.client.get(f'/api/session/{sid}').get_json()['session']
            if result['status']=='completed':break
            time.sleep(.02)
        self.assertEqual(result['status'],'completed',result)
        self.assertEqual(result['analysis']['event_count'],1)
        self.assertEqual(self.client.get(f'/api/session/{sid}/export').status_code,200)
        self.assertEqual(self.client.get(f'/api/session/{sid}/events.csv').status_code,200)
        verify=self.client.post(f'/api/session/{sid}/event/0/verify',json={'verified':True})
        self.assertEqual(verify.status_code,200)
        self.assertTrue(self.client.get(f'/api/session/{sid}').get_json()['session']['analysis']['events'][0]['verified'])
        self.assertEqual(self.client.get('/api/system/report.csv').status_code,200)
        # The result may be saved before the worker finishes writing telemetry.
        # Deletion is intentionally rejected while the worker is still active.
        deadline = time.monotonic() + 5
        while sid in self.appmod.scheduler.snapshot()['running_ids'] and time.monotonic() < deadline:
            time.sleep(.02)
        self.assertNotIn(sid, self.appmod.scheduler.snapshot()['running_ids'])
        self.assertEqual(self.client.delete(f'/api/session/{sid}').status_code,200)
        self.assertEqual(self.client.get(f'/api/session/{sid}').status_code,404)
    def test_review_center_reads_only_persisted_alerts(self):
        from data_store import put_session, update_session
        sid='1'*32
        put_session(id=sid, kind='video', status='completed', filename='example.mp4')
        analysis={'summary':'Mock data for testing only', 'events':[
           {'behavior':'Bình thường', 'risk_status':'normal', 'start_time':1, 'end_time':2, 'verified':False},
           {'behavior':'Mất thăng bằng', 'risk_status':'review', 'start_time':3, 'end_time':4,
            'evidence':'Người mất thăng bằng', 'verified':False},
        ]}
        update_session(sid,analysis=analysis)
        r=self.client.get('/api/review/overview')
        self.assertEqual(r.status_code,200)
        summary=r.get_json()
        self.assertEqual((summary['total'],summary['pending'],summary['reviewed']),(1,1,0))
        self.assertEqual(summary['items'][0]['event_index'],1)
        self.assertEqual(self.client.get('/api/review/events.csv').status_code,200)
        self.assertEqual(self.client.post(f'/api/session/{sid}/event/1/verify',json={'verified':True}).status_code,200)
        self.assertEqual(self.client.get('/api/review/overview').get_json()['reviewed'],1)

    def test_live_start_stop_without_external_call(self):
        # Mock device and worker so this test consumes no webcam/API resources.
        import app
        with mock.patch.dict(os.environ, {'GEMINI_API_KEY':'test-stub-not-real'}), \
             mock.patch.object(app.camera,'running',True), \
             mock.patch.object(app.camera,'status',return_value={'running':True,'frame_available':True}), \
             mock.patch.object(app,'_live_process',return_value=None):
            r=self.client.post('/api/live/start')
            self.assertEqual(r.status_code,200,r.get_data(as_text=True))
            sid=r.get_json()['session']['id']
            self.assertEqual(self.client.get('/api/live/status').status_code,200)
            self.assertEqual(self.client.post('/api/live/stop').status_code,200)
            self.assertEqual(self.client.get(f'/api/session/{sid}').get_json()['session']['status'],'completed')

    def test_invalid_files(self):
        r=self.client.post('/api/video/upload',data={'video':(io.BytesIO(b'xyz'),'sample.txt')},content_type='multipart/form-data')
        self.assertEqual(r.status_code,400)
        self.assertEqual(self.client.get('/api/session/../../secret').status_code,404)

if __name__=='__main__':unittest.main()
