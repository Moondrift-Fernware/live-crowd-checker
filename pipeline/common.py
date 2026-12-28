"""Shared helpers for the Hush Hour data pipeline. Standard library only."""
import json, math, os, pathlib, time, urllib.error, urllib.parse, urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
CACHE = ROOT / 'pipeline' / 'cache'
UA = {'User-Agent': 'hush-hour-prototype/0.1 (+https://github.com/Moondrift-Fernware/live-crowd-checker)'}
CONFIG = json.loads((ROOT / 'pipeline' / 'config.json').read_text(encoding='utf8'))


def fetch(url, data=None, headers=None, cache=None, max_age=None, timeout=180, retries=3):
    """GET (or POST when data is given). With cache=name the bytes are kept in pipeline/cache
    and reused until max_age seconds old (None = keep for good)."""
    if cache:
        p = CACHE / cache
        if p.exists() and (max_age is None or time.time() - p.stat().st_mtime < max_age):
            return p.read_bytes()
    h = dict(UA)
    h.update(headers or {})
    for k in range(retries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, data=data, headers=h), timeout=timeout) as r:
                b = r.read()
            break
        except urllib.error.HTTPError as e:
            if e.code in (429, 500, 502, 503, 504) and k < retries - 1:
                time.sleep(15 * (k + 1))
                continue
            raise
        except (urllib.error.URLError, TimeoutError):
            if k < retries - 1:
                time.sleep(10)
                continue
            raise
    if cache:
        CACHE.mkdir(parents=True, exist_ok=True)
        (CACHE / cache).write_bytes(b)
    return b


def fetch_json(*a, **k):
    return json.loads(fetch(*a, **k))


def datagov_headers():
    key = os.environ.get('DATAGOV_KEY')
    return {'x-api-key': key} if key else {}


def datagov_rows(dataset_id, cache_days=30):
    """All rows of a data.gov.sg table, paged gently (the open API rate-limits bursts)."""
    rows, off = [], 0
    while True:
        url = f'https://data.gov.sg/api/action/datastore_search?resource_id={dataset_id}&limit=2500&offset={off}'
        d = fetch_json(url, headers=datagov_headers(), cache=f'dg_{dataset_id}_{off}.json', max_age=cache_days * 86400)
        r = d['result']['records']
        rows += r
        off += len(r)
        if not r or off >= d['result'].get('total', off):
            return rows
        time.sleep(2)


def lta_key():
    return os.environ.get('LTA_KEY', '').strip()


def lta(path, **kw):
    return fetch_json('https://datamall2.mytransport.sg/ltaodataservice/' + path,
                      headers={'AccountKey': lta_key(), 'accept': 'application/json'}, **kw)


def overpass_csv(query, cache, max_age=30 * 86400):
    body = urllib.parse.urlencode({'data': query}).encode()
    for url in ('https://overpass-api.de/api/interpreter', 'https://overpass.kumi.systems/api/interpreter'):
        try:
            t = fetch(url, data=body, cache=cache, max_age=max_age, timeout=400).decode('utf8')
            return [l.split('\t') for l in t.splitlines() if l.strip()]
        except Exception as e:  # try the mirror
            print('  overpass failed at', url, e)
    raise RuntimeError('Overpass unavailable')


def km(lat1, lon1, lat2, lon2):
    t = math.radians
    a = math.sin(t(lat2 - lat1) / 2) ** 2 + math.cos(t(lat1)) * math.cos(t(lat2)) * math.sin(t(lon2 - lon1) / 2) ** 2
    return 12742 * math.asin(math.sqrt(a))


