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
from datetime import datetime, timezone

URL_ANAG = "https://www.mimit.gov.it/images/exportCSV/anagrafica_impianti_attivi.csv"
URL_PREZZI = "https://www.mimit.gov.it/images/exportCSV/prezzo_alle_8.csv"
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


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--anagrafica")
    ap.add_argument("--prezzi")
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

    tiles = defaultdict(list)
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
        c = comuni[(com, prov)]
        c[0] += lat; c[1] += lng; c[2] += 1
        n += 1

    if n < 1000:
        sys.exit(f"Troppi pochi distributori validi ({n}): formato CSV cambiato? Dati non aggiornati.")

    tdir = os.path.join(OUT, "tiles")
    shutil.rmtree(tdir, ignore_errors=True)
    os.makedirs(tdir, exist_ok=True)
    for k, st in tiles.items():
        with open(os.path.join(tdir, k + ".json"), "w", encoding="utf-8") as f:
            json.dump({"f": fuels, "s": st}, f, ensure_ascii=False, separators=(",", ":"))
    with open(os.path.join(OUT, "comuni.json"), "w", encoding="utf-8") as f:
        json.dump(sorted([[c, p, round(v[0] / v[2], 4), round(v[1] / v[2], 4)] for (c, p), v in comuni.items()]),
                  f, ensure_ascii=False, separators=(",", ":"))
    meta = {
        "estrazione": estr_p or estr_a,
        "estrazione_anagrafica": estr_a,
        "generato": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "distributori": n,
        "tiles": sorted(tiles),
        "fonte": [URL_ANAG, URL_PREZZI],
    }
    with open(os.path.join(OUT, "meta.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=1)
    print(f"OK: {n} distributori, {len(tiles)} riquadri, estrazione {meta['estrazione']}")


if __name__ == "__main__":
    main()
