"""Read-only request parsers reused from the verified production reader."""
import sys,re,csv,io,json,time,ssl,http.cookiejar,urllib.request,urllib.parse,urllib.error,base64,os,zipfile
from decimal import Decimal,ROUND_HALF_UP
from pathlib import Path
from html.parser import HTMLParser
from cryptography.hazmat.primitives import hashes,serialization
from cryptography.hazmat.primitives.asymmetric import padding
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
SU='https://su.lifemart.ru'
D=Decimal
ro=sys.modules[__name__]


class Document(HTMLParser):
    def __init__(self):
        super().__init__()
        self.text, self.rows, self.links, self.prices = [], [], [], []
        self.row = None
        self.cell = None
        self.cell_class = ""
        self.skip = 0

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag in ("script", "style"):
            self.skip += 1
        if tag == "a" and attrs.get("href"):
            self.links.append(attrs["href"])
        if tag == "tr":
            self.row = []
        if tag in ("td", "th"):
            self.cell = []
            self.cell_class = attrs.get("class", "")

    def handle_data(self, data):
        if not self.skip and data.strip():
            self.text.append(data.strip())
            if self.cell is not None:
                self.cell.append(data.strip())

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self.skip = max(0, self.skip - 1)
        if tag in ("td", "th") and self.cell is not None:
            value = " ".join(self.cell)
            if self.row is not None:
                self.row.append(value)
            if "supply-total-price" in self.cell_class.split():
                self.prices.append(number(value))
            self.cell = None
        if tag == "tr" and self.row is not None:
            self.rows.append(self.row)
            self.row = None

def number(value):
    return Decimal(re.sub(r"\s", "", value).replace(",", "."))

def normalize(value):
    value = value.casefold().replace("ё", "е")
    value = re.sub(r"\b(?:ип|ооо|индивидуальный|предприниматель)\b", " ", value)
    return re.sub(r"[^а-яa-z0-9]+", " ", value).strip()

def supplier_identity(value):
    # Report counterparty labels can add an RC channel marker which is absent
    # from the same request's supplier field. Do not approximate other names.
    return normalize(re.sub(r'\s*\(\s*РЦ\s*\)\s*$', '', value, flags=re.I))

def supplier_column(supplier, headers):
    distribution_center = bool(re.search(r"\(\s*РЦ\s*\)", supplier, re.I))
    supplier = normalize(supplier)
    # A whole-word prefix permits an abbreviated surname header, but rejects ambiguity.
    matches = []
    for index, header in enumerate(headers):
        name = normalize(header)
        if len(name) < 4 or name in {"дата", "план", "остаток", "день недели"}:
            continue
        if supplier == name or supplier.startswith(name + " ") or name.startswith(supplier + " "):
            matches.append(index)
    if matches:
        return matches[0] if len(matches) == 1 else None
    # Personal suppliers are often abbreviated to a surname in the sheet.
    # Permit a one-character typo/inflection, but never choose between rivals.
    def distance(a, b):
        previous = list(range(len(b) + 1))
        for i, x in enumerate(a, 1):
            current = [i]
            for j, y in enumerate(b, 1):
                current.append(min(current[-1] + 1, previous[j] + 1,
                                   previous[j - 1] + (x != y)))
            previous = current
        return previous[-1]
    def surname_key(value):
        return re.sub(r"(ов|ев|ин)а$", r"\1", value)
    # A distribution-centre counterparty must not become a different personal
    # supplier through a one-letter surname approximation (Мухачев / Мурачев).
    if distribution_center:
        return None
    surname = surname_key(supplier.split()[0]) if supplier else ""
    candidates = []
    for index, header in enumerate(headers):
        words = normalize(header).split()
        if not words or len(surname) < 6 or len(words[0]) < 6:
            continue
        # A close surname is insufficient when the sheet gives a full name.
        given = supplier.split()[1:]
        if any(a != b and not (len(a) == 1 and b.startswith(a))
               and not (len(b) == 1 and a.startswith(b))
               for a, b in zip(given, words[1:])):
            continue
        other = surname_key(words[0])
        transposition = len(surname) == len(other) and any(
            surname == other[:i] + other[i+1] + other[i] + other[i+2:]
            for i in range(len(other)-1))
        if distance(surname, other) <= 1 or transposition:
            candidates.append(index)
    return candidates[0] if len(candidates) == 1 else None

