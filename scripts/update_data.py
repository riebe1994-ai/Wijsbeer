#!/usr/bin/env python3
"""Zet een geojsonseq-bestand met Belgische POI's (uit osmium export) om naar compacte JSON per groep in data/.
Alleen standaardbibliotheek nodig.

Gebruik:  python3 scripts/update_data.py poi.geojsonseq [adressen.geojsonseq aanvullingen.json]
Omgeving: MIN_SCALE (0 = geen ondergrens, voor tests), OUT_DIR
"""
import json, math, os, re, sys, datetime

OUT = os.environ.get('OUT_DIR', os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'data'))
SCALE = float(os.environ.get('MIN_SCALE', '1'))

# Zelfde groepen als in index.html. 'min' = ondergrens: minder resultaten betekent dat er iets misliep.
GROUPS = {
    'special':  {'min': 100,  'tags': {'shop': {'alcohol', 'wine', 'beverages'}}},
    'pubs':     {'min': 500,  'tags': {'amenity': {'pub', 'bar', 'biergarten'}}},
    'general':  {'min': 1000, 'tags': {'shop': {'supermarket', 'convenience', 'department_store'}}},
    'hopeless': {'min': 3000, 'tags': {'amenity': {'restaurant', 'fast_food', 'cafe', 'nightclub', 'stripclub', 'brothel'}, 'leisure': {'sports_centre', 'stadium'}}},
}

def centroid(geom):
    t, c = geom.get('type'), geom.get('coordinates')
    if t == 'Point': return c[1], c[0]
    ring = c[0] if t == 'Polygon' else c[0][0] if t == 'MultiPolygon' else None
    if not ring: return None
    pts = ring[:-1] if len(ring) > 1 and ring[0] == ring[-1] else ring
    return sum(p[1] for p in pts) / len(pts), sum(p[0] for p in pts) / len(pts)

def classify(tags):
    for g, d in GROUPS.items():                    # eerste passende groep wint (speciaalzaak voor winkel)
        for k, vals in d['tags'].items():
            if tags.get(k) in vals: return g
    return None

KIND = {'alcohol': 'drankwinkel', 'wine': 'wijnhandel', 'beverages': 'drankenhandel', 'supermarket': 'supermarkt',
        'convenience': 'buurt- of nachtwinkel', 'department_store': 'warenhuis', 'pub': 'café', 'bar': 'bar',
        'biergarten': 'biertuin', 'restaurant': 'restaurant', 'fast_food': 'snackbar', 'cafe': 'koffiehuis of tearoom',
        'nightclub': 'nachtclub', 'stripclub': 'stripclub', 'brothel': 'club', 'sports_centre': 'sportcentrum',
        'stadium': 'stadion'}

SPORT = {'swimming': 'zwembad', 'soccer': 'voetbal', 'tennis': 'tennis', 'fitness': 'fitness', 'multi': 'meerdere sporten',
         'basketball': 'basketbal', 'volleyball': 'volleybal', 'billiards': 'biljart', 'bowling': '10-pin bowling',
         '10pin': 'bowling', 'padel': 'padel', 'squash': 'squash', 'equestrian': 'paardrijden', 'ice_skating': 'schaatsen',
         'climbing': 'klimmen', 'badminton': 'badminton', 'table_tennis': 'tafeltennis', 'futsal': 'zaalvoetbal',
         'handball': 'handbal', 'hockey': 'hockey', 'darts': 'darts', 'shooting': 'schieten', 'cycling': 'wielrennen',
         'athletics': 'atletiek', 'archery': 'boogschieten', 'golf': 'golf'}

def kind_of(p):
    """Preciezere soort voor de app, bv. 'frituur' of 'sportcentrum' in plaats van enkel de groep."""
    v = p.get('shop') if p.get('shop') in KIND else p.get('amenity') if p.get('amenity') in KIND else p.get('leisure')
    k = KIND.get(v, '')
    cuis = (p.get('cuisine') or '').lower()
    if v == 'fast_food' and ('friture' in cuis or 'frituur' in cuis or 'fries' in cuis or 'chips' in cuis): k = 'frituur'
    if v == 'convenience' and (p.get('opening_hours') or '').startswith(('24/7', 'Mo-Su 1', 'Mo-Su 2')): k = 'nachtwinkel'
    if v in ('sports_centre', 'stadium') and p.get('sport'):
        sp = p['sport'].split(';')[0]
        k = f"{k} ({SPORT.get(sp, sp.replace('_', ' '))})"
    return k

