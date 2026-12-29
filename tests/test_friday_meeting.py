import datetime as dt
import unittest
from decimal import Decimal
from friday_meeting.core import (Periods, STORES, aggregate_daily, blocks,
                                 summary_plan, tops_plan)
from daily_metrics.core import StructureError


def fixture(dessert=False):
    width = 10 if dessert else 14
    rows = [[''] * (width * 6) for _ in range(8)]
    for i, store in enumerate(STORES):
        c = width * i
        rows[0][c] = store
        rows[1][c] = 'неделя'
        rows[4][c] = '48'
        rows[5][c] = '49'
        rows[5][c + 1] = '30000'
        rows[5][c + (5 if dessert else 7)] = '90000'
    # Foreign block must never become a write target.
    rows[0][width * 5] = 'В15'
    rows[1][width * 5] = 'неделя'
    return rows


class FridayMeetingTests(unittest.TestCase):
    def setUp(self):
        self.p = Periods.for_day(dt.date(2026, 12, 3))

    def test_required_formula_bar_reads_do_not_depend_on_clipboard_formula_attribute(self):
        from friday_meeting.writer import native_formulas
        from friday_meeting.native import Cell
        from unittest.mock import Mock
        editor=Mock();editor.copy_matrix.return_value=[[Cell(''),Cell('1'),Cell('')]]
        editor.stable_formula.return_value='=A5'
        self.assertEqual(native_formulas(editor,4,0,3,(1,))[1],{1:'=A5'})
        editor.stable_formula.assert_called_once_with('B5')

    def test_independent_weekly_tabs_do_not_write_desserts_before_bi(self):
        from friday_meeting import writer
        from unittest.mock import Mock,patch
        editor=Mock()
        with patch.object(writer,'NativeSheet',return_value=editor) as opened, \
             patch.object(writer,'extend_summary',return_value=0), \
             patch.object(writer,'fill_summary',return_value=5), \
             patch.object(writer,'extend_top',return_value=False), \
             patch.object(writer,'fill_tops',return_value=(7,2)):
            counts=writer.apply(Mock(),self.p,{}, {},{},kinds=('food','tops'))
        self.assertEqual(counts['summary_cells'],5)
        self.assertEqual(counts['top_cells'],7)
        self.assertEqual([call.args[2] for call in opened.call_args_list],
                         [writer.SHEETS[k][0] for k in ('food','tops')])

    def test_native_formula_snapshot_skips_literal_and_merged_fact_cells(self):
        from friday_meeting.writer import native_formulas
        from friday_meeting.native import Cell
        from unittest.mock import Mock
        editor=Mock()
        editor.copy_matrix.return_value=[[Cell('plan'),Cell('1','=RC[-1]'),Cell('')]]
        editor.stable_formula.return_value='=A5'
        cells,formulas=native_formulas(editor,4,0,3)
        self.assertEqual(formulas,{1:'=A5'})
        editor.stable_formula.assert_called_once_with('B5')

    def test_missing_top_label_is_absent_and_zero_is_real(self):
        from friday_meeting.sources import optional_top
        from daily_metrics.core import StructureError
        for raw in ('нет данных',' Нет данных ','—',''):
            self.assertIsNone(optional_top(raw))
        self.assertEqual(optional_top('0'),0)
        self.assertEqual(optional_top('45%'),45)
        for raw in ('ошибка','101','-1'):
            with self.assertRaises(StructureError):optional_top(raw)

    def test_procurement_totals_follow_inserted_suppliers(self):
        from friday_meeting.sources import procurement_layout
        from daily_metrics.core import StructureError
        row=['day','date']+['supplier']*20+['Итого готовая еда','']+['dessert supplier']*6+['Десерты · день','Десерты · неделя']
        self.assertEqual(procurement_layout([row],'М42'),(0,2,22,24,30))
        self.assertEqual(procurement_layout([[],row],'АВ12'),(1,2,22,24,30))
        for changed in (row+['Итого готовая еда'],row[:23]+['unexpected']+row[24:]):
            with self.assertRaises(StructureError):procurement_layout([changed],'М42')

    def test_named_procurement_plan_separator_is_not_a_supplier(self):
        from friday_meeting.sources import procurement_layout
        row=['day','date']+['supplier']*18+['Итого готовая еда','План закупа, ₽']+['dessert supplier']*6+['Десерты · день']
        self.assertEqual(procurement_layout([row],'М42'),(0,2,20,22,28))
        self.assertEqual(procurement_layout([[],row],'АВ12'),(1,2,20,22,28))

    def test_completed_and_current_weeks(self):
        self.assertEqual(self.p.previous, dt.date(2026, 11, 23))
        self.assertEqual(self.p.following.isocalendar().week, 50)

    def test_year_boundary(self):
        p = Periods.for_day(dt.date(2026, 12, 31))
        self.assertEqual(p.current.isocalendar().week, 53)
        self.assertEqual(p.following.isocalendar().week, 1)

    def test_partial_week_rejected(self):
        with self.assertRaises(StructureError):
            aggregate_daily({}, self.p.days(self.p.previous))

    def test_weighted_writeoff_not_mean_of_percentages(self):
        days = self.p.days(self.p.previous)
        records = {d: dict(revenue=100, procurement=50, writeoff=10, osa=20) for d in days}
        records[days[0]] = dict(revenue=1000, procurement=50, writeoff=0, osa=20)
        result = aggregate_daily(records, days)
        self.assertEqual(result['writeoff'], Decimal('3.7500'))

    def test_only_our_stores_and_no_future_facts(self):
        changes, missing = summary_plan(fixture(), 'food', self.p, {})
        self.assertEqual(len(changes), 10)
        self.assertTrue(all(c.store in STORES for c in changes))
        self.assertTrue(all(c.reason in ('next_week', 'copy_revenue_plan') for c in changes))
        self.assertTrue(missing)

    def test_existing_following_week_not_duplicated(self):
        rows = fixture()
        for c in range(0, 70, 14):
            rows[6][c] = '50'
        changes, _ = summary_plan(rows, 'food', self.p, {})
        self.assertEqual(changes, [])

    def test_occupied_following_row_never_overwritten(self):
        rows = fixture()
        rows[6][1] = 'Manual value'
        changes, missing = summary_plan(rows, 'food', self.p, {})
        self.assertFalse(any(c.cell in ('A7', 'H7') for c in changes))
        self.assertTrue(any('occupied' in m for m in missing))

    def test_shifted_m42_title(self):
        rows = fixture()
        rows[0][0] = ''
        rows[0][1] = 'М42'
        self.assertEqual(blocks(rows)['М42'], (0, 0))

    def test_tops_existing_zero_and_foreign_store_preserved(self):
        rows = [['топ 30', '23.11.2026'], ['АВ', '0%'], ['М42', ''], ['В15', '']]
        obs = {('АВ12', self.p.previous, 'food'): 50,
               ('М42', self.p.previous, 'food'): 30,
               ('В15', self.p.previous, 'food'): 40}
        changes, _ = tops_plan(rows, 'ТОП', self.p, obs)
        self.assertEqual([(c.cell, c.value) for c in changes], [('B3', '30%')])

    def test_invalid_top_rejected(self):
        rows = [['топ 30', '23.11.2026'], ['М42', '']]
        with self.assertRaises(StructureError):
            tops_plan(rows, 'ТОП', self.p, {('М42', self.p.previous, 'food'): 101})

    def test_duplicate_store_rejected(self):
        rows = fixture()
        rows[6][0] = 'М42'
        rows[7][0] = 'неделя'
        with self.assertRaises(StructureError):
            blocks(rows)

    def test_dessert_current_actual_and_full_previous_refresh(self):
        data = {s: dict(procurement=35000, writeoff=4, revenue=80000,
                        current_procurement=34000) for s in STORES}
        changes, _ = summary_plan(fixture(True), 'dessert', self.p, data, True)
        self.assertEqual(sum(c.reason == 'current_week_procurement' for c in changes), 4)
        self.assertEqual(sum(c.reason == 'refresh_complete_previous_week' for c in changes), 15)


