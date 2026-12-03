import datetime as dt,unittest
from types import SimpleNamespace
from unittest.mock import Mock,patch
from daily_metrics.extended_run import fill_extra
from telegram_reports import secondary

class BIRefresh(unittest.TestCase):
    def run_case(self,refresh,value=12.34):
        layout={'uv':(3,5),'osa':(3,9),'invoices':(3,15),'reasons':{},'date_anchors':[]}
        sheet=Mock();sheet.allowed=set();sheet.anchors={};sheet.stable_formula.return_value='10';sheet.replace_if_unchanged.return_value=True
        source=Mock();source.read.return_value=value
        counts={'written':0,'preserved':0,'missing':0,'planned':0}
        with patch('daily_metrics.extended_run.extra_targets',return_value=layout):
            errors=fill_extra(sheet,source,SimpleNamespace(name='М42'),dt.date(2026,12,2),0,3,[],True,counts,Mock(),kinds=('uv',),refresh_bi=refresh)
        return sheet,source,counts,errors
    def test_explicit_refresh_updates_existing_bi_scalar_only(self):
        sheet,source,counts,errors=self.run_case(True)
        self.assertEqual(errors,[]);self.assertEqual(counts['written'],1)
        sheet.replace_if_unchanged.assert_called_once_with('F4','10','12,34%')
        sheet.put_blank.assert_not_called()
    def test_normal_run_keeps_existing_value(self):
        sheet,source,counts,errors=self.run_case(False)
        source.read.assert_not_called();sheet.replace_if_unchanged.assert_not_called()
    def test_missing_source_never_overwrites_good_bi_value(self):
        sheet,source,counts,errors=self.run_case(True,None)
        self.assertTrue(errors);sheet.replace_if_unchanged.assert_not_called();sheet.put_blank.assert_not_called()
    def test_refresh_restores_yesterday_base_without_future_procurement(self):
        from daily_metrics.run import fill_branch
        sheet=Mock();sheet.refresh.return_value=[];sheet.formula.return_value='02.12.2026';sheet.is_reporting_date.return_value=True;sheet.cell_has_content.return_value=True
        counts={'written':0,'preserved':0,'missing':0,'planned':0}
        with patch('daily_metrics.run.RevenueSheet',return_value=sheet),patch('daily_metrics.run.target_candidates',return_value=[(3,0)]),patch('daily_metrics.run.lower_targets',return_value=((10,2),(11,4))),patch('daily_metrics.run.fill_procurement') as procurement,patch('daily_metrics.run.fill_extra',return_value=[]) as extra:
            self.assertEqual(fill_branch(Mock(),Mock(),SimpleNamespace(name='АВ12',newest_first=False),dt.date(2026,12,2),True,counts,Mock(),refresh_bi=True),[])
        procurement.assert_not_called()
        self.assertEqual(extra.call_args.kwargs,{'kinds':('uv','osa','reasons'),'refresh_bi':True})

    def test_explicit_secondary_repeat_has_independent_attempt_receipt(self):
        with patch.object(secondary,'BINDING',Mock(read_bytes=Mock(return_value=b'binding'))),patch.dict('os.environ',{'REPORT_REPEAT_KEY':''}):
            original=secondary.receipt_name('2026-12-02',115)
            with patch.dict('os.environ',{'REPORT_REPEAT_KEY':'12345'}):
                repeat=secondary.receipt_name('2026-12-02',115)
        self.assertNotEqual(original,repeat);self.assertEqual(repeat,original+'-repeat-12345')

class BrowserBaseRepair(unittest.TestCase):
    def test_writeoff_reads_exact_day_and_store_through_verified_session(self):
        import urllib.parse
        from daily_metrics.io import SUReports,SU,WRITEOFF
        client=SUReports();client._authenticated=True;client.report_context=Mock();client.request=Mock()
        response=client.report_context.request.get.return_value;response.status=200;response.url=SU+WRITEOFF;response.text.return_value='complete'
        self.assertEqual(client.writeoff(SimpleNamespace(department=115),dt.date(2026,12,2)),'complete')
        query=urllib.parse.parse_qs(urllib.parse.urlsplit(client.report_context.request.get.call_args.args[0]).query)
        self.assertEqual(query['WriteOffAct[department_id][]'],['115'])
        self.assertEqual(query['WriteOffAct[create_date_from]'],['02.12.2026'])
        self.assertEqual(query['WriteOffAct[create_date_to]'],['02.12.2026'])
        client.request.assert_not_called()
    def test_forbidden_report_is_not_retried(self):
        from daily_metrics.io import SUReports
        from daily_metrics.core import StructureError
        client=SUReports();client._authenticated=True;client.report_context=Mock()
        client.report_context.request.get.return_value.status=403
        with self.assertRaises(StructureError):client.writeoff(SimpleNamespace(department=115),dt.date(2026,12,2))
        self.assertEqual(client.report_context.request.get.call_count,1)

class CorrectionChain(unittest.TestCase):
    def test_resend_is_explicit_and_runs_only_after_successful_manual_correction(self):
        import yaml
        from pathlib import Path
        workflow=yaml.safe_load(Path('.github/workflows/daily-metrics.yml').read_text())
        inputs=workflow.get('on',workflow.get(True))['workflow_dispatch']['inputs']
        self.assertFalse(inputs['resend_reports']['default'])
        step=workflow['jobs']['metrics']['steps'][-1]
        self.assertIn('success()',step['if']);self.assertIn('inputs.resend_reports',step['if'])
        self.assertIn("github.event_name == 'workflow_dispatch'",step['if'])
        self.assertIn('telegram-reports.yml',step['run']);self.assertIn('retry_branch=',step['run'])
