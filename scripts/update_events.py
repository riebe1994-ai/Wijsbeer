#!/usr/bin/env python3
"""Evenementen uit de UiTdatabank (publiq) ophalen voor de komende dagen en wegschrijven als data/events.json.

Draait in GitHub Actions (dagelijks), zonder Claude. Nodig: de omgevingsvariabele UIT_CLIENT_ID met een client id
van https://platform.publiq.be (Search API). Optioneel: UIT_BASE (standaard de productie-omgeving;
https://search-test.uitdatabank.be voor de gratis testomgeving, die enkel testgegevens bevat).

    UIT_CLIENT_ID=... python3 scripts/update_events.py

Alleen evenementen waar je er doorgaans een pint kunt drinken: fuiven, feesten, kermissen, markten, festivals,
concerten, eten en drinken... (zie WEL en NIET hieronder). Afgelaste en online evenementen vallen weg.
"""
import datetime, json, os, re, sys, time, urllib.parse, urllib.request
from zoneinfo import ZoneInfo

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import update_data  # noqa: E402  (voor OUT en write_tiles)

BASE = os.environ.get('UIT_BASE', 'https://search.uitdatabank.be').rstrip('/')
CLIENT = os.environ.get('UIT_CLIENT_ID', '').strip()
DAYS = int(os.environ.get('UIT_DAYS', '14'))
REGIONS = ['prv-oost-vlaanderen', 'prv-west-vlaanderen', 'prv-antwerpen', 'prv-limburg', 'prv-vlaams-brabant',
           'reg-brussel']
TZ = ZoneInfo('Europe/Brussels')

# Soorten (term-label van het domein 'eventtype', kleine letters) die we willen, en die we zeker niet willen.
WEL = ('fuif', 'party', 'feest', 'festival', 'kermis', 'markt', 'braderie', 'concert', 'eten', 'drink', 'proeverij',
       'quiz', 'sportwedstrijd', 'evenement', 'beurs', 'carnaval', 'stoet', 'kerst', 'dansavond', 'bal')
NIET = ('tentoonstelling', 'cursus', 'workshop', 'lezing', 'route', 'rondleiding', 'uitstap', 'kamp', 'film',
        'theater', 'voorlezen', 'opendeur', 'spreekuur', 'kinder', 'school')
# Zeker overbodige soorten al op de server weglaten (ids uit de publiq-documentatie): tentoonstelling, cursus,
# lezing, fiets- of wandelroute, rondleiding, kamp, film, theater, dans.
SKIP_IDS = ['0.0.0.0.0', '0.3.1.0.0', '0.3.1.0.1', '0.3.2.0.0', '0.17.0.0.0', '0.7.0.0.0', '0.57.0.0.0',
            '0.50.6.0.0', '0.55.0.0.0', '0.54.0.0.0']
MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']


def get(params):
    url = BASE + '/events?' + urllib.parse.urlencode(params, doseq=True)
    req = urllib.request.Request(url, headers={'x-client-id': CLIENT, 'Accept': 'application/json',
                                               'User-Agent': 'Wijsbeer-update/1.0'})
    for attempt in range(4):
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.load(r)
        except Exception as e:
            if attempt == 3: raise
            print(f'  opnieuw na fout: {e}', file=sys.stderr); time.sleep(5 * (attempt + 1))


def nl(v):
    if isinstance(v, dict): return v.get('nl') or next(iter(v.values()), '')
    return v or ''


def local(ts):
    try: return datetime.datetime.fromisoformat(ts.replace('Z', '+00:00')).astimezone(TZ)
    except Exception: return None


def oh_part(a, b):
    """Eén tijdslot als opening_hours-regel, bv. '2026 Dec 19 11:00-23:00'."""
    d = f'{a.year} {MONTHS[a.month - 1]} {a.day:02d}'
    end = '24:00' if (b.date() > a.date() and b.hour == 0 and b.minute == 0) else f'{b:%H:%M}'
    if b.date() > a.date() + datetime.timedelta(days=1):          # meerdaags zonder uren: hele dagen
        return f'{d}-{MONTHS[b.month - 1]} {b.day:02d} 00:00-24:00' if b.year == a.year else None
    return f'{d} {a:%H:%M}-{end}'


def slots(ev, start, stop):
    """Lijst van (begin, einde) binnen [start, stop]."""
    out = []
    subs = ev.get('subEvent') or []
    if subs:
        for s in subs:
            a, b = local(s.get('startDate', '')), local(s.get('endDate', '') or s.get('startDate', ''))
            if a and b and b >= start and a <= stop and (s.get('status') or {}).get('type', 'Available') != 'Unavailable':
                out.append((a, b))
    elif ev.get('calendarType') in ('single', 'multiple'):
        a, b = local(ev.get('startDate', '')), local(ev.get('endDate', '') or ev.get('startDate', ''))
        if a and b and b >= start and a <= stop: out.append((a, b))
    elif ev.get('calendarType') == 'periodic':                      # periode met vaste openingsuren
        a, b = local(ev.get('startDate', '')), local(ev.get('endDate', ''))
        if a and b and b >= start and a <= stop: out.append((max(a, start), min(b, stop)))
    return out