def read_seq(path):
    with open(path, encoding='utf-8') as fh:
        for line in fh:
            line = line.strip('\x1e\n ')
            if not line: continue
            try: yield json.loads(line)
            except ValueError: continue

def meters(a, b):
    import math
    return math.hypot((a[0] - b[0]) * 111320, (a[1] - b[1]) * 111320 * math.cos(math.radians(a[0])))

def add_extras(rows, adr_path, extra_path):
    """Plaatsen uit aanvullingen.json via hun adres op de kaart zetten."""
    today = datetime.date.today().isoformat()
    extras = [e for e in json.load(open(extra_path, encoding='utf-8')).get('plaatsen', []) if not e.get('tot') or e['tot'] >= today]  # verlopen evenementen weg
    want = {}
    for e in extras:
        if 'lat' in e and 'lon' in e: continue                      # heeft al coördinaten
        want.setdefault((e['straat'].strip().lower(), str(e['nr']).strip().lower()), []).append(e)
    found = {}
    for f in read_seq(adr_path):
        p = f.get('properties') or {}
        key = ((p.get('addr:street') or '').strip().lower(), (p.get('addr:housenumber') or '').strip().lower())
        if key not in want: continue
        ll = centroid(f.get('geometry') or {})
        if not ll: continue
        for e in want[key]:
            pc_ok = not e.get('postcode') or p.get('addr:postcode') in (None, '', e['postcode'])
            near_ok = not e.get('bij') or meters(ll, e['bij']) < 6000
            if pc_ok and near_ok:
                found.setdefault(id(e), (ll, p))
    added = 0
    for e in extras:
        g = e.get('groep')
        if g not in rows: print(f'?? aanvulling {e.get("naam")}: onbekende groep {g}', file=sys.stderr); continue
        if 'lat' in e and 'lon' in e:
            ll, p = (float(e['lat']), float(e['lon'])), {}
        elif id(e) not in found:
            print(f'?? aanvulling {e["naam"]}: adres {e.get("straat")} {e.get("nr")} niet gevonden', file=sys.stderr); continue
        else:
            ll, p = found[id(e)]
        nm = e['naam'].strip().lower()
        if any(r[2].strip().lower() == nm and meters(ll, r) < 150 for gg in rows.values() for r in gg):
            print(f'-- aanvulling {e["naam"]} staat al in OSM, overgeslagen'); continue
        addr = e.get('adres') or f'{e.get("straat", "")} {e.get("nr", "")}, {e.get("postcode", "")} {p.get("addr:city") or e.get("gemeente", "")}'.replace('  ', ' ').strip(' ,')
        periode = f'{e.get("van", "")}/{e.get("tot", "")}' if (e.get('van') or e.get('tot')) else ''
        row = [round(ll[0], 5), round(ll[1], 5), e['naam'][:80], (e.get('uren') or '')[:200], addr[:120], '', '']
        if periode: row.append(periode)                              # 8e veld: geldigheidsperiode
        while len(row) < 8: row.append('')
        row.append((e.get('soort') or '')[:40])                      # 9e veld: soort
        for gg in rows:                                              # naamloos OSM-punt op dezelfde plek = dezelfde zaak
            rows[gg] = [r for r in rows[gg] if r[2] or meters(ll, r) >= 30]
        rows[g].append(row)
        added += 1
    print(f'aanvullingen toegevoegd: {added} van {len(extras)}')

TILE = 5   # tegels van 1/5 graad (ca. 22 x 14 km): de app laadt enkel de tegels rond je positie

