#!/usr/bin/env python3
"""Scarica i CSV ufficiali MIMIT (Osservaprezzi carburanti) e prepara i dati per l'app.

Uso:
    python3 scripts/build.py                 # scarica dal sito del Ministero
    python3 scripts/build.py --anagrafica A.csv --prezzi P.csv   # usa file gia' scaricati

Scrive in site/data/:
    meta.json           data di estrazione, ora di generazione, conteggi
    comuni.json         elenco comuni con coordinate medie (ricerca manuale)
    tiles/LAT_LNG.json  distributori e prezzi, divisi in riquadri di 1 grado
Solo libreria standard di Python 3.8+.
"""
import argparse, csv, io, json, math, os, re, shutil, sys, urllib.request
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

URL_ANAG = "https://www.mimit.gov.it/images/exportCSV/anagrafica_impianti_attivi.csv"
URL_PREZZI = "https://www.mimit.gov.it/images/exportCSV/prezzo_alle_8.csv"
API = "https://carburanti.mise.gov.it/ospzApi"
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36"
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "site", "data")


def download(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "text/csv,*/*"})
    with urllib.request.urlopen(req, timeout=180) as r:
        return r.read()


def decode(raw):
    for enc in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            pass
    return raw.decode("latin-1", "replace")


def read_csv(text):
    """Restituisce (data_estrazione, righe come dict). Gestisce separatore | o ;."""
    lines = text.splitlines()
    estr = None
    m = re.search(r"(\d{4}-\d{2}-\d{2})", lines[0]) if lines else None
    if lines and "strazione" in lines[0]:
        estr = m.group(1) if m else lines[0].strip()
        lines = lines[1:]
    header = lines[0]
    sep = "|" if header.count("|") >= header.count(";") else ";"
    rdr = csv.reader(lines, delimiter=sep, quotechar='"')
    cols = [c.strip().lower() for c in next(rdr)]
    rows = []
    for r in rdr:
        if not r or len(r) < 3:
            continue
        rows.append({cols[i]: (r[i].strip() if i < len(r) else "") for i in range(len(cols))})
    return estr, rows


