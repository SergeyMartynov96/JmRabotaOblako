"""Bounded native editor operations; no private Sheets write protocol."""
import csv
import io
import json
import re
import time
from dataclasses import dataclass
from html.parser import HTMLParser
from types import SimpleNamespace
from daily_metrics.io import RevenueSheet,csv_sheet
from daily_metrics.core import StructureError,a1,number,value


@dataclass
class Cell:
    text: str=''
    formula: str=''
    raw: object=None


class ClipboardTable(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.rows=[];self.row=None;self.cell=None;self.parts=[]
    def handle_starttag(self,tag,attrs):
        if tag=='tr':self.row=[]
        if tag in ('td','th') and self.row is not None:
            attrs=dict(attrs);raw=None
            if 'data-sheets-value' in attrs:
                decoded=json.loads(attrs['data-sheets-value'])
                raw=decoded.get('3',decoded.get('2'))
            self.cell=Cell('',attrs.get('data-sheets-formula',''),raw);self.parts=[]
        if tag=='br' and self.cell is not None:self.parts.append('\n')
    def handle_data(self,data):
        if self.cell is not None:self.parts.append(data)
    def handle_endtag(self,tag):
        if tag in ('td','th') and self.cell is not None:
            self.cell.text=''.join(self.parts).strip();self.row.append(self.cell);self.cell=None
        if tag=='tr' and self.row is not None:
            if self.row:self.rows.append(self.row)
            self.row=None


def parse_clipboard(html,height,width):
    if 'data-sheets-' not in html:raise StructureError('Native Sheets clipboard metadata unavailable')
    parser=ClipboardTable();parser.feed(html)
    rows=parser.rows
    if len(rows)!=height or any(len(r)!=width for r in rows):
        raise StructureError('Copied Sheets range dimensions do not match selection')
    return rows


def literal(cell):
    if cell.formula:return cell.formula
    return str(cell.raw) if cell.raw is not None else cell.text


class NativeSheet(RevenueSheet):
    def __init__(self,browser,book,gid):
        super().__init__(browser,SimpleNamespace(book=book,revenue_gid=gid,name='Weekly meeting'),None)
        self.book=book;self.gid=gid
    def select(self,cell):
        self.page.bring_to_front()
        box=self.page.locator('#t-name-box')
        for attempt in range(3):
            self.page.keyboard.press('Escape')
            box.fill(cell);box.press('Enter')
            for _ in range(20):
                self.page.wait_for_timeout(250)
                actual=box.input_value().replace('$','').upper()
                if actual==cell.replace('$','').upper():return
        safe=lambda v:v if re.fullmatch(r'[A-Z]+[0-9]+(?::[A-Z]+[0-9]+)?',v) else 'unknown'
        print(json.dumps({'weekly_selection_mismatch':{'requested':safe(cell.upper()),'selected':safe(actual)}}),flush=True)
        raise StructureError('Selection mismatch: requested '+cell+' selected '+actual)
    def copy_matrix(self,row,col,height,width):
        cell=a1(row,col)+':'+a1(row+height-1,col+width-1)
        self.select(cell)
        self.page.keyboard.press('Control+C')
        self.page.wait_for_timeout(500)
        html=self.page.evaluate('''async () => {
          for (const item of await navigator.clipboard.read()) {
            if (item.types.includes('text/html')) return await (await item.getType('text/html')).text();
          }
          return '';
        }''')
        return parse_clipboard(html,height,width)
    def paste_text(self,cell,text):
        self.select(cell)
        self.page.evaluate('(text) => navigator.clipboard.writeText(text)',text)
        self.page.keyboard.press('Control+V');self.page.wait_for_timeout(400)
        self.page.keyboard.press('Enter');self.page.wait_for_timeout(500)
        self.page.keyboard.press('Escape')
    def clear(self,area):
        self.select(area);self.page.keyboard.press('Backspace');self.page.wait_for_timeout(300)
    def copy_to(self,source,destination,*,format_only=False):
        self.select(source);self.page.keyboard.press('Control+C');self.page.wait_for_timeout(300)
        self.select(destination);self.page.keyboard.press('Control+Alt+V' if format_only else 'Control+V');self.page.wait_for_timeout(500)
        self.page.keyboard.press('Escape')
    def insert_row(self,row):
        # Sheets native shortcut: insert rows above the selected whole row.
        self.select(f'{row+1}:{row+1}')
        self.page.keyboard.press('Control+Alt+Equal')
        self.page.wait_for_timeout(1200)
    def append_week_columns(self,col):
        # Official Sheets/Chrome shortcut: Insert -> Columns -> right.
        try:
            blank=self.copy_matrix(0,col+10,1,10)
        except StructureError:
            blank=None  # The grid may end at the previous block.
        if blank is not None:
            if any(c.text or c.formula for c in blank[0]):
                raise StructureError('TOP new columns are not empty')
            return
        first=a1(0,col)[:-1];last=a1(0,col+9)[:-1]
        self.select(first+':'+last)
        self.page.keyboard.press('Alt+i');self.page.wait_for_timeout(300)
        self.page.keyboard.press('c');self.page.wait_for_timeout(300)
        self.page.keyboard.press('o')
        self.page.wait_for_timeout(1000)
        blank=self.copy_matrix(0,col+10,1,10)
        if any(c.text or c.formula for c in blank[0]):
            raise StructureError('TOP new columns are not empty')
    def await_cells(self,expected,*,formulas=False):
        """One CSV export per attempt validates all bounded scalar writes together."""
        for attempt in range(5):
            rows=self.refresh()
            bad=[]
            for (r,c),wanted in expected.items():
                got=value(rows,r,c)
                if wanted=='':ok=not got.strip()
                else:
                    try:
                        # CSV uses the displayed formatting. Allow half of its
                        # least significant displayed decimal (e.g. whole ruble).
                        digits=len(got.rstrip('%').split(',')[-1]) if ',' in got else 0
                        actual=number(got.rstrip('%'))
                        target=number(str(wanted).rstrip('%'))
                        ok=abs(actual-target)<=number(str(0.5*10**(-digits)))
                    except StructureError:ok=got.strip()==str(wanted).strip()
                if not ok:bad.append(a1(r,c))
            if not bad:return rows
            self.page.wait_for_timeout(1000)
        raise StructureError('Persisted weekly values differ at '+','.join(bad[:5]))
    def put_number(self,r,c,amount,*,percent=False,replace=False):
        if not replace and self.stable_formula(a1(r,c)):return False
        text=format(amount,'f').replace('.',',')+('%' if percent else '')
        # Native paste retains destination formatting; explicit % works for both
        # old integer-percentage and native-percent source styles.
        self.paste_text(a1(r,c),text)
        return True