def write_tiles():
    """Knipt elk groepsbestand in tegels: data/tiles/<groep>/<a>_<b>.json met a = floor(lat*5), b = floor(lon*5).
    Zo downloadt de app enkele tientallen kB in plaats van het hele land."""
    base = os.path.join(OUT, 'tiles'); index = {}
    for g in list(GROUPS) + ['events']:                           # events.json komt uit update_events.py
        path = os.path.join(OUT, f'{g}.json')
        if not os.path.exists(path): continue
        j = json.load(open(path, encoding='utf-8')); tiles = {}
        for r in j['rows']:
            tiles.setdefault(f'{math.floor(r[0] * TILE)}_{math.floor(r[1] * TILE)}', []).append(r)
        d = os.path.join(base, g); os.makedirs(d, exist_ok=True)
        for f in os.listdir(d):                                   # verdwenen tegels opruimen
            if f[:-5] not in tiles: os.remove(os.path.join(d, f))
        for k, rows in tiles.items():
            body = json.dumps(rows, ensure_ascii=False, separators=(',', ':'))
            fp = os.path.join(d, k + '.json')
            if not os.path.exists(fp) or open(fp, encoding='utf-8').read() != body:
                with open(fp, 'w', encoding='utf-8') as fh: fh.write(body)
        index[g] = {'updated': j['updated'], 'tiles': sorted(tiles)}
    with open(os.path.join(base, 'index.json'), 'w', encoding='utf-8') as fh:
        json.dump({'size': 1 / TILE, 'groups': index}, fh, separators=(',', ':'))

def fill_addresses(rows, path):
    """Plaatsen zonder (volledig) adres krijgen het dichtstbijzijnde OSM-adrespunt, gemarkeerd met '± '.
    Zo kan Google Maps 'Lidl' of 'Cafetaria' eenduidig opzoeken in plaats van eender welke vestiging."""
    C = 1000                                                   # fijn raster: ~110 x 70 m
    need = {}
    for g, rr in rows.items():
        for r in rr:
            if not r[4] or not re.search(r'\d{4}', r[4]):     # geen adres, of geen postcode
                need.setdefault((int(r[0] * C), int(r[1] * C)), []).append(r)
    if not need: return
    best = {}                                                  # id(rij) -> (afstand, adrestekst)
    loc = {}                                                   # grof raster (~2 km) -> Counter((postcode, gemeente))
    n = 0
    for f in read_seq(path):
        p = f.get('properties') or {}
        hn, st = (p.get('addr:housenumber') or '').strip(), (p.get('addr:street') or p.get('addr:place') or '').strip()
        ll = centroid(f.get('geometry') or {})
        if not ll: continue
        n += 1
        pc, city = (p.get('addr:postcode') or '').strip(), (p.get('addr:city') or '').strip()
        if pc or city:
            c = loc.setdefault((int(ll[0] * 50), int(ll[1] * 50)), {}); k = (pc, city); c[k] = c.get(k, 0) + 1
        if not (hn and st): continue
        a, b = int(ll[0] * C), int(ll[1] * C)
        for da in (-1, 0, 1):
            for db in (-2, -1, 0, 1, 2):                         # 100 m in elke richting
                for r in need.get((a + da, b + db), ()):
                    d = meters(ll, r)
                    if d <= 100 and d < best.get(id(r), (1e9,))[0]:
                        best[id(r)] = (d, f'{st} {hn}', pc, city)
    def locality(r, pc='', city=''):
        if pc and city: return f'{pc} {city}'
        a, b = int(r[0] * 50), int(r[1] * 50)
        for ring in range(0, 3):
            cnt = {}
            for da in range(-ring, ring + 1):
                for db in range(-ring, ring + 1):
                    for k, v in loc.get((a + da, b + db), {}).items():
                        if k[0] and k[1]: cnt[k] = cnt.get(k, 0) + v
            if cnt:
                k = max(cnt, key=cnt.get); return f'{pc or k[0]} {city or k[1]}'
        return ' '.join(x for x in (pc, city) if x)
    full = part = 0
    for rr in need.values():
        for r in rr:
            if r[4]:                                           # straat bekend, gemeente ontbreekt
                lc = locality(r)
                if lc: r[4] = f'{r[4]}, {lc}'[:120]; part += 1
            elif id(r) in best:
                _, street, pc, city = best[id(r)]
                r[4] = ('± ' + ', '.join(x for x in (street, locality(r, pc, city)) if x))[:120]; full += 1
            else:
                lc = locality(r)
                if lc: r[4] = f'± {lc}'; part += 1
    print(f'adressen aangevuld: {full} via een adrespunt, {part} enkel met postcode/gemeente ({n} adrespunten gelezen)')