def api(path, body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(API + path, data=data, method="POST" if data else "GET",
                                 headers={"User-Agent": UA, "Content-Type": "application/json", "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=120) as r:
        return json.loads(r.read().decode("utf-8"))


def fetch_live():
    """Prezzi in tempo reale da Osservaprezzi, regione per regione.
    Restituisce {id: {"name","brand","lat","lng","ts","fuels":[(nome, prezzo, self)]}}."""
    import time
    regions = [r["id"] for r in api("/registry/region").get("results", [])]
    out = {}
    for rid in regions:
        res = None
        for attempt in range(3):
            try:
                res = api("/search/area", {"region": int(rid)}).get("results", [])
                break
            except Exception as e:
                print(f"  regione {rid}: tentativo {attempt + 1} fallito ({e})", file=sys.stderr)
                time.sleep(5)
        if res is None:
            continue
        for st in res:
            ts = (st.get("insertDate") or "")[:16].replace("T", " ")
            loc = st.get("location") or {}
            out[str(st["id"])] = {
                "name": st.get("name") or "", "brand": st.get("brand") or "",
                "lat": loc.get("lat"), "lng": loc.get("lng"), "ts": ts,
                "fuels": [(f["name"], f["price"], 1 if f.get("isSelf") else 0)
                          for f in st.get("fuels", []) if f.get("price")],
            }
        print(f"  regione {rid}: {len(res)} distributori")
        time.sleep(1)
    return out


def num(v):
    try:
        return float(v.replace(",", "."))
    except (ValueError, AttributeError):
        return None


def iso_dt(v):
    """GG/MM/AAAA hh:mm:ss -> AAAA-MM-GG hh:mm"""
    m = re.match(r"(\d{1,2})/(\d{1,2})/(\d{4})\s+(\d{1,2}):(\d{2})", v or "")
    if not m:
        return v or ""
    d, mo, y, h, mi = m.groups()
    return f"{y}-{int(mo):02d}-{int(d):02d} {int(h):02d}:{mi}"


GIORNI_STORICO = 15
BASE = {"gasolio": "d", "benzina": "b", "gpl": "g", "metano": "m"}


def load_prev_storico(k):
    """Storico gia' pubblicato per un riquadro: dal sito online (STORICO_URL) o dalla cartella locale."""
    base = os.environ.get("STORICO_URL", "").rstrip("/")
    try:
        if base:
            req = urllib.request.Request(f"{base}/data/storico/{k}.json", headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.loads(r.read().decode("utf-8"))
        with open(os.path.join(OUT, "storico", k + ".json"), encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def build_storico(tiles, fuels):
    """Un prezzo al giorno per gli ultimi GIORNI_STORICO giorni, per i 4 carburanti base.
    Il prezzo e' il self piu' basso (o il servito, se manca il self). Per i giorni dalla data
    in cui il gestore ha comunicato il prezzo attuale fino a oggi il prezzo e' noto: e' quello attuale.
    Il resto viene dalle esecuzioni precedenti, lette dal sito gia' pubblicato."""
    today = datetime.now(ZoneInfo("Europe/Rome")).date()
    days = [(today - timedelta(days=i)).isoformat() for i in range(GIORNI_STORICO - 1, -1, -1)]
    base_of = {i: BASE.get(n.lower().strip()) for i, n in enumerate(fuels)}
    sdir = os.path.join(OUT, "storico")
    out, n_prev = {}, 0
    for k, stations in tiles.items():
        prev = load_prev_storico(k)
        if prev:
            n_prev += 1
        pdays = prev.get("giorni", []) if prev else []
        pst = prev.get("s", {}) if prev else {}
        res = {}
        for st in stations:
            sid = str(st[0])
            cur = {}
            for fi, p, self_, dt in st[9]:
                b = base_of.get(fi)
                if not b:
                    continue
                key = (0 if self_ else 1, p)
                if b not in cur or key < cur[b][0]:
                    cur[b] = (key, p, (dt or "")[:10])
            entry = {}
            for b, (_, p, since) in cur.items():
                old = dict(zip(pdays, pst.get(sid, {}).get(b, [])))
                vals = []
                for d in days:
                    if d == days[-1] or (since and d >= since):
                        vals.append(round(p * 1000))
                    else:
                        vals.append(old.get(d))
                entry[b] = vals
            if entry:
                res[sid] = entry
        out[k] = {"giorni": days, "s": res}
    shutil.rmtree(sdir, ignore_errors=True)
    os.makedirs(sdir, exist_ok=True)
    for k, v in out.items():
        with open(os.path.join(sdir, k + ".json"), "w", encoding="utf-8") as f:
            json.dump(v, f, separators=(",", ":"))
    print(f"Storico: {len(out)} riquadri, {n_prev} con dati precedenti")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--anagrafica")
    ap.add_argument("--prezzi")
    ap.add_argument("--live", action="store_true", help="sovrapponi i prezzi in tempo reale di Osservaprezzi")
    a = ap.parse_args()

    raw_a = open(a.anagrafica, "rb").read() if a.anagrafica else download(URL_ANAG)
    raw_p = open(a.prezzi, "rb").read() if a.prezzi else download(URL_PREZZI)
    estr_a, anag = read_csv(decode(raw_a))
    estr_p, prezzi = read_csv(decode(raw_p))

    def g(r, *keys):
        for k in keys:
            if k in r:
                return r[k]
        return ""

    by_id = defaultdict(list)
    fuels, fuel_idx = [], {}
    for r in prezzi:
        sid = g(r, "idimpianto")
        p = num(g(r, "prezzo"))
        name = g(r, "desccarburante")
        if not sid or p is None or p <= 0 or not name:
            continue
        if name not in fuel_idx:
            fuel_idx[name] = len(fuels)
            fuels.append(name)
        by_id[sid].append([fuel_idx[name], round(p, 3), 1 if g(r, "isself") == "1" else 0, iso_dt(g(r, "dtcomu"))])

    live, live_at = {}, None
    if a.live:
        try:
            live = fetch_live()
            live_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        except Exception as e:
            print(f"Tempo reale non disponibile, uso solo il CSV: {e}", file=sys.stderr)
        if len(live) < 5000:
            print(f"Tempo reale incompleto ({len(live)} distributori): uso solo il CSV", file=sys.stderr)
            live, live_at = {}, None

    def fi(name):
        if name not in fuel_idx:
            fuel_idx[name] = len(fuels)
            fuels.append(name)
        return fuel_idx[name]

    n_live = 0
    for sid, L in live.items():
        if L["fuels"]:
            by_id[sid] = [[fi(nm), round(p, 3), sf, L["ts"]] for nm, p, sf in L["fuels"]]
            n_live += 1

    tiles = defaultdict(list)
    seen = set()
    comuni = defaultdict(lambda: [0.0, 0.0, 0])
    n = 0
    for r in anag:
        sid = g(r, "idimpianto")
        lat, lng = num(g(r, "latitudine")), num(g(r, "longitudine"))
        if not sid or lat is None or lng is None or not (35 < lat < 48 and 6 < lng < 19.5):
            continue
        if sid not in by_id:
            continue
        com, prov = g(r, "comune").title(), g(r, "provincia").upper()
        tiles[f"{math.floor(lat)}_{math.floor(lng)}"].append([
            int(sid) if sid.isdigit() else sid,
            g(r, "nome impianto"), g(r, "bandiera"), g(r, "indirizzo"), com, prov,
            round(lat, 6), round(lng, 6), 1 if "auto" in g(r, "tipo impianto").lower() else 0,
            by_id[sid],
        ])
        seen.add(sid)
        c = comuni[(com, prov)]
        c[0] += lat; c[1] += lng; c[2] += 1
        n += 1

    # distributori presenti solo nel tempo reale (es. nuovi, non ancora nel CSV)
    for sid, L in live.items():
        if sid in seen or not L["fuels"] or L["lat"] is None or L["lng"] is None:
            continue
        lat, lng = float(L["lat"]), float(L["lng"])
        if not (35 < lat < 48 and 6 < lng < 19.5):
            continue
        tiles[f"{math.floor(lat)}_{math.floor(lng)}"].append([
            int(sid) if sid.isdigit() else sid, L["name"], L["brand"], "", "", "",
            round(lat, 6), round(lng, 6), 0, by_id[sid]])
        n += 1

    if n < 1000:
        sys.exit(f"Troppi pochi distributori validi ({n}): formato CSV cambiato? Dati non aggiornati.")

    tdir = os.path.join(OUT, "tiles")
    shutil.rmtree(tdir, ignore_errors=True)
    os.makedirs(tdir, exist_ok=True)
    for k, st in tiles.items():
        with open(os.path.join(tdir, k + ".json"), "w", encoding="utf-8") as f:
            json.dump({"f": fuels, "s": st}, f, ensure_ascii=False, separators=(",", ":"))
    build_storico(tiles, fuels)
    with open(os.path.join(OUT, "comuni.json"), "w", encoding="utf-8") as f:
        json.dump(sorted([[c, p, round(v[0] / v[2], 4), round(v[1] / v[2], 4)] for (c, p), v in comuni.items()]),
                  f, ensure_ascii=False, separators=(",", ":"))
    meta = {
        "estrazione": estr_p or estr_a,
        "estrazione_anagrafica": estr_a,
        "generato": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "distributori": n,
        "tempo_reale": live_at,
        "distributori_tempo_reale": n_live,
        "tiles": sorted(tiles),
        "fonte": [URL_ANAG, URL_PREZZI],
    }
    with open(os.path.join(OUT, "meta.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=1)
    print(f"OK: {n} distributori ({n_live} in tempo reale), {len(tiles)} riquadri, estrazione CSV {meta['estrazione']}")


if __name__ == "__main__":
    main()
