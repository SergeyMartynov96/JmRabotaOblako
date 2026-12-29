import unittest,datetime as dt
from telegram_reports.historical_core import START,END,STORES,resolve_titles
from daily_metrics.core import StructureError
class HistoricalScopeTests(unittest.TestCase):
    def test_exact_inclusive_period(self):
        self.assertEqual(START,dt.date(2025,12,30));self.assertEqual(END-dt.timedelta(days=1),dt.date(2026,1,13))
        self.assertEqual((END-START).days,15)
    def test_ambiguous_address_is_rejected(self):
        titles=[needle for _,needle in STORES]
        self.assertEqual([x.name for x in resolve_titles(titles)],[x[0] for x in STORES])
        with self.assertRaises(StructureError):resolve_titles(titles+[titles[0]+' duplicate'])
