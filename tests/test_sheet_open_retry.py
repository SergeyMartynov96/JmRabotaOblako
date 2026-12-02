import datetime as dt
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock,patch
from playwright.sync_api import TimeoutError as BrowserTimeout
from daily_metrics.io import RevenueSheet

class EditorOpening(unittest.TestCase):
    def test_incomplete_editor_is_closed_and_reopened_before_writes(self):
        first,second=MagicMock(),MagicMock()
        first.goto.side_effect=BrowserTimeout('navigation stalled')
        browser=MagicMock();browser.new_page.side_effect=[first,second]
        branch=SimpleNamespace(name='АВ12',book='test',revenue_gid='0')
        with patch('daily_metrics.io.time.monotonic',return_value=0):
            sheet=RevenueSheet(browser,branch,dt.date(2026,12,1))
        self.assertIs(sheet.page,second)
        first.close.assert_called_once();second.close.assert_not_called()
        second.locator.return_value.wait_for.assert_called_once()
        for page in (first,second):
            page.keyboard.type.assert_not_called()
            page.keyboard.press.assert_not_called()
            page.bring_to_front.assert_called_once()
        self.assertEqual(first.goto.call_args,second.goto.call_args)

    def test_second_timeout_and_nontransport_error_stop_and_close(self):
        for failure,count in [(BrowserTimeout('stalled'),2),(ValueError('bad setup'),1)]:
            browser=MagicMock();pages=[MagicMock(),MagicMock()]
            for page in pages:page.goto.side_effect=failure
            browser.new_page.side_effect=pages
            branch=SimpleNamespace(name='АВ12',book='test',revenue_gid='0')
            with patch('daily_metrics.io.time.monotonic',return_value=0):
                with self.assertRaises(type(failure)):
                    RevenueSheet(browser,branch,dt.date(2026,12,1))
            self.assertEqual(browser.new_page.call_count,count)
            for page in pages[:count]:page.close.assert_called_once()
