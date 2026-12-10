"""Runs against the REAL Flask routes when Flask and google-genai are installed.
No real Gemini/Ollama request is issued here.
"""
import importlib.util
import unittest

try:
    REQUIREMENTS_PRESENT=all(importlib.util.find_spec(name) is not None for name in ('flask','google.genai'))
except ModuleNotFoundError:
    REQUIREMENTS_PRESENT=False

@unittest.skipUnless(REQUIREMENTS_PRESENT, 'Requires installed Flask and google-genai')
class TestOSLabAPI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from app import app
        cls.app=app
        cls.app.testing=True

    def test_page_and_empty_history(self):
        with self.app.test_client() as c:
            self.assertEqual(c.get('/os-lab').status_code,200)
            a=c.get('/api/os-lab/runs')
            self.assertEqual(a.status_code,200)
            self.assertIn('runs',a.get_json())
            self.assertTrue(c.get('/api/os-lab/videos').get_json()['ok'])

    def test_invalid_payload_rejected_before_ai_request(self):
        with self.app.test_client() as c:
            r=c.post('/api/os-lab/run',json={'provider':'ollama','session_ids':[]})
            self.assertEqual(r.status_code,400)
            r=c.post('/api/os-lab/run',json={'provider':'ollama','session_ids':['bad']})
            self.assertEqual(r.status_code,400)

    def test_remote_oslab_run_denied(self):
        with self.app.test_client() as c:
            r=c.post('/api/os-lab/run',json={},environ_overrides={'REMOTE_ADDR':'203.0.113.42'})
            self.assertEqual(r.status_code,403)

if __name__ == '__main__':unittest.main()