class ReadOnlySU:
    def __init__(self, browser_context=None):
        self.opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
        self.browser_context = browser_context
        self.browser_transport = False

    def browser_read(self, path, encoded, timeout):
        # Called only after request() has validated the exact read endpoint.
        from daily_metrics.extended_io import browser_transport_failure
        from playwright.sync_api import TimeoutError as BrowserTimeout
        context = self.browser_context
        deadline = time.monotonic() + 2 * timeout
        for attempt in range(2):
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise ConnectionError('SU browser read deadline exhausted')
            budget = min(timeout * 1000, max(1, int(remaining * 1000)))
            try:
                if encoded is None:
                    response = context.request.get(SU + path, timeout=budget)
                else:
                    response = context.request.post(SU + path, data=encoded,
                        headers={'Content-Type':'application/x-www-form-urlencoded'}, timeout=budget)
                if response.status in (429, 500, 502, 503, 504):
                    raise ConnectionError('Temporary SU browser server response')
                if response.status != 200:
                    raise RuntimeError('SU browser read HTTP ' + str(response.status))
                break
            except Exception as exc:
                failure = browser_transport_failure(exc)
                if not isinstance(failure, (TimeoutError, BrowserTimeout, ConnectionError)):
                    raise
                if attempt:
                    raise ConnectionError('SU browser read transport unavailable') from None
                print('SU: retrying the same approved read after network failure.', flush=True)
        expected, actual = urllib.parse.urlsplit(SU + path), urllib.parse.urlsplit(response.url)
        if (actual.scheme, actual.netloc) != ('https', 'su.lifemart.ru'):
            raise RuntimeError('SU browser read left approved origin')
        root_redirect=expected.path=='/' and actual.path in ('/','/site/login','/dashboad/dashboad/index')
        if expected.path != '/site/login' and actual.path != expected.path and not root_redirect:
            raise RuntimeError('SU browser read left approved endpoint')
        return response.text()

    def activate_browser_transport(self):
        cookies=[]
        for handler in self.opener.handlers:
            if hasattr(handler,'cookiejar'):
                cookies.extend({'name':c.name,'value':c.value,'domain':c.domain,
                    'path':c.path,'secure':c.secure} for c in handler.cookiejar)
        if cookies:self.browser_context.add_cookies(cookies)
        self.browser_transport=True
        print('SU: using browser transport for the same approved read endpoints.',flush=True)

    def request(self, path, data=None):
        allowed_posts = {"/site/login", "/turnover/supplyRequest/report"}
        parsed = urllib.parse.urlsplit(path)
        if parsed.scheme or parsed.netloc:
            raise ValueError("Only relative SU paths are permitted")
        allowed_gets = (
            "/", "/site/login", "/dashboad/api/header", "/turnover/supplyRequest/report")
        if data is not None and parsed.path not in allowed_posts:
            raise ValueError("Application writes are forbidden")
        if data is None and parsed.path not in allowed_gets and not re.fullmatch(
                r"/turnover/supplyRequest/view/\d+", parsed.path):
            raise ValueError("Unapproved read endpoint")
        encoded = urllib.parse.urlencode(data).encode() if data is not None else None
        attempts = 3  # Only read endpoints and same-credential login passed the allowlist above.
        # Generating a request card can exceed the former 35s during SU load.
        # Keep retries limited and give only approved card GETs a longer wait.
        read_timeout = 60 if parsed.path == '/turnover/supplyRequest/report' or (
            data is None and re.fullmatch(r"/turnover/supplyRequest/view/\d+", parsed.path)) else 35
        if self.browser_transport:
            return self.browser_read(path, encoded, read_timeout)
        for attempt in range(attempts):
            try:
                with self.opener.open(SU + path, encoded, timeout=read_timeout) as response:
                    return response.read().decode("utf-8")
            except urllib.error.HTTPError as exc:
                if exc.code not in (429, 500, 502, 503, 504) or attempt + 1 == attempts:
                    raise
            except (TimeoutError, urllib.error.URLError) as exc:
                if isinstance(getattr(exc,'reason',None),ssl.SSLCertVerificationError):raise
                if attempt + 1 == attempts:
                    if self.browser_context is not None:
                        self.activate_browser_transport()
                        return self.browser_read(path, encoded, read_timeout)
                    raise
            # No URLs, remote error text, credentials or request bodies in logs.
            print('Read-only SU request retry after transient network failure.', flush=True)
            time.sleep(attempt + 1)

    def login(self):
        username, password = credentials()
        self.request("/")
        result = self.request("/site/login", {
            "LoginForm[username]": username, "LoginForm[password]": password, "yt0": "Войти"})
        if "LoginForm[password]" in result:
            raise RuntimeError("SU login failed")

