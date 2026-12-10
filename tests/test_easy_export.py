"""User-readable exports use recorded data only, never examples."""
import csv
import io
import tempfile
import unittest
from pathlib import Path
import os_lab

class EasyExportTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.before=os_lab.OS_DB
        os_lab.OS_DB=Path(self.tmp.name)/'lab.sqlite3'
        os_lab.init_db()
    def tearDown(self):
        os_lab.OS_DB=self.before
        self.tmp.cleanup()
    def test_simple_resource_csv_uses_real_values_and_names(self):
        run=os_lab.monitor.start('experiment','gemini',workers=2)
        os_lab.monitor.finish(run)
        rows=list(csv.reader(io.StringIO(os_lab.export_csv(run))))
        self.assertEqual(rows[0][0],'Giây từ lúc bắt đầu')
        self.assertEqual(rows[0][2],'RAM toàn máy (%)')
        self.assertEqual(len(rows),1) # No fabricated observations
    def test_simple_jobs_csv(self):
        run=os_lab.monitor.start('experiment','gemini',workers=2)
        jid=os_lab.monitor.add_job(run,'sess','=formula()',10)
        os_lab.monitor.begin_job(jid)
        os_lab.monitor.finish_job(jid,'completed')
        os_lab.monitor.finish(run)
        rows=list(csv.reader(io.StringIO(os_lab.export_jobs_csv(run))))
        self.assertEqual(rows[0],['Video','AI','Thuật toán','Số worker','Trạng thái','Chờ (giây)','Xử lý (giây)','Tổng thời gian (giây)'])
        self.assertEqual(rows[1][0],"'=formula()")
        self.assertEqual(rows[1][4],'Hoàn tất')
        self.assertGreaterEqual(float(rows[1][6]),0)

if __name__=='__main__':unittest.main()
