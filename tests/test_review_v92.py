"""Review aggregation tests. No Flask, camera, network, or Gemini required."""
import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from review_service import review_overview


def sample_sessions():
    return [
        {'id':'s2','kind':'video','filename':'demo.mp4','status':'completed','created_at':'2026-10-27T12:00:00',
         'analysis':{'events':[
             {'start_time':1,'end_time':2,'behavior':'Walking','risk_status':'normal','verified':False},
             {'start_time':3,'end_time':4,'behavior':'Mất thăng bằng','description':'Ngã','evidence':'Người ngã','risk_status':'review','verified':False},
             {'start_time':5,'end_time':6,'behavior':'Có khói','evidence':'Khói xuất hiện','risk_status':'priority','verified':True},
         ]}},
        {'id':'s1','kind':'camera','filename':'Camera AI','status':'paused','created_at':'2026-10-26T12:00:00',
         'analysis':{'events':[{'start_time':8,'end_time':10,'behavior':'Chuyển động khó xác định','risk_status':'review','verified':False}]}}
    ]


class ReviewCenterTests(unittest.TestCase):
    def test_only_candidates_from_model_are_included(self):
        a=review_overview(sample_sessions())
        self.assertEqual((a['total'],a['pending'],a['reviewed'],a['priority']),(3,2,1,1))
        self.assertEqual([e['behavior'] for e in a['items']],['Có khói','Mất thăng bằng','Chuyển động khó xác định'])
        self.assertEqual([e['event_index'] for e in a['items']],[2,1,0])

    def test_no_sessions_no_fabricated_events(self):
        self.assertEqual(review_overview([])['items'],[])
        self.assertEqual(review_overview([{'analysis':None}])['total'],0)

    def test_filter_limits_and_truncation(self):
        a=review_overview(sample_sessions(),limit=2)
        self.assertEqual(a['total'],3)
        self.assertTrue(a['truncated'])
        self.assertEqual(len(a['items']),2)
        self.assertEqual(a['source_sessions'],2)

    def test_reviewed_only_when_explicitly_true(self):
        sessions=[{'analysis':{'events':[{'risk_status':'review','verified':'true'}]}}]
        self.assertEqual(review_overview(sessions)['pending'],1)

    def test_ignore_invalid_event_entries(self):
        sessions=[{'analysis':{'events':[None,4,'oops',{'risk_status':'unverified'}]}}]
        self.assertEqual(review_overview(sessions)['total'],0)

if __name__=='__main__':
    unittest.main()