def spreadsheet(ident, gid):
    # Retry only the read, never a sheet write or a supplier request mutation.
    # Re-fetch a fresh export; stale rows must not pass the pre-write checks.
    for attempt in range(3):
        url = f"https://docs.google.com/spreadsheets/d/{ident}/export?format=csv&gid={gid}&cachebust={time.time_ns()}"
        try:
            with urllib.request.urlopen(url, timeout=35) as response:
                if "csv" not in response.headers.get("Content-Type", ""):
                    raise RuntimeError("Spreadsheet did not return CSV")
                rows = list(csv.reader(io.StringIO(response.read().decode("utf-8-sig"))))
            break
        except urllib.error.HTTPError as exc:
            code = exc.code
            exc.close()
            print(f'Spreadsheet read failed: HTTP {code}; attempt={attempt + 1}/3', flush=True)
            if code not in (429, 500, 502, 503, 504) or attempt == 2:
                raise RuntimeError(f'Spreadsheet read failed: HTTP {code}') from None
        except (TimeoutError, urllib.error.URLError):
            print(f'Spreadsheet read failed: network; attempt={attempt + 1}/3', flush=True)
            if attempt == 2:
                raise RuntimeError('Spreadsheet read failed: network') from None
        time.sleep(2 ** (attempt + 1))
    header = next((row for row in rows if len(row) > 1 and row[1] == "Дата"), None)
    if not header:
        raise RuntimeError("Spreadsheet headers missing")
    return header, rows

class Stop(RuntimeError):
    pass

class Card(ro.Document):
    def __init__(self):
        super().__init__()
        self.items = []
        self.item = None
        self.kind = ''

    def handle_starttag(self, tag, attrs):
        super().handle_starttag(tag, attrs)
        attrs = dict(attrs)
        if tag == 'tr':
            self.item = {}
        if tag == 'td':
            self.kind = attrs.get('class', '')
            if 'supply-nomenclature' in self.kind:
                self.item['id'] = attrs.get('data-id')

    def handle_endtag(self, tag):
        if tag == 'td' and self.cell is not None and self.item is not None:
            val = ' '.join(self.cell)
            for cls, key in [('supply-nomenclature', 'name'), ('supply-totla-count', 'quantity'),
                             ('supply-item-price', 'price'), ('supply-package-volume', 'packing')]:
                if cls in self.kind.split():
                    self.item[key] = val
        if tag == 'tr' and self.item and 'id' in self.item:
            self.items.append(self.item)
        super().handle_endtag(tag)

    def field(self, name):
        matches = [r[1] for r in self.rows if len(r) == 2 and r[0] == name]
        if len(matches) != 1:
            raise Stop('Card field missing or ambiguous')
        return matches[0]

