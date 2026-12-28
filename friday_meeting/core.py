"""Pure planning rules; no authentication, browser, or write operations."""
import datetime as dt
import re
from dataclasses import dataclass
from decimal import Decimal
from daily_metrics.core import StructureError, number, value, a1

STORES = ('М42', 'АВ12', 'Г34', 'К44', 'Х76')
ALIASES = {'М42': 'М42', 'АВ12': 'АВ12', 'АВ': 'АВ12',
           'Г34': 'Г34', 'ГАЗ34': 'Г34', 'К44': 'К44', 'Х76': 'Х76'}


def store_name(raw):
    return ALIASES.get(re.sub(r'\s+', '', raw).upper())


@dataclass(frozen=True)
class Periods:
    previous: dt.date
    current: dt.date
    following: dt.date

    @classmethod
    def for_day(cls, day):
        monday = day - dt.timedelta(days=day.weekday())
        return cls(monday - dt.timedelta(days=7), monday, monday + dt.timedelta(days=7))

    def days(self, start):
        return tuple(start + dt.timedelta(days=i) for i in range(7))


@dataclass(frozen=True)
class Change:
    sheet: str
    store: str
    cell: str
    value: str
    reason: str


def aggregate_daily(records, days):
    """Never turn a partial week or failed source into a complete week's figure."""
    if set(records) != set(days):
        raise StructureError('Seven unique completed source dates required')
    revenue = sum((number(records[d]['revenue']) for d in days), Decimal(0))
    procurement = sum((number(records[d]['procurement']) for d in days), Decimal(0))
    writeoff = sum((number(records[d]['writeoff']) for d in days), Decimal(0))
    if revenue <= 0:
        raise StructureError('Positive weekly revenue required for ratios')
    osa = sum((number(records[d]['osa']) for d in days), Decimal(0)) / 7
    return {'revenue': revenue, 'procurement': procurement,
            'writeoff': writeoff / revenue * 100, 'osa': osa}


def weekly_row(rows, header, col, week):
    """Store blocks have independent vertical extents; never select another year."""
    end = next((r for r in range(header + 2, len(rows))
                if value(rows, r, col).strip().casefold() == 'неделя'), len(rows))
    matches = [r for r in range(header + 2, end)
               if value(rows, r, col).strip() == str(week)]
    if not matches:
        raise StructureError('Target week missing')
    return matches[-1]  # Latest occurrence inside this store's own block.


def blocks(rows):
    found = {}
    for r, row in enumerate(rows[:-1]):
        for c, raw in enumerate(row):
            name = store_name(raw)
            if name and value(rows, r + 1, c).strip().casefold() != 'неделя' and c and value(rows, r + 1, c - 1).strip().casefold() == 'неделя':
                c -= 1
            if name and value(rows, r + 1, c).strip().casefold() == 'неделя':
                if name in found:
                    raise StructureError('Duplicate target store block')
                found[name] = (r, c)
    if set(found) != set(STORES):
        raise StructureError('All five target store blocks must be present')
    return found


def week_label(day):
    """Workbook weeks start Monday; the week containing January 1 is week 1."""
    monday=day-dt.timedelta(days=day.weekday())
    year=(monday+dt.timedelta(days=6)).year
    first=dt.date(year,1,1)
    first-=dt.timedelta(days=first.weekday())
    return (monday-first).days//7+1


def following_week_matches(raw, periods):
    return str(raw).strip()==str(week_label(periods.following))


def next_row_plan(rows, sheet, store, header, col, periods, dessert=False):
    current_week = week_label(periods.current)
    following_week = week_label(periods.following)
    r = weekly_row(rows, header, col, current_week)
    if following_week_matches(value(rows, r + 1, col), periods):
        return [], []
    width = 9 if dessert else 13
    if any(value(rows, r + 1, c).strip() for c in range(col, col + width)):
        return [], [store + ': following row occupied; native cell insertion required']
    new = r + 1
    revenue_col = col + (5 if dessert else 7)
    purchase_col = col + 1
    old_revenue = value(rows, r, revenue_col)
    number(old_revenue)  # Reject empty/error/unfinished plans.
    # Formula for procurement uses the preceding plan's coefficient, without
    # copying any preceding actual value into a future actual cell.
    old_plan = number(value(rows, r, purchase_col))
    old_sales = number(old_revenue)
    if old_sales <= 0 or old_plan <= 0:
        raise StructureError('Positive plan and revenue required')
    result = [Change(sheet, store, a1(new, col), str(following_week), 'next_week'),
              Change(sheet, store, a1(new, revenue_col), old_revenue, 'copy_revenue_plan')]
    # Exact original formula/format must be read natively before applying;
    # preview deliberately does not invent or rewrite that formula.
    return result, [store + ': copy native formatting/formulas before apply']


def summary_plan(rows, sheet, periods, metrics, dessert=False):
    changes, blockers = [], []
    for store, (h, c) in blocks(rows).items():
        try:
            r = weekly_row(rows, h, c, week_label(periods.previous))
            data = metrics.get(store, {})
            fields = ((2, 'procurement'), (4, 'writeoff'),
                      (6, 'revenue')) if dessert else ((2, 'procurement'), (4, 'writeoff'),
                                                       (6, 'osa'), (8, 'revenue'))
            for offset, field in fields:
                if not dessert and value(rows,r,c+offset).strip():continue
                if field not in data:
                    blockers.append(store + ': missing validated ' + field)
                else:
                    amount = number(data[field])
                    changes.append(Change(sheet, store, a1(r, c + offset), format(amount, 'f'),
                                          'refresh_complete_previous_week'))
            if dessert:
                current = weekly_row(rows, h, c, week_label(periods.current))
                if store=='К44':pass
                elif 'current_procurement' in data:
                    changes.append(Change(sheet, store, a1(current, c + 2),
                                          format(number(data['current_procurement']), 'f'), 'current_week_procurement'))
                else:
                    blockers.append(store + ': missing complete current dessert procurement')
            extension, missing = next_row_plan(rows, sheet, store, h, c, periods, dessert)
            changes += extension
            blockers += missing
        except StructureError as exc:
            blockers.append(store + ': ' + str(exc))
    return changes, blockers


def tops_plan(rows, sheet, periods, observations):
    """Only fill missing numeric facts for our stores; preserve all other cells."""
    changes, missing = [], []
    labels = {'топ30': 'food', 'топ10десерты': 'dessert', 'топ15япония': 'japan'}
    dates = set(periods.days(periods.previous) + periods.days(periods.current))
    for r, row in enumerate(rows):
        for c, raw in enumerate(row):
            label = re.sub(r'\s+', '', raw).casefold()
            if label not in labels:
                continue
            category = labels[label]
            for dc in range(c + 1, min(c + 8, len(row))):
                try:
                    day = dt.datetime.strptime(value(rows, r, dc), '%d.%m.%Y').date()
                except ValueError:
                    continue
                if day not in dates:
                    continue
                for sr in range(r + 1, min(r + 14, len(rows))):
                    store = store_name(value(rows, sr, c))
                    if not store or value(rows, sr, dc).strip():
                        continue
                    observed = observations.get((store, day, category))
                    if observed is None:
                        missing.append((store, day.isoformat(), category))
                        continue
                    amount = number(observed)
                    if not 0 <= amount <= 100:
                        raise StructureError('Top percentage outside 0..100')
                    changes.append(Change(sheet, store, a1(sr, dc), format(amount, 'f') + '%', 'missing_top'))
    return changes, missing
