import datetime as dt
import unittest
from unittest.mock import patch
from xk_metrics.config import STORES
from xk_metrics.layout import FIELDS,candidates,targets
from xk_metrics.run import procurement_value
from xk_metrics.sources import read_tops
from daily_metrics.core import StructureError

class SeparateStoreMetrics(unittest.TestCase):
    def test_missing_tops_policy_is_k44_only_on_every_date(self):
        from xk_metrics.sources import approved_missing_tops
        for name in ('Х76','К44'):
            for day in (5,6,7,8,16,17,18):
                self.assertEqual(approved_missing_tops(STORES[name],dt.date(2026,12,day)),
                                 name=='К44')

    def test_browser_timeout_gets_one_fresh_session_retry(self):
        from playwright.sync_api import TimeoutError as BrowserTimeout
        from xk_metrics.run import main
        with patch('sys.argv',['k44','--operation','verify']),patch('xk_metrics.run.execute',side_effect=[BrowserTimeout('navigation timeout'),None]) as execute:
            main('К44')
        self.assertEqual(execute.call_count,2)

    def test_incomplete_login_page_is_closed_before_failure_diagnostics(self):
        from unittest.mock import MagicMock
        from playwright.sync_api import TimeoutError as BrowserTimeout
        from xk_metrics.sources import StoreBIReports
        page=MagicMock();bi=StoreBIReports(MagicMock(),MagicMock(),browser_login=True)
        with patch('daily_metrics.extended_io.BIReports._load_su_login_form',side_effect=BrowserTimeout('navigation timeout')):
            with self.assertRaises(BrowserTimeout):bi._load_su_login_form(page,1000)
        page.close.assert_called_once()

    def test_successful_login_form_is_not_closed(self):
        from unittest.mock import MagicMock
        from xk_metrics.sources import StoreBIReports
        page=MagicMock();bi=StoreBIReports(MagicMock(),MagicMock(),browser_login=True)
        with patch('daily_metrics.extended_io.BIReports._load_su_login_form',return_value=None):bi._load_su_login_form(page,1000)
        page.close.assert_not_called()

    def test_new_store_runner_starts_with_the_normal_active_browser_login(self):
        from unittest.mock import MagicMock
        from xk_metrics.sources import Sources,Client
        client=Client();sources=Sources(MagicMock(),client)
        self.assertTrue(sources.bi.browser_login)
        self.assertIs(sources.bi.client,client)
        self.assertIsNone(sources.bi.context)

    def test_writeoff_uses_verified_browser_get_for_one_store_and_day(self):
        import urllib.parse
        from unittest.mock import MagicMock
        from xk_metrics.sources import Client
        from daily_metrics.io import SU,WRITEOFF
        client=Client();client._authenticated=True;client.report_context=MagicMock()
        response=client.report_context.request.get.return_value
        response.status=200;response.url=SU+WRITEOFF;response.text.return_value='complete-writeoff'
        self.assertEqual(client.writeoff(STORES['Х76'].branch,dt.date(2026,11,26)),'complete-writeoff')
        call=client.report_context.request.get.call_args
        fields=urllib.parse.parse_qs(urllib.parse.urlsplit(call.args[0]).query)
        self.assertEqual(fields['WriteOffAct[department_id][]'],['401'])
        self.assertEqual(fields['WriteOffAct[create_date_from]'],['26.11.2026'])
        self.assertEqual(fields['WriteOffAct[create_date_to]'],['26.11.2026'])
        self.assertLessEqual(call.kwargs['timeout'],120000)
        client.report_context.request.post.assert_not_called()

    def test_writeoff_http_fallback_keeps_scope_and_original_deadline(self):
        from unittest.mock import MagicMock
        from xk_metrics.sources import Client
        from daily_metrics.io import SU,WRITEOFF
        client=Client();client._authenticated=True;client.report_context=MagicMock();client.opener=MagicMock()
        client.report_context.request.get.side_effect=ConnectionError('reset')
        response=client.opener.open.return_value.__enter__.return_value
        response.geturl.return_value=SU+WRITEOFF
        response.read1.side_effect=[b'complete-writeoff',b'']
        with patch('xk_metrics.sources.time.monotonic',return_value=10):
            self.assertEqual(client.writeoff(STORES['К44'].branch,dt.date(2026,11,30)),'complete-writeoff')
        self.assertEqual(client.report_context.request.get.call_count,2)
        self.assertEqual(client.opener.open.call_args.args[0],client.report_context.request.get.call_args.args[0])
        self.assertLessEqual(client.opener.open.call_args.kwargs['timeout'],45)
        client.opener.reset_mock()
        with patch('xk_metrics.sources.time.monotonic',return_value=190):
            with self.assertRaises(ConnectionError):client.http_writeoff(SU+WRITEOFF,190)
        client.opener.open.assert_not_called()

    def test_writeoff_does_not_retry_forbidden(self):
        from unittest.mock import MagicMock
        from xk_metrics.sources import Client
        client=Client();client._authenticated=True;client.report_context=MagicMock()
        client.report_context.request.get.return_value.status=403
        with self.assertRaises(StructureError):client.writeoff(STORES['К44'].branch,dt.date(2026,11,26))
        self.assertEqual(client.report_context.request.get.call_count,1)

    def test_reported_reason_can_refresh_a_verified_old_scalar(self):
        from unittest.mock import MagicMock
        from xk_metrics.run import put_value
        sheet=MagicMock();sheet.stable_formula.return_value='2,4%'
        self.assertTrue(put_value(sheet,'M2042','2,6%',reason=True))
        sheet.replace_if_unchanged.assert_called_once_with('M2042','2,4%','2,6%')
        sheet.put_blank.assert_not_called()

    def test_reason_formulas_and_concurrent_changes_are_protected(self):
        from unittest.mock import MagicMock
        from xk_metrics.run import put_value
        sheet=MagicMock();sheet.stable_formula.return_value='=SUM(M1:M2)'
        self.assertFalse(put_value(sheet,'M2042','2,6%',reason=True))
        sheet.replace_if_unchanged.assert_not_called()
        sheet.stable_formula.return_value='2,4%';sheet.replace_if_unchanged.return_value=False
        with self.assertRaisesRegex(StructureError,'concurrently'):put_value(sheet,'M2042','2,6%',reason=True)

    def test_revenue_browser_transport_keeps_the_exact_two_store_daily_request_and_cache(self):
        import urllib.parse
        from unittest.mock import MagicMock
        from xk_metrics.sources import Client
        from daily_metrics.io import SU,REVENUE
        client=Client();client._authenticated=True;client.report_context=MagicMock()
        response=client.report_context.request.post.return_value
        response.status=200;response.url=SU+REVENUE;response.text.return_value='complete-report'
        day=dt.date(2026,11,26)
        self.assertEqual(client.revenue(STORES['Х76'].branch,day),'complete-report')
        self.assertEqual(client.revenue(STORES['К44'].branch,day),'complete-report')
        client.report_context.request.post.assert_called_once()
        call=client.report_context.request.post.call_args
        self.assertEqual(call.args[0],SU+REVENUE)
        fields=urllib.parse.parse_qs(call.kwargs['data'])
        self.assertEqual(fields['department[]'],['140','401'])
        self.assertEqual(fields['date_s'],['26.11.2026']);self.assertEqual(fields['date_do'],['26.11.2026'])
        self.assertLessEqual(call.kwargs['timeout'],600000)
        self.assertGreater(call.kwargs['timeout'],599000)

    def test_revenue_browser_transport_never_retries_forbidden_or_foreign_redirect(self):
        from unittest.mock import MagicMock
        from xk_metrics.sources import Client
        for status,url in [(403,'https://su.lifemart.ru/receipts/receiptsGeneral/ajax_report'),(200,'https://example.com/report')]:
            client=Client();client._authenticated=True;client.report_context=MagicMock()
            response=client.report_context.request.post.return_value;response.status=status;response.url=url
            with self.assertRaises(StructureError):client.revenue(STORES['Х76'].branch,dt.date(2026,11,26))
            self.assertEqual(client.report_context.request.post.call_count,1)

    def test_revenue_transport_retries_are_bounded(self):
        from unittest.mock import MagicMock
        from xk_metrics.sources import Client
        client=Client();client._authenticated=True;client.report_context=MagicMock()
        client.report_context.request.post.side_effect=TimeoutError()
        with self.assertRaises(ConnectionError):client.revenue(STORES['Х76'].branch,dt.date(2026,11,26))
        self.assertEqual(client.report_context.request.post.call_count,2)

    def test_revenue_requires_a_verified_browser_context(self):
        from xk_metrics.sources import Client
        client=Client();client._authenticated=True
        with self.assertRaisesRegex(StructureError,'Verified browser'):client.revenue(STORES['Х76'].branch,dt.date(2026,11,26))

    def test_invoices_use_the_verified_report_transport_and_same_suppliers(self):
        from types import SimpleNamespace
        from unittest.mock import MagicMock
        from xk_metrics.sources import Sources
        from daily_metrics.config import INVOICE_SUPPLIERS
        sources=Sources.__new__(Sources);sources.bi=SimpleNamespace(context=object())
        sources.client=MagicMock();branch=STORES['Х76'].branch;day=dt.date(2026,11,26)
        with patch('telegram_reports.invoices.fetch_invoices',return_value='verified-source') as fetch,patch('daily_metrics.extended_core.invoice_total',return_value=123) as total:
            self.assertEqual(sources.read('invoices',branch,day),123)
        fetch.assert_called_once_with(sources.bi.context,branch,day)
        total.assert_called_once_with('verified-source',branch.title,day,INVOICE_SUPPLIERS)
        sources.client.request.assert_not_called()

    def test_source_store_requires_the_verified_full_title(self):
        from unittest.mock import MagicMock
        from xk_metrics.sources import resolve_branch
        doc=MagicMock();doc.tables=[('ЖМ Тюмень Харьковская 77',[])]
        with patch('xk_metrics.sources.Report',return_value=doc):
            with self.assertRaises(StructureError):resolve_branch(MagicMock(),STORES['Х76'],dt.date(2026,11,26))
            doc.tables=[(STORES['Х76'].branch.title,[])]
            self.assertEqual(resolve_branch(MagicMock(),STORES['Х76'],dt.date(2026,11,26)).department,401)

    def test_forbidden_http_response_is_never_retried(self):
        from urllib.error import HTTPError
        from xk_metrics.run import main
        with patch('sys.argv',['x76','--operation','preview']),patch('xk_metrics.run.execute',side_effect=HTTPError('https://su.lifemart.ru',403,'Forbidden',{},None)) as execute:
            with self.assertRaises(HTTPError):main('Х76')
        self.assertEqual(execute.call_count,1)

    def test_transient_failure_retries_only_the_selected_store(self):
        from xk_metrics.run import main
        with patch('sys.argv',['k44','--operation','preview']),patch('xk_metrics.run.execute',side_effect=[TimeoutError(),None]) as execute:
            main('К44')
        self.assertEqual(execute.call_count,2)
        self.assertTrue(all(call.args[0].branch.name=='К44' for call in execute.call_args_list))

    def rows(self):
        rows=[['']*48 for _ in range(25)]
        for store in STORES.values():
            o=store.offset;rows[0][o+1]=store.marker
            for c,label in FIELDS.values():rows[1][o+c]=label
            for i in range(7):
                rows[2+i][o+1]=f'{23+i}.11'
                rows[13+i][o+1]=('пн','вт','ср','чт','пт','сб','вс')[i]
            rows[12][o+2]='План';rows[12][o+12]='закуп' if not o else 'срок закуп'
            rows[12][o+13]='цех' if not o else 'перемещения'
        return rows
    def test_stores_on_one_sheet_are_strictly_separate(self):
        rows=self.rows();day=dt.date(2026,11,26)
        for store in STORES.values():
            self.assertEqual(candidates(rows,store,day),[(5,1)])
            metrics,reasons,header=targets(rows,store,5,1,day)
            self.assertTrue(all(store.offset<=c<store.offset+25 for r,c in list(metrics.values())+list(reasons.values())))
            self.assertEqual(metrics['lower_revenue'],(16,store.offset+7))
            self.assertIn('срокгодностизакуп',reasons)
            self.assertNotIn('перемещения',reasons)
    def test_foreign_store_marker_is_not_a_target(self):
        rows=self.rows();rows[0][1]='другой магазин'
        self.assertEqual(candidates(rows,STORES['Х76'],dt.date(2026,11,26)),[])
    def test_header_change_fails_instead_of_shifting_writes(self):
        rows=self.rows();rows[1][7]='OSA 17:00'
        with self.assertRaises(StructureError):targets(rows,STORES['Х76'],5,1,dt.date(2026,11,26))
    def test_procurement_uses_only_each_store_main_total(self):
        for name,col in [('Х76',18),('К44',20)]:
            rows=[['']*25 for _ in range(4)];rows[2][col]=name+' итог'
            rows[3][1]='26.11.2026';rows[3][2]='350';rows[3][col]='350';rows[3][24]='900'
            self.assertEqual(procurement_value(rows,STORES[name],dt.date(2026,11,26)),'350')
            rows[3][2]='';rows[3][col]='0'
            self.assertIsNone(procurement_value(rows,STORES[name],dt.date(2026,11,26)))
    def test_tops_evening_blanks_are_not_formula_zero(self):
        rows=[['']*4 for _ in range(70)]
        for h,start,end in ((0,2,32),(35,37,47),(50,52,67)):
            rows[h][1]='26.11';rows[h+1][2]='18:00'
            for r in range(start,end):rows[r][0]='product'
            rows[end][2]='0'
        with patch('xk_metrics.sources.csv_sheet',return_value=rows):
            self.assertEqual(read_tops(STORES['К44'],dt.date(2026,11,26)),['—','—','—'])
            for r in (2,37,52):rows[r][2]='0'
            self.assertEqual(read_tops(STORES['К44'],dt.date(2026,11,26)),['0','0','0'])
            rows[37][2]=''
            self.assertEqual(read_tops(STORES['К44'],dt.date(2026,11,26)),['0','—','0'])
            rows[2][2]='bad'
            with self.assertRaisesRegex(StructureError,'Invalid tops marks'):
                read_tops(STORES['К44'],dt.date(2026,11,26))
    def test_jobs_are_independent_and_dependencies_precede_tests(self):
        from pathlib import Path
        for slug in ('x76','k44'):
            workflow=Path(f'.github/workflows/{slug}-morning-metrics.yml').read_text()
            self.assertNotIn("  schedule:",workflow)
            self.assertIn("inputs.cycle_id",workflow)
            self.assertIn(f'python3 -m xk_metrics.{slug}',workflow)
            self.assertLess(workflow.index('pip install'),workflow.index('unittest discover'))


