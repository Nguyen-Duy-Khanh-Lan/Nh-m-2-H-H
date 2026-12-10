"""Regression tests for the user-requested compact OS UI (no AI call)."""
import unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
class TestCompactOSUI(unittest.TestCase):
    def test_lab_has_no_redundant_commentary_sections(self):
        html=(ROOT/'templates/os_lab.html').read_text(encoding='utf-8')
        js=(ROOT/'static/js/os-lab.js').read_text(encoding='utf-8')
        for unwanted in ('4. Nhận xét từ số liệu','5. Trả lời câu hỏi nghiên cứu','os-conclusion-box','os-study-answer'):
            self.assertNotIn(unwanted,html)
        for required in ('id="os-compare"','id="os-export-samples"','id="os-export-jobs"','id="os-chart"','id="os-study-mode"'):
            self.assertIn(required,html)
        self.assertNotIn("$('os-conclusion')",js)
        self.assertNotIn("$('os-study-answer')",js)
    def test_autopilot_card_only_switch_and_status(self):
        html=(ROOT/'templates/autopilot_panel.html').read_text(encoding='utf-8')
        js=(ROOT/'static/js/os-autopilot.js').read_text(encoding='utf-8')
        self.assertEqual(html.count('type="checkbox"'),1)
        self.assertIn('id="bv-autopilot-toggle"',html)
        self.assertNotIn('bv-auto-cloud',html)
        self.assertNotIn('bv-auto-log',html)
        self.assertIn('allow_gemini:false',js)
        self.assertIn('restoreManual()',js)
    def test_os_lab_explicit_reanalysis_vs_history(self):
        html=(ROOT/'templates/os_lab.html').read_text(encoding='utf-8')
        self.assertIn('AI xử lý lại video',html)
        self.assertIn('không chạy lại AI',html)
if __name__=='__main__': unittest.main()