def card(client, ident, title, supplier, arrival=None):
    doc = Card()
    doc.feed(client.request('/turnover/supplyRequest/view/' + ident))
    if ro.normalize(doc.field('Подразделение')) != ro.normalize(title):
        raise Stop('Card branch changed')
    if ro.supplier_identity(doc.field('Поставщик')) != ro.supplier_identity(supplier):
        raise Stop('Card supplier changed')
    if arrival and doc.field('Дата привоза заявки') != arrival:
        raise Stop('Card arrival changed')
    if not doc.items or len({i['id'] for i in doc.items}) != len(doc.items):
        raise Stop('Card item schema invalid')
    for item in doc.items:
        for key in ('quantity', 'price', 'packing'):
            item[key] = str(ro.number(item[key]))
        if D(item['quantity']) < 0 or D(item['price']) <= 0:
            raise Stop('Card quantities/prices invalid')
    if sum(D(x['quantity']) * D(x['price']) for x in doc.items) != sum(doc.prices):
        raise Stop('Card totals inconsistent')
    return doc

def total(items):
    return sum((D(x['quantity']) * D(x['price']) for x in items), D(0))

def report(client, dep, title, date, arrival=False):
    field = 'date_arrives' if arrival else 'date_created'
    params = {'SupplyRequest[department_id][]': dep,
              'SupplyRequest[date_created_from]': '', 'SupplyRequest[date_created_to]': '',
              'SupplyRequest[date_arrives_from]': '', 'SupplyRequest[date_arrives_to]': '',
              f'SupplyRequest[{field}_from]': date, f'SupplyRequest[{field}_to]': date,
              'SupplyRequest[actual_applications]': '1', 'yt11': 'Сформировать'}
    pending, visited, results, ids = [1], set(), [], set()
    while pending:
        page = min(pending)
        pending.remove(page)
        if page in visited:
            continue
        if len(visited) >= 1000:
            raise Stop('Report pagination limit exceeded')
        visited.add(page)
        path = '/turnover/supplyRequest/report'
        if page != 1:
            path += '?SupplyRequest_page=' + str(page)
        doc = ro.Document()
        # Repeat filters on every page; never follow arbitrary remote URLs.
        doc.feed(client.request(path, params))
        for row in doc.rows:
            if len(row) < 12 or not re.fullmatch(r'\d{7,12}', row[1]):
                continue
            if ro.normalize(row[6]) != ro.normalize(title):
                raise Stop('Report department mismatch')
            if row[1] in ids:
                raise Stop('Duplicate report IDs across pages; unstable report')
            ids.add(row[1])
            results.append({'id': row[1], 'supplier': row[8], 'status': row[9]})
        for link in doc.links:
            parsed = urllib.parse.urlsplit(link)
            query = urllib.parse.parse_qs(parsed.query)
            keys = [k for k in query if k == 'page' or k.endswith('_page')]
            if not keys:
                continue
            if (parsed.scheme or parsed.netloc or parsed.path not in ('', '/turnover/supplyRequest/report')
                    or keys != ['SupplyRequest_page']):
                raise Stop('Unrecognized report pagination link')
            values = query[keys[0]]
            if len(values) != 1 or not re.fullmatch(r'[1-9]\d*', values[0]):
                raise Stop('Invalid report page')
            target = int(values[0])
            if target not in visited and target not in pending:
                pending.append(target)
    return results

def seal_images(directory,public_key_b64,destination):
    public=serialization.load_pem_public_key(base64.b64decode(public_key_b64,validate=True))
    archive=io.BytesIO()
    with zipfile.ZipFile(archive,'w',zipfile.ZIP_DEFLATED) as z:
        for path in sorted(Path(directory).glob('*')):
            if path.suffix in ('.png','.json'):z.write(path,path.name)
    key=AESGCM.generate_key(bit_length=256);nonce=os.urandom(12)
    wrapped=public.encrypt(key,padding.OAEP(mgf=padding.MGF1(hashes.SHA256()),algorithm=hashes.SHA256(),label=None))
    payload={'version':1,'key':base64.b64encode(wrapped).decode(),'nonce':base64.b64encode(nonce).decode(),
        'data':base64.b64encode(AESGCM(key).encrypt(nonce,archive.getvalue(),b'lifemart-review-v1')).decode()}
    Path(destination).write_text(json.dumps(payload))
