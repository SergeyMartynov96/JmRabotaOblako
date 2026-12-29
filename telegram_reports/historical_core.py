"""Exact period and unambiguous addresses for the requested historical export."""
import datetime as dt,re
from types import SimpleNamespace
from daily_metrics.core import StructureError
START=dt.date(2025,12,30)
END=dt.date(2026,1,14)  # Superset's upper bound is exclusive.
STORES=(('АВ12','антонавалека12'),('ЕЦ','ельцин'),('М42','малышева42'),('В15','вайнера15'),('К44','куйбышева44'),('Л25','ленина25'),('Т96','татищева96'),('Г34','газовиков34'),('С45','сперанского45'),('Э30/4','эрвье30'))
def address(s):return re.sub(r'[^а-яa-z0-9]','',s.casefold().replace('ё','е'))
def resolve_titles(titles):
    result=[]
    for code,needle in STORES:
        found=[t for t in titles if needle in address(t)]
        if len(found)!=1:raise StructureError('Historical address missing or ambiguous: '+code)
        result.append(SimpleNamespace(name=code,title=found[0]))
    return result