class WeeklyAutomationTests(unittest.TestCase):
    def test_literal_facts_exclude_formulas_and_keep_zero(self):
        from friday_meeting.sources import actual_total
        self.assertEqual(actual_total(['=5000','0','1 234','—','800']),2034)

    def test_copy_metadata_retains_formula_distinction(self):
        from friday_meeting.native import parse_clipboard,literal
        html='<table><tr><td data-sheets-value="{&quot;1&quot;:3,&quot;3&quot;:800}">800</td><td data-sheets-formula="=800" data-sheets-value="{&quot;1&quot;:3,&quot;3&quot;:800}">800</td></tr></table>'
        cells=parse_clipboard(html,1,2)[0]
        self.assertEqual([literal(c) for c in cells],['800','=800'])
        with self.assertRaises(StructureError):parse_clipboard(html,2,2)
        with self.assertRaises(StructureError):parse_clipboard('<table><tr><td>800</td></tr></table>',1,1)

    def test_purchase_formula_keeps_header_divisor(self):
        from friday_meeting.writer import shift_formula
        self.assertEqual(shift_formula('=F56/F1',55,56,plan=True),'=F57/F1')
        self.assertEqual(shift_formula('=$F56/$F$1',55,56,plan=True),'=$F57/$F$1')
        self.assertEqual(shift_formula('=C56-B56',55,56),'=C57-B57')

    def test_historical_current_week_rejected(self):
        from friday_meeting.writer import active_rows
        rows=fixture();rows[6][0]='51'
        with self.assertRaises(StructureError):active_rows(rows,0,0,Periods.for_day(dt.date(2026,12,3)))

    def test_dessert_category_exact_not_generic(self):
        from friday_meeting.sources import dessert_metrics
        data={'result':[{'data':[{'second_product_category':'Десерты','Продажи руб':100,'Списания, %':0.02}]}]}
        with self.assertRaises(StructureError):dessert_metrics(data)
        data['result'][0]['data'][0]['second_product_category']='Торты, десерты'
        self.assertEqual(dessert_metrics(data)['writeoff'],Decimal('2.00'))

    def test_weighted_food_writeoff(self):
        from friday_meeting.sources import food_totals
        records=[dict(revenue=Decimal(100),writeoff=Decimal(10),procurement=Decimal(50),invoices=Decimal(45),osa=Decimal('.4'),sg=Decimal('.03')) for _ in range(7)]
        records[0]['revenue']=Decimal(1000);records[0]['writeoff']=Decimal(0)
        self.assertEqual(food_totals(records)['writeoff'],Decimal('.0375'))
        with self.assertRaises(StructureError):food_totals(records[:6])


