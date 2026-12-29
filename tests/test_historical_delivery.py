import io,json,tempfile,unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from telegram_reports.historical_delivery import send_photo
from telegram_reports.transport import BotError

class HistoricalDeliveryTests(unittest.TestCase):
    def test_receipt_must_match_owner(self):
        for chat,ok in ((123,True),(456,False)):
            with self.subTest(chat=chat), tempfile.TemporaryDirectory() as root:
                photo=Path(root)/'photo.png';photo.write_bytes(b'private-image')
                payload={'ok':True,'result':{'message_id':7,'chat':{'id':chat}}}
                with patch('telegram_reports.historical_delivery.telegram_photo',return_value=b'jpeg'),patch('urllib.request.urlopen',return_value=io.BytesIO(json.dumps(payload).encode())) as request:
                    if ok:self.assertTrue(send_photo(SimpleNamespace(_token='test'),123,photo,'АВ12'))
                    else:
                        with self.assertRaises(BotError):send_photo(SimpleNamespace(_token='test'),123,photo,'АВ12')
                    self.assertEqual(request.call_count,1)
    def test_uncertain_transport_is_not_retried(self):
        with tempfile.TemporaryDirectory() as root:
            photo=Path(root)/'photo.png';photo.write_bytes(b'private-image')
            with patch('telegram_reports.historical_delivery.telegram_photo',return_value=b'jpeg'),patch('urllib.request.urlopen',side_effect=TimeoutError) as request:
                with self.assertRaises(BotError):send_photo(SimpleNamespace(_token='test'),123,photo,'АВ12')
                self.assertEqual(request.call_count,1)
