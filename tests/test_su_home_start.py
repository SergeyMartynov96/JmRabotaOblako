import unittest
from unittest.mock import Mock,patch
from daily_metrics.extended_io import BIReports,SU
from daily_metrics.core import StructureError

class HomeStart(unittest.TestCase):
    def test_verified_cookie_session_visits_root_and_waits_before_bi(self):
        reader=BIReports(Mock(),Mock());page=Mock();page.url=SU+'/dashboad/dashboad/index';page.goto.return_value.status=200
        reader._browser_login=Mock()
        with patch('daily_metrics.extended_io.time.monotonic',return_value=0):reader._open_su_home(page)
        page.goto.assert_called_once_with(SU+'/',wait_until='commit',timeout=60000)
        self.assertIn("readyState==='complete'",page.wait_for_function.call_args.args[0])
        reader._browser_login.assert_not_called()
    def test_root_login_form_is_reused_and_old_destination_is_discarded(self):
        reader=BIReports(Mock(),Mock());page=Mock();calls=[]
        def navigate(url,**kwargs):
            calls.append(url);page.url=SU+('/site/login' if len(calls)==1 else '/dashboad/dashboad/index');return Mock(status=200)
        page.goto.side_effect=navigate
        def login(p):
            self.assertTrue(reader._su_home_login_form)
            page.url=SU+'/handbook/biSupersetSettings/index'
        reader._browser_login=Mock(side_effect=login)
        reader._open_su_home(page)
        self.assertEqual(calls,[SU+'/',SU+'/'])
        self.assertFalse(reader._su_home_login_form)
    def test_wrong_origin_old_bi_destination_and_denial_stop_before_bi(self):
        for url,status in [('https://other.invalid/',200),(SU+'/handbook/biSupersetSettings/index',200),(SU+'/',403)]:
            reader=BIReports(Mock(),Mock());page=Mock();page.url=url;page.goto.return_value.status=status
            with self.assertRaises(StructureError):reader._open_su_home(page)
            self.assertEqual(page.goto.call_count,1)
            page.wait_for_function.assert_not_called()
    def test_incomplete_home_gets_one_active_reload_within_original_budget(self):
        from playwright.sync_api import TimeoutError as BrowserTimeout
        reader=BIReports(Mock(),Mock());page=Mock();page.url=SU+'/dashboad/dashboad/index'
        page.goto.return_value.status=page.reload.return_value.status=200
        page.wait_for_function.side_effect=[BrowserTimeout('partial document'),None]
        with patch('daily_metrics.extended_io.time.monotonic',return_value=0):reader._open_su_home(page)
        page.goto.assert_called_once();page.reload.assert_called_once()
        self.assertEqual(page.wait_for_function.call_args_list[0].kwargs['timeout'],60000)
        self.assertEqual(page.wait_for_function.call_args_list[1].kwargs['timeout'],180000)

    def test_preloaded_login_form_does_not_navigate_again(self):
        reader=BIReports(Mock(),Mock());reader._su_home_login_form=True
        page=Mock();page.url=SU+'/site/login'
        reader._load_su_login_form(page,180)
        page.goto.assert_not_called();page.reload.assert_not_called();page.wait_for_function.assert_called_once()
    def test_http_metrics_login_starts_at_root(self):
        from daily_metrics.io import SUReports
        client=SUReports();client.request=Mock(return_value='signed-in')
        with patch.dict('os.environ',{'LIFEMART_LOGIN':'test-user','LIFEMART_PASSWORD':'test-pass','GITHUB_ACTIONS':'false'}):client.login()
        self.assertEqual(client.request.call_args_list[0].args,('/',))
        self.assertEqual(client.request.call_args_list[1].args[0],'/site/login')
