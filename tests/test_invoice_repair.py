import unittest
from unittest.mock import patch
from daily_metrics import invoice_repair
from daily_metrics.core import StructureError


class ManualInvoiceRepair(unittest.TestCase):
    def test_scheduled_or_local_execution_cannot_start_browser_or_write(self):
        for env in ({'GITHUB_ACTIONS':'true','GITHUB_EVENT_NAME':'schedule'},
                    {'GITHUB_ACTIONS':'false','GITHUB_EVENT_NAME':'workflow_dispatch'}):
            with self.subTest(env=env),patch.dict('os.environ',env),patch.object(invoice_repair,'sync_playwright') as browser:
                with self.assertRaises(StructureError):invoice_repair.main()
                browser.assert_not_called()

    def test_standard_abzalov_included_without_gazprom_or_namesakes(self):
        from daily_metrics.config import INVOICE_SUPPLIERS
        self.assertEqual(INVOICE_SUPPLIERS[15956],'ИП Абзалов Дамир Ильдарович')
        self.assertTrue({2793,16203,12343}.isdisjoint(INVOICE_SUPPLIERS))
