import datetime as dt,unittest
from unittest.mock import Mock,patch
from types import SimpleNamespace
from telegram_reports import secondary
from telegram_reports.transport import BotError

class Secondary(unittest.TestCase):
    def setUp(self):
        active=patch.object(secondary,'enabled',return_value=True);active.start();self.addCleanup(active.stop)
    def test_all_secondary_receipts_are_required(self):
        groups=[(SimpleNamespace(department=n,name=str(n)),8) for n in [115,153,357,401,140]]
        with patch.object(secondary,'accepted',return_value=True) as accepted:
            secondary.confirm_all(dt.date(2026,11,29),groups)
            self.assertEqual(accepted.call_count,5)
        with patch.object(secondary,'accepted',return_value=False):
            with self.assertRaises(BotError):secondary.confirm_all(dt.date(2026,11,29),groups)
    def test_confirmed_prior_delivery_never_resends(self):
        with patch.object(secondary,'accepted',return_value=True),patch.object(secondary,'send_album') as send:
            secondary.deliver(SimpleNamespace(department=401),[Mock()]*4,'caption',Mock(),1,dt.date(2026,11,29))
            send.assert_not_called()
    def test_additional_account_must_not_duplicate_owner(self):
        with patch.object(secondary,'accepted',return_value=False),patch.object(secondary,'decrypt_recipient',return_value=1),patch.object(secondary,'send_album') as send:
            with self.assertRaises(BotError):secondary.deliver(SimpleNamespace(department=401),[Mock()]*4,'caption',Mock(),1,dt.date(2026,11,29))
            send.assert_not_called()
