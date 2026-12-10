"""Static regressions for the V10 OS Research Focus UI.

These tests inspect shipping templates/scripts and do not synthesize OS measurements.
"""
from pathlib import Path
import unittest

ROOT=Path(__file__).resolve().parents[1]

class TestFocusedInterface(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base=(ROOT/'templates/base.html').read_text(encoding='utf-8')
        cls.history=(ROOT/'templates/history.html').read_text(encoding='utf-8')
        cls.oslab=(ROOT/'templates/os_lab.html').read_text(encoding='utf-8')
        cls.appjs=(ROOT/'static/js/app.js').read_text(encoding='utf-8')
        cls.osjs=(ROOT/'static/js/os-lab.js').read_text(encoding='utf-8')
        cls.v10js=(ROOT/'static/js/v10.js').read_text(encoding='utf-8')

    def test_no_evaluation_ui_or_script(self):
        self.assertNotIn('AI Evaluation Lab',self.base)
        self.assertNotIn('js/v95.js',self.base)
        self.assertNotIn('compact-evaluation',self.history)
        self.assertNotIn('data-v10-score',self.v10js)
        self.assertTrue((ROOT/'evaluation_v95.py').exists(), 'Legacy data/API retained for safe upgrades')

    def test_deep_review_button_removed_without_removing_backend(self):
        self.assertNotIn('Phân tích sâu đoạn này',self.appjs)
        self.assertNotIn('bindDeepButtons(',self.appjs)
        self.assertIn('data-start=',self.appjs)

    def test_session_lists_closed_by_default(self):
        self.assertIn('id="history-sessions-list"',self.history)
        self.assertNotIn('id="history-sessions-list" open',self.history)
        self.assertIn('id="os-history-section"',self.oslab)
        self.assertNotIn('id="os-history-section" open',self.oslab)

    def test_scheduling_advanced_and_fifo_default(self):
        self.assertIn('id="os-advanced-scheduler"',self.oslab)
        self.assertIn('<option value="fifo">FIFO',self.oslab)
        self.assertIn('<option value="priority">Priority',self.oslab)
        self.assertIn('<option value="sjf">SJF',self.oslab)

    def test_single_measured_metric_chart(self):
        self.assertIn('id="os-line-cpu"',self.oslab)
        self.assertNotIn('id="os-line-ram"',self.oslab)
        self.assertNotIn('id="os-line-gpu"',self.oslab)
        self.assertIn('os-chart-explanation',self.oslab)
        self.assertIn('s[conf.key]',self.osjs)
        self.assertNotIn('Math.random(',self.osjs)

    def test_explanation_marks_scope_and_limits(self):
        self.assertIn('không thể quy',self.osjs)
        self.assertIn('bao gồm cả tiến trình khác',self.osjs)
        self.assertNotIn('id="os-conclusion"',self.oslab)
        self.assertNotIn('id="os-study-answer"',self.oslab)

if __name__=='__main__': unittest.main()