class WeeklyTriggerTests(unittest.TestCase):
    def setUp(self):
        from zoneinfo import ZoneInfo
        self.now=dt.datetime(2026,12,3,16,30,tzinfo=ZoneInfo('Asia/Yekaterinburg'))
        self.event={'workflow_run':{'created_at':'2026-12-03T11:00:00Z','repository':{'full_name':'owner/repo'},'head_branch':'main','path':'.github/workflows/daily-cycle.yml','name':'LifeMart cycle suppliers','display_title':'LifeMart cycle suppliers','event':'workflow_dispatch','status':'completed','conclusion':'success'}}
    def test_existing_thursday_supplier_signal(self):
        from friday_meeting.trigger import eligible,ready_at
        self.assertTrue(eligible(self.event,'owner/repo',self.now))
        self.assertEqual(ready_at(self.now).hour,17)
    def test_failed_or_unfinished_supplier_signal_cannot_start_weekly(self):
        from friday_meeting.trigger import eligible
        import copy
        for status,conclusion in [('completed','failure'),('completed','timed_out'),('in_progress',None)]:
            event=copy.deepcopy(self.event)
            event['workflow_run'].update(status=status,conclusion=conclusion)
            self.assertFalse(eligible(event,'owner/repo',self.now))

    def test_weekly_work_shares_supplier_lock_but_waiting_gate_does_not(self):
        import yaml
        from pathlib import Path
        jobs=yaml.safe_load(Path('.github/workflows/friday-meeting-preview.yml').read_text())['jobs']
        self.assertEqual(jobs['weekly']['concurrency']['group'],'lifemart-production')
        self.assertFalse(jobs['weekly']['concurrency']['cancel-in-progress'])
        self.assertNotIn('concurrency',jobs['gate'])

    def test_other_days_and_old_signal_do_not_run(self):
        from friday_meeting.trigger import eligible
        self.assertFalse(eligible(self.event,'owner/repo',self.now+dt.timedelta(days=1)))
        self.event['workflow_run']['created_at']='2026-12-02T11:00:00Z'
        self.assertFalse(eligible(self.event,'owner/repo',self.now))
    def test_foreign_verify_and_status_signals_rejected(self):
        from friday_meeting.trigger import eligible
        import copy
        for key,v in [('head_branch','feature/other'),('display_title','LifeMart cycle suppliers (verify)'),('display_title','LifeMart cycle suppliers (status)'),('event','pull_request'),('path','.github/workflows/other.yml')]:
            event=copy.deepcopy(self.event);event['workflow_run'][key]=v
            self.assertFalse(eligible(event,'owner/repo',self.now))
        self.assertFalse(eligible(self.event,'someone/else',self.now))


