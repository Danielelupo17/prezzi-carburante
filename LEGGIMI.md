# Prezzi carburante vicino a me

App web che mostra i prezzi ufficiali dei distributori intorno a te, presi dagli
open data del Ministero delle Imprese e del Made in Italy (MIMIT, Osservaprezzi carburanti).
Diesel in evidenza, poi benzina, GPL e metano; self o servito; ordinata per prezzo o distanza.

## Da dove vengono i dati e a quando risalgono

- `anagrafica_impianti_attivi.csv` e `prezzo_alle_8.csv` dal sito MIMIT:
  https://www.mimit.gov.it/it/open-data/elenco-dataset/carburanti-prezzi-praticati-e-anagrafica-degli-impianti
- Il Ministero aggiorna i file una volta al giorno, con i prezzi in vigore alle 8:00
  (secondo la pagina del dataset, la pubblicazione di oggi riporta la situazione alle 8 del giorno prima).
- L'app mostra in alto la **data di estrazione** del file e, per ogni distributore,
  **quando il gestore ha comunicato il prezzo** (campo `dtComu`). Se il prezzo è vecchio
  di più di 7 giorni lo segna in arancione.

## Tempo reale

Su GitHub il workflow `.github/workflows/aggiorna.yml` gira ogni 30 minuti con
`python3 scripts/build.py --live`: oltre ai CSV legge, regione per regione, i prezzi
in tempo reale del servizio Osservaprezzi (carburanti.mise.gov.it/ospzApi, non documentato).
Se il servizio non risponde o restituisce meno di 5.000 distributori, l'app usa solo il CSV.

## Come si usa

1. Prepara i dati (serve solo Python 3, nessuna libreria da installare):

       python3 scripts/build.py

   Crea `site/data/` (circa 5-10 MB divisi in piccoli file per zona; il telefono scarica solo la sua zona).

2. Pubblica la cartella `site/` su un hosting statico **in HTTPS**
   (il GPS del telefono funziona solo su HTTPS). Opzioni gratuite:
   - Netlify Drop (https://app.netlify.com/drop): trascini la cartella `site`.
   - Cloudflare Pages: carichi la cartella `site`.
   - GitHub Pages: c'è già il workflow `.github/workflows/aggiorna.yml` che ogni mattina
     scarica i dati e ripubblica da solo (serve repository pubblico con account gratuito).

3. Per avere i prezzi aggiornati ogni giorno, rilancia `scripts/build.py` e ripubblica
   (con GitHub Pages lo fa il workflow da solo).

Prova sul PC senza pubblicare nulla:

    python3 scripts/build.py
    cd site && python3 -m http.server 8000
    # apri http://localhost:8000 (su localhost il GPS funziona)

Sul telefono, dal browser: "Aggiungi a schermata Home" per averla come un'app.

## Note

- Se neghi il permesso di posizione puoi cercare un comune.
- "Includi premium" aggiunge gasolio/benzina speciali (Blue Diesel, HVO, ecc.).
- Licenza dei dati: IODL 2.0.