class ApprovedX76MissingDate(unittest.TestCase):
    def test_only_approved_day_can_skip_missing_date_and_keeps_real_zero(self):
        rows=[['']*4 for _ in range(70)]
        rows[1][1]='22.12';rows[2][2]='19:00'
        for r in range(3,33):rows[r][0]='product'
        rows[3][2]='0';rows[33][2]='0'
        with patch('xk_metrics.sources.csv_sheet',return_value=rows):
            self.assertEqual(read_tops(STORES['Х76'],dt.date(2026,12,22)),['0','—','—'])
            with self.assertRaisesRegex(StructureError,'date missing or ambiguous'):
                read_tops(STORES['Х76'],dt.date(2026,12,23))
            rows[1][3]='22.12'
            with self.assertRaisesRegex(StructureError,'date missing or ambiguous'):
                read_tops(STORES['Х76'],dt.date(2026,12,22))


class ApprovedX76MissingProduct(unittest.TestCase):
    def test_incomplete_food_top_does_not_discard_available_categories(self):
        rows=[['']*4 for _ in range(70)]
        for h,start,end in ((1,3,33),(38,40,50),(54,56,66)):
            rows[h][1]='26.12';rows[h+1][2]='19:00'
            for r in range(start,end):rows[r][0]='product'
            rows[start][2]='0';rows[end][2]='0'
        rows[32][0]=''
        with patch('xk_metrics.sources.csv_sheet',return_value=rows):
            self.assertEqual(read_tops(STORES['Х76'],dt.date(2026,12,26)),['—','0','0'])
            rows[40][2]='bad'
            with self.assertRaisesRegex(StructureError,'Invalid tops marks'):
                read_tops(STORES['Х76'],dt.date(2026,12,26))