if __name__ == '__main__':
    unittest.main()

class PreserveCompletedWeeklyCells(unittest.TestCase):
    def test_completed_numbers_zero_and_formula_are_never_written(self):
        from unittest.mock import MagicMock
        from friday_meeting.writer import fill_summary
        periods=Periods.for_day(dt.date(2026,12,3));rows=fixture()
        for _,(h,c) in blocks(rows).items():
            for i in (2,4,5,6,8,10):rows[4][c+i]='0' if i==2 else '123'
        editor=MagicMock();editor.refresh.return_value=rows;editor.stable_formula.return_value='48'
        metrics={s:dict(procurement=99,writeoff=Decimal('.1'),sg=Decimal('.1'),osa=Decimal('.8'),revenue=100,invoices=90) for s in STORES}
        audit={'preserved_summary_cells':0}
        self.assertEqual(fill_summary(editor,'food',periods,metrics,audit),0)
        self.assertEqual(audit['preserved_summary_cells'],30)
        editor.put_number.assert_not_called();editor.await_cells.assert_called_once_with({})

    def test_only_empty_cell_is_filled_and_blank_result_formula_is_preserved(self):
        from unittest.mock import MagicMock
        from friday_meeting.writer import fill_summary
        periods=Periods.for_day(dt.date(2026,12,3));rows=fixture()
        for _,(h,c) in blocks(rows).items():
            for i in (2,4,5,6,8,10):rows[4][c+i]='0'
        rows[4][2]='';rows[4][4]=''
        editor=MagicMock();editor.refresh.return_value=rows
        editor.stable_formula.side_effect=lambda cell:'' if cell=='C5' else '=IF(TRUE;"";1)' if cell=='E5' else '48'
        editor.put_number.return_value=True
        metrics={s:dict(procurement=99,writeoff=Decimal('.1'),sg=Decimal('.1'),osa=Decimal('.8'),revenue=100,invoices=90) for s in STORES}
        self.assertEqual(fill_summary(editor,'food',periods,metrics),1)
        editor.put_number.assert_called_once_with(4,2,99,percent=False)
        editor.await_cells.assert_called_once_with({(4,2):99})

    def test_existing_following_week_is_preserved_without_requiring_rewrite(self):
        from unittest.mock import MagicMock
        from friday_meeting.writer import extend_summary
        rows=fixture()
        for _,(h,c) in blocks(rows).items():rows[6][c]='50';rows[6][c+2]='77'
        editor=MagicMock();editor.refresh.return_value=rows
        self.assertEqual(extend_summary(editor,'food',Periods.for_day(dt.date(2026,12,3))),0)
        editor.paste_text.assert_not_called();editor.copy_to.assert_not_called()

    def test_native_final_blank_check_preserves_existing_zero_and_formula(self):
        from unittest.mock import MagicMock
        from friday_meeting.native import NativeSheet
        for existing in ('0','=SUM(A1:A2)','55'):
            editor=NativeSheet.__new__(NativeSheet);editor.stable_formula=MagicMock(return_value=existing);editor.paste_text=MagicMock()
            self.assertFalse(editor.put_number(1,1,Decimal('100')))
            editor.paste_text.assert_not_called()

    def test_selection_waits_for_delayed_native_confirmation(self):
        from unittest.mock import MagicMock
        from friday_meeting.native import NativeSheet
        editor=NativeSheet.__new__(NativeSheet);editor.page=MagicMock()
        box=editor.page.locator.return_value
        box.input_value.side_effect=['A1']*5+['C5']
        editor.select('C5')
        self.assertEqual(box.fill.call_count,1)
        self.assertEqual(box.input_value.call_count,6)


