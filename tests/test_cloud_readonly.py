import importlib.util
from pathlib import Path
import unittest

spec = importlib.util.spec_from_file_location(
    "readonly", Path(__file__).resolve().parents[1] / "scripts/cloud_readonly_test.py")
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class ReadOnlyChecks(unittest.TestCase):
    def test_sheet_transient_failure_reads_fresh_export(self):
        from unittest.mock import MagicMock, patch
        import urllib.error
        response = MagicMock()
        response.__enter__.return_value = response
        response.headers = {'Content-Type': 'text/csv'}
        response.read.return_value = 'x,Дата\n,01.12.2026'.encode()
        error = urllib.error.HTTPError('private-url', 503, 'private-body', {}, None)
        with patch.object(module.urllib.request, 'urlopen', side_effect=[error, response]) as fetch, patch.object(module.time, 'sleep') as sleep:
            header, rows = module.spreadsheet('test', '0')
        self.assertEqual(header[1], 'Дата')
        self.assertEqual(len(rows), 2)
        self.assertEqual(fetch.call_count, 2)
        self.assertNotEqual(fetch.call_args_list[0].args[0], fetch.call_args_list[1].args[0])
        sleep.assert_called_once_with(2)

    def test_sheet_permanent_error_and_exhausted_timeout_stop(self):
        from unittest.mock import patch
        import urllib.error
        for failure, count, message in [
            (urllib.error.HTTPError('private-url', 403, 'private-body', {}, None), 1, 'HTTP 403'),
            (TimeoutError(), 3, 'network'),
        ]:
            with self.subTest(message=message), patch.object(module.urllib.request, 'urlopen', side_effect=failure) as fetch, patch.object(module.time, 'sleep'):
                with self.assertRaisesRegex(RuntimeError, message):
                    module.spreadsheet('test', '0')
                self.assertEqual(fetch.call_count, count)

    def test_supplier_report_generation_gets_card_length_read_timeout(self):
        from unittest.mock import MagicMock
        client=module.ReadOnlySU();client.opener=MagicMock()
        client.opener.open.return_value.__enter__.return_value.read.return_value=b'complete'
        self.assertEqual(client.request('/turnover/supplyRequest/report',{'day':'test'}),'complete')
        self.assertEqual(client.opener.open.call_args.kwargs['timeout'],60)
        client.request('/site/login')
        self.assertEqual(client.opener.open.call_args.kwargs['timeout'],35)

    def test_exhausted_http_read_uses_same_approved_browser_request(self):
        from unittest.mock import MagicMock,patch
        context=MagicMock();response=context.request.get.return_value
        response.status=200;response.url=module.SU+'/turnover/supplyRequest/report';response.text.return_value='complete'
        client=module.ReadOnlySU(context);client.opener=MagicMock();client.opener.handlers=[]
        client.opener.open.side_effect=TimeoutError()
        with patch.object(module.time,'sleep'):
            self.assertEqual(client.request('/turnover/supplyRequest/report'),'complete')
        self.assertEqual(client.opener.open.call_count,3)
        context.request.get.assert_called_once_with(module.SU+'/turnover/supplyRequest/report',timeout=60000)
        self.assertTrue(client.browser_transport)
        context.request.post.assert_not_called()
        with self.assertRaises(ValueError):client.request('/turnover/supplyRequest/edit/123',{'quantity':1})
        context.request.post.assert_not_called()

    def test_browser_fallback_does_not_bypass_http_denial_or_tls_failure(self):
        from unittest.mock import MagicMock
        import urllib.error,ssl
        for failure in (urllib.error.HTTPError('private',403,'private',{},None),urllib.error.URLError(ssl.SSLCertVerificationError())):
            context=MagicMock();client=module.ReadOnlySU(context);client.opener=MagicMock()
            client.opener.open.side_effect=failure
            with self.assertRaises(type(failure)):client.request('/site/login')
            context.request.get.assert_not_called()

    def test_browser_transport_posts_only_login_or_read_report_and_rejects_redirect(self):
        from unittest.mock import MagicMock
        context=MagicMock();client=module.ReadOnlySU(context);client.browser_transport=True
        response=context.request.post.return_value;response.status=200;response.url=module.SU+'/turnover/supplyRequest/report';response.text.return_value='complete'
        self.assertEqual(client.request('/turnover/supplyRequest/report',{'day':'test'}),'complete')
        self.assertEqual(context.request.post.call_args.kwargs['data'],b'day=test')
        response.url='https://example.com/foreign'
        with self.assertRaisesRegex(RuntimeError,'approved origin'):client.request('/turnover/supplyRequest/report',{'day':'test'})

    def test_browser_network_read_retries_but_denial_and_unknown_errors_stop(self):
        from unittest.mock import MagicMock
        BrowserError=type('Error',(Exception,),{'__module__':'playwright._impl._errors'})
        for failure,count in ((BrowserError('read ECONNRESET private-url'),2),
                              (BrowserError('certificate failure'),1),
                              (BrowserError('unknown script error'),1)):
            with self.subTest(count=count,message=str(failure)):
                context=MagicMock();client=module.ReadOnlySU(context);client.browser_transport=True
                response=MagicMock(status=200,url=module.SU+'/turnover/supplyRequest/view/123')
                response.text.return_value='complete'
                context.request.get.side_effect=[failure,response]
                if count==2:
                    self.assertEqual(client.request('/turnover/supplyRequest/view/123'),'complete')
                    self.assertEqual(context.request.get.call_args_list[0],context.request.get.call_args_list[1])
                else:
                    with self.assertRaises(BrowserError):client.request('/turnover/supplyRequest/view/123')
                self.assertEqual(context.request.get.call_count,count)
                context.request.post.assert_not_called()

    def test_browser_server_retry_is_bounded_and_forbidden_is_not_retried(self):
        from unittest.mock import MagicMock
        for status,count,exception in ((503,2,ConnectionError),(403,1,RuntimeError)):
            context=MagicMock();client=module.ReadOnlySU(context);client.browser_transport=True
            context.request.get.return_value.status=status
            with self.assertRaises(exception):client.request('/turnover/supplyRequest/report')
            self.assertEqual(context.request.get.call_count,count)

    def test_write_endpoints_rejected_before_network(self):
        client = module.ReadOnlySU()
        for path in ("/turnover/supplyRequest/edit/123", "/site/logout", "https://example.com/"):
            with self.assertRaises(ValueError):
                client.request(path, {"quantity": 0})

    def test_login_timeout_repeats_same_credentials_but_not_auth_failure(self):
        from unittest.mock import Mock, patch
        client = module.ReadOnlySU()
        client.opener = Mock()
        response = Mock()
        response.__enter__ = Mock(return_value=response)
        response.__exit__ = Mock(return_value=False)
        response.read.return_value = b'<html>signed in</html>'
        client.opener.open.side_effect = [response, TimeoutError(), response]
        with patch.object(module,'credentials',return_value=('test','not-a-real-password')), patch.object(module.time,'sleep'):
            client.login()
        self.assertEqual(client.opener.open.call_count,3)
        self.assertEqual(client.opener.open.call_args_list[1],client.opener.open.call_args_list[2])
        client.opener.reset_mock()
        client.opener.open.side_effect = None
        client.opener.open.return_value = response
        response.read.return_value = b'LoginForm[password]'
        with patch.object(module,'credentials',return_value=('test','not-a-real-password')), self.assertRaises(RuntimeError):
            client.login()
        self.assertEqual(client.opener.open.call_count,2)

    def test_report_timeout_retries_same_read_without_logging_payload(self):
        from unittest.mock import Mock, patch
        import contextlib, io
        client = module.ReadOnlySU()
        client.opener = Mock()
        response = Mock()
        response.__enter__ = Mock(return_value=response)
        response.__exit__ = Mock(return_value=False)
        response.read.return_value = b'<html>report</html>'
        client.opener.open.side_effect = [TimeoutError('private payload'), response]
        output = io.StringIO()
        with patch.object(module.time, 'sleep'), contextlib.redirect_stdout(output):
            self.assertEqual(client.request('/turnover/supplyRequest/report', {'date':'today'}), '<html>report</html>')
        self.assertEqual(client.opener.open.call_args_list[0], client.opener.open.call_args_list[1])
        self.assertNotIn('private payload', output.getvalue())
        self.assertNotIn('today', output.getvalue())

    def test_report_retries_are_bounded_and_client_errors_are_not_retried(self):
        from unittest.mock import Mock, patch
        import urllib.error
        client = module.ReadOnlySU()
        client.opener = Mock()
        client.opener.open.side_effect = TimeoutError()
        with patch.object(module.time, 'sleep'), self.assertRaises(TimeoutError):
            client.request('/turnover/supplyRequest/report', {})
        self.assertEqual(client.opener.open.call_count, 3)
        client.opener.reset_mock()
        client.opener.open.side_effect = urllib.error.HTTPError('url',403,'private',{},None)
        with self.assertRaises(urllib.error.HTTPError):
            client.request('/turnover/supplyRequest/report', {})
        self.assertEqual(client.opener.open.call_count, 1)

    def test_slow_card_has_longer_wait_without_changing_other_reads(self):
        from unittest.mock import Mock
        client = module.ReadOnlySU();client.opener = Mock()
        response = Mock()
        response.__enter__ = Mock(return_value=response)
        response.__exit__ = Mock(return_value=False)
        response.read.return_value = b'<html>card</html>'
        client.opener.open.return_value = response
        self.assertEqual(client.request('/turnover/supplyRequest/view/123'), '<html>card</html>')
        self.assertEqual(client.opener.open.call_args.kwargs['timeout'], 60)
        client.request('/dashboad/api/header?departmentId=115')
        self.assertEqual(client.opener.open.call_args.kwargs['timeout'], 35)
        client.opener.reset_mock()
        with self.assertRaises(ValueError):client.request('/turnover/supplyRequest/view/123', {'count': 1})
        client.opener.open.assert_not_called()

    def test_card_retries_still_stop_at_three_and_do_not_repeat_access_denial(self):
        from unittest.mock import Mock, patch
        import urllib.error
        client = module.ReadOnlySU();client.opener = Mock()
        client.opener.open.side_effect = TimeoutError()
        with patch.object(module.time,'sleep'),self.assertRaises(TimeoutError):
            client.request('/turnover/supplyRequest/view/123')
        self.assertEqual(client.opener.open.call_count,3)
        self.assertTrue(all(call.kwargs['timeout']==60 for call in client.opener.open.call_args_list))
        client.opener.reset_mock()
        client.opener.open.side_effect=urllib.error.HTTPError('url',403,'private',{},None)
        with self.assertRaises(urllib.error.HTTPError):client.request('/turnover/supplyRequest/view/123')
        self.assertEqual(client.opener.open.call_count,1)

    def test_only_known_suppliers_match(self):
        headers = ["Дата", "Мамадалиев", "Маматулин", "Кисель"]
        self.assertEqual(module.supplier_column("ИП Маматулин Данис Маратович", headers), 2)
        self.assertIsNone(module.supplier_column("Комбинат Питания №3", headers))
        self.assertIsNone(module.supplier_column("КИСЕЛЬ", ["Кисель", "Кисель"]))

    def test_surname_typo_and_inflection(self):
        match = module.supplier_column
        self.assertEqual(match("ИП Сиразетдинов Артур Феликсович", ["Дата", "Сиразединов"]), 1)
        self.assertEqual(match("ИП Сиразединова", ["Сиразетдинов"]), 0)
        self.assertIsNone(match("ИП Сиразединов", ["Сиразетдинов", "Сиразединова"]))
        self.assertEqual(match("ИП Мамадалиев Мухаммадали Арипович", ["Мамадалиев", "Маматулин"]), 0)
        self.assertIsNone(match("ИП Мамадалиев", ["Маматулин"]))
        self.assertEqual(match("ИП Сиразединов", ["ИП Сиразетдинов Артур Феликсович"]), 0)
        self.assertEqual(match("ИП Фирсова Наталья Александровна", ["ИП Фирсова Н. А."]), 0)
        self.assertIsNone(match("ИП Фирсова", ["Фирсова Наталья", "Фирсова Анна"]))

    def test_distribution_centre_near_surname_is_not_a_local_supplier(self):
        self.assertIsNone(module.supplier_column('ИП Мухачев Кирилл Сергеевич (РЦ)', ['Мурачев']))
        self.assertEqual(module.supplier_column('ИП Мурачев Михаил Анатольевич', ['Мурачев']), 0)
        self.assertEqual(module.supplier_column('ИП Мухачев Кирилл Сергеевич (РЦ)', ['Мухачев']), 0)

    def test_slot_and_department_filter(self):
        def row(ident, time, department="Нужный филиал"):
            values = ["", ident, "date", "arrival", "shipment", "", department,
                      "author", "Кисель", f"Ожидает отправки ({time})", "", "100"]
            return "<tr>" + "".join(f"<td>{value}</td>" for value in values) + "</tr>"
        html = "<table>" + row("10228453", "15:00") + row("10228454", "14:00") + "</table>"
        found = module.report_requests(html, "Нужный филиал", {"15:00", "16:00"})
        self.assertEqual([item["id"] for item in found], ["10228453"])
        with self.assertRaises(RuntimeError):
            module.report_requests(row("10228453", "15:00", "Другой филиал"), "Нужный филиал", {"15:00"})

    def test_pagination_cannot_silently_truncate(self):
        with self.assertRaises(RuntimeError):
            module.report_requests('<a href="?SupplyRequest_page=2">2</a>', "branch", {"15:00"})

    def test_exact_card_prices(self):
        doc = module.Document()
        doc.feed('<table><tr><td class="supply-total-price">9 348,91</td></tr></table>')
        self.assertEqual(doc.prices, [module.Decimal("9348.91")])


if __name__ == "__main__":
    unittest.main()