class Grid:
    """Bucket points so 'everything within r km of a store' is quick."""
    def __init__(self, items, cell=0.01):  # items: (lat, lon, payload)
        self.cell, self.b = cell, {}
        for it in items:
            self.b.setdefault((int(it[0] / cell), int(it[1] / cell)), []).append(it)

    def near(self, lat, lon, r_km):
        n = int(r_km / (111 * self.cell)) + 1
        ci, cj = int(lat / self.cell), int(lon / self.cell)
        out = []
        for i in range(ci - n, ci + n + 1):
            for j in range(cj - n, cj + n + 1):
                for it in self.b.get((i, j), ()):
                    d = km(lat, lon, it[0], it[1])
                    if d <= r_km:
                        out.append((d, it))
        return sorted(out, key=lambda x: x[0])


def svy21_to_wgs84(N, E):
    """SVY21 (used in HDB carpark data) to latitude/longitude. Standard SLA transverse Mercator inverse."""
    a, f = 6378137.0, 1 / 298.257223563
    oLat, oLon, oN, oE, k = 1.366666, 103.833333, 38744.572, 28001.642, 1.0
    b = a * (1 - f)
    e2 = 2 * f - f * f
    e4, e6 = e2 * e2, e2 ** 3
    A0 = 1 - e2 / 4 - 3 * e4 / 64 - 5 * e6 / 256
    A2 = 3 / 8 * (e2 + e4 / 4 + 15 * e6 / 128)
    A4 = 15 / 256 * (e4 + 3 * e6 / 4)
    A6 = 35 * e6 / 3072
    n = (a - b) / (a + b)
    n2, n3, n4 = n * n, n ** 3, n ** 4
    G = a * (1 - n) * (1 - n2) * (1 + 9 * n2 / 4 + 225 * n4 / 64) * math.pi / 180

    def M(lat):
        r = math.radians(lat)
        return a * (A0 * r - A2 * math.sin(2 * r) + A4 * math.sin(4 * r) - A6 * math.sin(6 * r))

    s = ((M(oLat) + (N - oN) / k) / G) * math.pi / 180
    lp = (s + (3 * n / 2 - 27 * n3 / 32) * math.sin(2 * s) + (21 * n2 / 16 - 55 * n4 / 32) * math.sin(4 * s)
          + (151 * n3 / 96) * math.sin(6 * s) + (1097 * n4 / 512) * math.sin(8 * s))
    sl2 = math.sin(lp) ** 2
    rho = a * (1 - e2) / (1 - e2 * sl2) ** 1.5
    v = a / math.sqrt(1 - e2 * sl2)
    p1 = v / rho
    p2, p3, p4 = p1 ** 2, p1 ** 3, p1 ** 4
    t = math.tan(lp)
    t2, t4, t6 = t * t, t ** 4, t ** 6
    Ep = E - oE
    x = Ep / (k * v)
    x3, x5, x7 = x ** 3, x ** 5, x ** 7
    lf = t / (k * rho)
    lat = (lp - lf * (Ep * x / 2)
           + lf * (Ep * x3 / 24) * (-4 * p2 + 9 * p1 * (1 - t2) + 12 * t2)
           - lf * (Ep * x5 / 720) * (8 * p4 * (11 - 24 * t2) - 12 * p3 * (21 - 71 * t2) + 15 * p2 * (15 - 98 * t2 + 15 * t4) + 180 * p1 * (5 * t2 - 3 * t4) + 360 * t4)
           + lf * (Ep * x7 / 40320) * (1385 - 3633 * t2 + 4095 * t4 + 1575 * t6))
    sec = 1 / math.cos(lp)
    lon = (math.radians(oLon) + x * sec - (x3 * sec / 6) * (p1 + 2 * t2)
           + (x5 * sec / 120) * (-4 * p3 * (1 - 6 * t2) + p2 * (9 - 68 * t2) + 72 * p1 * t2 + 24 * t4)
           - (x7 * sec / 5040) * (61 + 662 * t2 + 1320 * t4 + 720 * t6))
    return math.degrees(lat), math.degrees(lon)


def load_stores():
    return json.loads((ROOT / 'stores.json').read_text(encoding='utf8'))