def hours_of(ev, sl):
    if ev.get('calendarType') == 'periodic' and not ev.get('subEvent'):
        days = {'monday': 'Mo', 'tuesday': 'Tu', 'wednesday': 'We', 'thursday': 'Th', 'friday': 'Fr',
                'saturday': 'Sa', 'sunday': 'Su'}
        rules = []
        for o in ev.get('openingHours') or []:
            dd = ','.join(days[d] for d in o.get('dayOfWeek', []) if d in days)
            if dd and o.get('opens') and o.get('closes'): rules.append(f'{dd} {o["opens"][:5]}-{o["closes"][:5]}')
        return '; '.join(rules)
    parts = [p for p in (oh_part(a, b) for a, b in sorted(sl)[:12]) if p]
    return '; '.join(parts)


def kind(ev):
    labels = [(t.get('label') or '').lower() for t in ev.get('terms') or [] if t.get('domain') == 'eventtype']
    lab = ' '.join(labels)
    if any(w in lab for w in NIET): return None, lab
    if any(w in lab for w in WEL): return labels[0] if labels else '', lab
    return None, lab


def link(ev):
    for u in ev.get('sameAs') or []:
        if 'uitinvlaanderen' in u: return u
    m = re.search(r'/events/([0-9a-f-]{36})', ev.get('@id', ''))
    return f'https://www.uitinvlaanderen.be/agenda/e/x/{m.group(1)}' if m else ''


def main():
    if not CLIENT:
        print('Geen UIT_CLIENT_ID ingesteld: evenementen worden overgeslagen.'); return
    now = datetime.datetime.now(TZ)
    start, stop = now - datetime.timedelta(hours=6), now + datetime.timedelta(days=DAYS)
    q = 'NOT attendanceMode:online AND ' + ' AND '.join(f'NOT terms.id:{i}' for i in SKIP_IDS)
    rows, seen, skipped = [], set(), {}
    for reg in REGIONS:
        got = 0
        for page in range(0, 10000, 200):
            data = get({'regions': reg, 'embed': 'true', 'limit': 200, 'start': page, 'q': q,
                        'dateFrom': start.isoformat(timespec='seconds'), 'dateTo': stop.isoformat(timespec='seconds'),
                        })
            members = data.get('member') or []
            for ev in members:
                if not isinstance(ev, dict): continue
                eid = ev.get('@id', '')
                if eid in seen: continue
                seen.add(eid)
                if (ev.get('workflowStatus') or 'READY_FOR_VALIDATION') in ('DELETED', 'REJECTED', 'DRAFT'): continue
                if (ev.get('status') or {}).get('type') == 'Unavailable': continue
                if ev.get('attendanceMode') == 'online': continue
                k, lab = kind(ev)
                if k is None: skipped[lab] = skipped.get(lab, 0) + 1; continue
                loc = ev.get('location') or {}
                geo = loc.get('geo') or {}
                try: lat, lon = float(geo['latitude']), float(geo['longitude'])
                except Exception: continue
                if not (49.4 < lat < 51.6 and 2.4 < lon < 6.5): continue
                sl = slots(ev, start, stop)
                if not sl: continue
                ad = loc.get('address') or {}
                a = ad if 'streetAddress' in ad else (nl(ad) or {})
                addr = ', '.join(x for x in [nl(loc.get('name')), (a.get('streetAddress') or '').strip(),
                                             ' '.join(x for x in [a.get('postalCode', ''), a.get('addressLocality', '')] if x)] if x)
                name = nl(ev.get('name')).strip()[:80]
                period = f'{min(s for s, _ in sl):%Y-%m-%d}/{max(e for _, e in sl):%Y-%m-%d}'
                rows.append([round(lat, 5), round(lon, 5), name, hours_of(ev, sl)[:300], addr[:120], '', link(ev), period, k[:40]])
                got += 1
            if len(members) < 200 or page + 200 >= min(10000, data.get('totalItems', 0)): break
        print(f'{reg}: {got} evenementen')
    rows.sort(key=lambda x: (x[0], x[1], x[2]))
    top = sorted(skipped.items(), key=lambda x: -x[1])[:15]
    print('niet meegenomen soorten:', ', '.join(f'{k or "?"} ({n})' for k, n in top))
    path = os.path.join(update_data.OUT, 'events.json'); old = None
    if os.path.exists(path):
        try: old = json.load(open(path, encoding='utf-8'))
        except Exception: pass
    today = datetime.date.today().isoformat()
    if not rows and old and old.get('rows'):
        sys.exit('Geen enkel evenement gevonden: vorige gegevens blijven staan.')
    updated = old['updated'] if old and old.get('rows') == rows else today
    with open(path, 'w', encoding='utf-8') as fh:
        json.dump({'updated': updated, 'source': 'UiTdatabank (publiq) / UiTinVlaanderen',
                   'fields': ['lat', 'lon', 'name', 'hours', 'addr', 'phone', 'web', 'period', 'kind'], 'rows': rows},
                  fh, ensure_ascii=False, separators=(',', ':'))
    print(f'events: {len(rows)} evenementen')
    update_data.write_tiles()


if __name__ == '__main__':
    main()
