"""Real Flask route checks when the project's runtime dependencies are installed."""
import importlib.util
import unittest

try:
    ENABLED=(importlib.util.find_spec('flask') is not None and
             importlib.util.find_spec('google.genai') is not None)
except (ModuleNotFoundError,AttributeError):
    ENABLED=False


@unittest.skipUnless(ENABLED,'Requires Flask and google-genai')
class AutopilotAPITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from app import app, autopilot
        cls.app=app
        cls.controller=autopilot
        cls.app.testing=True

    def setUp(self):
        self.controller.set_mode(False,allow_gemini=False)

    def tearDown(self):
        self.controller.set_mode(False,allow_gemini=False)

    def test_default_off_and_enable_disable(self):
        with self.app.test_client() as client:
            a=client.get('/api/autopilot')
            self.assertEqual(a.status_code,200)
            self.assertFalse(a.get_json()['autopilot']['enabled'])
            b=client.post('/api/autopilot',json={'enabled':True})
            self.assertEqual(b.status_code,200)
            self.assertTrue(b.get_json()['autopilot']['enabled'])
            self.assertEqual(client.get('/api/system').get_json()['autopilot']['mode'],'auto')
            c=client.post('/api/autopilot',json={'enabled':False})
            self.assertFalse(c.get_json()['autopilot']['enabled'])
            self.assertEqual(c.get_json()['autopilot']['effective']['policy'],'fifo')
            self.assertEqual(client.get('/api/autopilot/history.csv').status_code,200)

    def test_remote_does_not_enable_autopilot(self):
        with self.app.test_client() as client:
            res=client.post('/api/autopilot',json={'enabled':True},
                            environ_overrides={'REMOTE_ADDR':'203.0.113.12'})
            self.assertEqual(res.status_code,403)
            self.assertFalse(self.controller.snapshot()['enabled'])

    def test_bad_payload_rejected(self):
        with self.app.test_client() as client:
            for payload in ({'enabled':'yes'},{'enabled':True,'unexpected':1},
                            {'allow_gemini':True},[]):
                response=client.post('/api/autopilot',json=payload)
                self.assertEqual(response.status_code,400)


if __name__=='__main__':unittest.main()