class DessertRefreshTests(unittest.TestCase):
    def test_existing_dessert_facts_refresh_for_all_stores(self):
        from unittest.mock import MagicMock
        from friday_meeting.writer import fill_summary
        rows=fixture(True)
        for _,(h,c) in blocks(rows).items():
            rows[4][c+4]='тек 5,78';rows[4][c+6]='123';rows[5][c+2]='77'
        editor=MagicMock();editor.refresh.return_value=rows
        editor.stable_formula.return_value='48';editor.put_number.return_value=True
        data={s:dict(writeoff=Decimal('2.34'),revenue=80000,current_procurement=34000) for s in STORES}
        self.assertEqual(fill_summary(editor,'dessert',Periods.for_day(dt.date(2026,12,3)),data),14)
        calls=editor.put_number.call_args_list
        self.assertTrue(all(call.kwargs.get('replace') is True for call in calls))
        self.assertEqual(sum(call.args[0]==4 for call in calls),10)
        expected=editor.await_cells.call_args.args[0]
        self.assertNotIn((5,32),expected)  # K44 procurement remains excluded.
        self.assertTrue(all(c%10 in (2,4,6) for r,c in expected))

    def test_native_replace_is_explicit_and_retains_formatting(self):
        from unittest.mock import MagicMock
        from friday_meeting.native import NativeSheet
        editor=NativeSheet.__new__(NativeSheet)
        editor.stable_formula=MagicMock(return_value='тек 5,78')
        editor.paste_text=MagicMock()
        self.assertTrue(editor.put_number(1,1,Decimal('2.34'),replace=True))
        editor.paste_text.assert_called_once_with('B2','2,34')
        editor.stable_formula.assert_not_called()


class PreparedYearEndWeek(unittest.TestCase):
    def test_prepared_week_one_preserved_after_week_52(self):
        from friday_meeting.writer import active_rows,extend_summary
        from unittest.mock import MagicMock
        rows=fixture()
        for _,(h,c) in blocks(rows).items():
            rows[4][c]='51';rows[5][c]='52';rows[6][c]='1'
        periods=Periods.for_day(dt.date(2026,12,23))
        self.assertEqual(active_rows(rows,0,0,periods),(4,5))
        editor=MagicMock();editor.refresh.return_value=rows
        self.assertEqual(extend_summary(editor,'food',periods),0)
        editor.paste_text.assert_not_called();editor.copy_to.assert_not_called()
        rows[6][0]='2'
        with self.assertRaises(StructureError):active_rows(rows,0,0,periods)


class WorkbookWeekLabels(unittest.TestCase):
    def test_january_first_belongs_to_workbook_week_one(self):
        from friday_meeting.core import week_label
        self.assertEqual(week_label(dt.date(2026,12,21)),52)
        self.assertEqual(week_label(dt.date(2026,12,28)),1)
        self.assertEqual(week_label(dt.date(2027,1,4)),2)
        self.assertEqual(week_label(dt.date(2027,1,1)),1)
    def test_active_rows_find_week_one_without_touching_previous_year(self):
        from friday_meeting.writer import active_rows
        rows=fixture()
        for h,c in blocks(rows).values():
            rows[4][c]='52';rows[5][c]='1';rows[6][c]='2'
        self.assertEqual(active_rows(rows,0,0,Periods.for_day(dt.date(2026,12,28))),(4,5))


class DessertOnlyRecovery(unittest.TestCase):
    def test_completed_week_can_refresh_without_current_procurement(self):
        from friday_meeting.writer import fill_summary
        from unittest.mock import MagicMock
        rows=fixture(True);editor=MagicMock();editor.refresh.return_value=rows
        editor.stable_formula.return_value='48';editor.put_number.return_value=True
        metrics={name:dict(writeoff=Decimal('2.34'),revenue=12345) for name in STORES}
        self.assertEqual(fill_summary(editor,'dessert',Periods.for_day(dt.date(2026,12,3)),metrics),10)
        self.assertTrue(all(call.args[0]==4 for call in editor.put_number.call_args_list))