def main(src, adr_path=None, extra_path=None, alladr_path=None):
    rows = {g: [] for g in GROUPS}; seen = set()
    with open(src, encoding='utf-8') as fh:
        for line in fh:
            line = line.strip('\x1e\n ')
            if not line: continue
            try: f = json.loads(line)
            except ValueError: continue
            p = f.get('properties') or {}
            g = classify(p)
            ll = centroid(f.get('geometry') or {}) if g else None
            if not g or not ll: continue
            uid = p.get('@id') or f.get('id')
            if uid is not None:
                if uid in seen: continue
                seen.add(uid)
            name = (p.get('name') or p.get('brand') or p.get('operator') or '').strip()[:80]
            hours = (p.get('opening_hours') or '').strip()[:200]
            street = ' '.join(x for x in [(p.get('addr:street') or p.get('addr:place') or '').strip(), (p.get('addr:housenumber') or '').strip()] if x)
            town = ' '.join(x for x in [(p.get('addr:postcode') or '').strip(), (p.get('addr:city') or '').strip()] if x)
            addr = ', '.join(x for x in [street, town] if x)[:120]
            phone = (p.get('phone') or p.get('contact:phone') or '').strip()[:30]
            web = (p.get('website') or p.get('contact:website') or '').strip()[:120]
            rows[g].append([round(ll[0], 5), round(ll[1], 5), name, hours, addr, phone, web, '', kind_of(p)])
    if adr_path and extra_path:
        add_extras(rows, adr_path, extra_path)
    # Naamloze plaatsen: zonder adres zeggen ze niets ("Café", maar welk?), dus weg.
    for g in rows:
        before = len(rows[g]); rows[g] = [r for r in rows[g] if r[2] or r[4]]
        print(f'{g}: {before - len(rows[g])} naamloze plaatsen zonder adres weggelaten')
    if alladr_path: fill_addresses(rows, alladr_path)
    os.makedirs(OUT, exist_ok=True)
    today = datetime.date.today().isoformat(); failed = []
    for g, d in GROUPS.items():
        r = sorted(rows[g], key=lambda x: (x[0], x[1], x[2]))   # vaste volgorde: ongewijzigde data = geen nieuwe commit
        if len(r) < d['min'] * SCALE:
            print(f'!! {g}: maar {len(r)} resultaten (minimum {int(d["min"] * SCALE)}), niet bijgewerkt', file=sys.stderr); failed.append(g); continue
        path = os.path.join(OUT, f'{g}.json'); old = None
        if os.path.exists(path):
            try: old = json.load(open(path, encoding='utf-8'))
            except Exception: pass
        updated = old['updated'] if old and old.get('rows') == r else today
        with open(path, 'w', encoding='utf-8') as fh:
            json.dump({'updated': updated, 'fields': ['lat', 'lon', 'name', 'hours', 'addr', 'phone', 'web', 'period', 'kind'], 'rows': r}, fh, ensure_ascii=False, separators=(',', ':'))
        print(f'{g}: {len(r)} plaatsen')
    write_tiles()
    meta = {}
    for g in GROUPS:
        p = os.path.join(OUT, f'{g}.json')
        if os.path.exists(p):
            j = json.load(open(p, encoding='utf-8')); meta[g] = {'updated': j['updated'], 'count': len(j['rows'])}
    json.dump(meta, open(os.path.join(OUT, 'meta.json'), 'w'), indent=1)
    if len(failed) == len(GROUPS): sys.exit('Alle groepen mislukt')

if __name__ == '__main__':
    if len(sys.argv) not in (2, 4, 5): sys.exit(__doc__)
    main(*sys.argv[1:])
