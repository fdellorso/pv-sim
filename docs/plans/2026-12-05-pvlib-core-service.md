# Piano — `pvlib-core` (libreria) + `pvlib-service` (API su Render)

Data: 2026-12-05 · Repo: pv-sim · Stato: approvato dall'utente, da eseguire in build mode

> Nota: questo file va copiato in `docs/plans/2026-12-05-pvlib-core-service.md`
> come prima azione della build mode (in plan mode non si scrive nel repo).

## 1. Intento e motivazione

Estrarre la parte pvlib di PV-Sim in una **libreria condivisa dentro questo repo**
(fonte unica di verità del calcolo solare) ed esporla tramite un **servizio API
autosufficiente su un branch long-lived**, deployato su **Render free** via
integrazione Git. Il servizio alimenta il porting Laravel di PV-Sim (prodotto
separato) e, opzionalmente, pv-sim stesso.

Contesto: in parallelo l'utente sviluppa un'app Laravel (impianti solari +
ricerca tetti) su shared hosting PHP. Quell'app replicherà PV-Sim in PHP:
battery/economics/optimizer saranno riscritti in PHP (possibile: è aritmetica
semplice), mentre il calcolo pvlib (weather + PV model) resta irripetibile in
PHP e viene consumato via API.

## 2. Obiettivi / non-obiettivi / anti-obiettivi

**Obiettivi**
- API generica e universale: configurazione pvlib completa dal client
  (`arrays[]` multi-falda, modelli temperatura/AOI/spectral, perdite, inverter,
  clipping).
- Endpoint anche per i soli dati meteo/irraggiamento (`/v1/weather`) — utile
  alla ricerca tetti.
- Branch `pvlib-service` autoconsistente: solo libreria + adapter + Docker,
  senza web/worker/Postgres/Redis.
- pv-sim invariato nel comportamento di default; modalità API opzionale via env.
- Vettori golden di validazione, riutilizzabili domani per verificare il
  porting PHP.

**Non-obiettivi**
- Batteria, economia, ottimizzatore nell'API (li farà PHP).
- Auth multi-tenant, rate limiting complesso, SLA.
- Modificare il comportamento del motore di pv-sim.

**Anti-obiettivi**
- Dipendenze del servizio da DB/Redis o da disco persistente (Render free non
  li ha).
- Payload pesanti di default (la serie a 15 min è ~1 MB: solo a richiesta
  esplicita).

## 3. Vincoli

| Vincolo | Impatto sul design |
|---|---|
| Render free: 512 MB RAM, 0.1 CPU | pvlib+numpy+pandas+scipy ≈ 200 MB — ok. ModelChain sub-secondo. |
| Cold start ~1 min dopo 15 min di inattività | Documentato; opzionale ping esterno (UptimeRobot) — attenzione alle 750 ore/mese. |
| Filesystem effimero | Cache PVGIS solo in RAM (LRU); nessuno stato persistente richiesto. |
| Render espone `PORT` variabile d'ambiente | Il servizio deve bindare `0.0.0.0:$PORT`. |
| Deploy via Git branch | Il branch deve avere `Dockerfile` alla root (o path configurato in `render.yaml`). |
| PVGIS esterno (latenza, disponibilità) | Cache + errori 502 con codice chiaro; nessun retry aggressivo. |
| Prodotti separati | pv-sim Python resta com'è; il porting Laravel è un prodotto a parte. |

## 4. Architettura

```
Repo pv-sim
├── main ──────────────────────────────────────────┐
│   src/engine/                                     │
│   │   weather/  provider.py (interfaccia)         │
│   │             pvgis.py (TMY SARAH3 + cache)     │
│   │             csv.py (dati dal client)          │
│   │   pv/       model.py (ModelChain wrapper)     │
│   └── (load/battery/economics: invariati)         │
│   tests/  + tests/golden/ (vettori di parità)     │
│                                                   │
└── branch pvlib-service ◄── merge regolare da main ┘
    src/service/    FastAPI adapter (sottile)
    Dockerfile      python:3.12-slim + uv, solo engine+service
    render.yaml     blueprint Render
    README.md       istruzioni deploy

Laravel (prodotti separati)          Render free
┌──────────────────────┐   HTTPS   ┌──────────────────────┐
│ Porting PV-Sim       │ ────────► │ pvlib-service        │
│ Ricerca tetti        │  /v1/*    │  FastAPI + pvlib     │
│ (replica battery/    │           │  cache PVGIS (RAM)   │
│  economics in PHP)   │           └──────────┬───────────┘
└──────────────────────┘                      │
                                    PVGIS-SARAH3 (EC)

pv-sim (opzionale, PVLIB_ENDPOINT impostato) ──► stesso servizio
```

Decisioni architetturali prese con l'utente:
- Libreria condivisa **dentro pv-sim** (non repo separato), su `main`.
- Branch long-lived **`pvlib-service`** per la parte autosufficiente (pattern
  identico a `desktop`: fix su `main`, merge nel branch, mai il contrario).
- L'autosufficienza la dà il **Dockerfile** (installa solo libreria + adapter);
  il branch serve a tenere `main` pulito dal codice specifico del servizio.
- pv-sim può allacciarsi al servizio come **modalità opzionale** (coerenza
  runtime + cache PVGIS condivisa); default = libreria locale.

## 5. Design API

**Endpoint**

| Metodo | Path | Scopo |
|---|---|---|
| `GET` | `/health` | Liveness (usato da Render come health check) |
| `GET` | `/v1/weather` | Dati TMY per lat/lon: aggregati mensili/annui di default, serie con `resolution=hourly\|15min` |
| `POST` | `/v1/pv/production` | Produzione FV per uno o più array; `location` **oppure** `weather` esplicita dal client |
| `POST` | `/v1/pv/production:batch` | Più siti (ricerca tetti), max N configurabile |

**Request tipo** (`POST /v1/pv/production`):

```json
{
  "location": {"lat": 41.9, "lon": 12.5, "tz": "Europe/Rome"},
  "arrays": [
    {"tilt": 30, "azimuth": 180, "power_kw": 6.0},
    {"tilt": 15, "azimuth": 270, "power_kw": 3.0}
  ],
  "inverter_power_kw": 8.0,
  "system_losses_pct": 14.0,
  "models": {"temperature": "sapm", "aoi": "no_loss", "spectral": "no_loss"},
  "output": {"aggregates": true, "series": null}
}
```

**Response**: `annual_kwh`, `monthly_kwh[12]`, `specific_yield_kwh_per_kwp` +
`series` opzionale (kW, risoluzione scelta). Errori in stile problem+json;
PVGIS giù → `502 pvgis_unavailable`. Auth opzionale via `X-API-Key` (env,
disabilitata se vuota). OpenAPI automatica su `/docs`.

**Universalità**: tutti i parametri pvlib oggi cablati (`gamma_pdc`,
`racking_model`, `module_type`, modelli) diventano campi opzionali con
**default = comportamento attuale di pv-sim** — così pv-sim non cambia
risultati e il client Laravel può personalizzare tutto.

## 6. Refactor libreria (su `main`)

1. Riorganizzare `weather.py` → `weather/` con interfaccia `WeatherProvider`
   (metodi: `get_weather(location, year) -> DataFrame`). Provider:
   `PvgisTmyProvider` (default, con cache LRU) e `CsvWeatherProvider` (dati
   portati dal client).
2. `pv_model.py` → `pv/` con `run_pv_model(weather, params) -> Series`
   invariato nella firma; esteso per `arrays[]` (somma dei contributi,
   clipping sull'inverter comune).
3. **Fix del bug latente trovato in analisi**: `get_weather` muta in-place
   l'indice del DataFrame cacheizzato (`weather.py:26`) — pericoloso se
   cambiano `year`/`tz` sulla stessa coppia lat/lon. Si copia prima di
   modificare.
4. Mantenere wrapper con le firme attuali (`get_weather`, `run_pv_model`) →
   `cli.py` e `worker/jobs.py` non si toccano.
5. Test: i 47 esistenti restano verdi + nuovi test provider e golden vectors
   (`tests/golden/`: input fissi → output attesi in JSON, per la parità PHP di
   domani).

## 7. Deploy su Render (il branch finisce lì)

1. Branch `pvlib-service` con `Dockerfile` alla root: `python:3.12-slim`,
   `uv sync --no-dev`, `CMD uvicorn src.service.main:app --host 0.0.0.0
   --port $PORT`.
2. `render.yaml` blueprint: web service free, health check `/health`, Docker
   runtime.
3. Procedura: collegare il repo GitHub a Render, scegliere **branch
   `pvlib-service`** come deploy branch — ogni push su quel branch fa deploy
   automatico.
4. README sul branch con: variabili d'ambiente (`PVGIS_CACHE_SIZE`, `API_KEY`
   opzionale, `BATCH_MAX_SITES`), note su cold start e ore free.

## 8. pv-sim: modalità API opzionale (su `main`)

- `PVLIB_ENDPOINT` in `src/web/config.py`. Se vuoto → provider locale
  (default, invariato). Se impostato → `HttpProvider` che chiama il servizio.
- Benefici modalità API: coerenza runtime + cache PVGIS condivisa. Default
  locale per robustezza (niente dipendenza da rete/Render).

## 9. Verifica (inclusa la fase di test su Render richiesta dall'utente)

**Pre-deploy** (in repo): `uv run pytest` (47 + nuovi), `ruff`, `pyright`,
`docker build` del branch, test locale del servizio con curl.

**Post-deploy** (quando richiesto, contro l'URL Render):
1. `GET /health` → 200; misura del cold start reale.
2. `/v1/weather` per Roma/Milano/Palermo → confronto con i valori noti del
   benchmark (Roma 6 kWp ≈ 7.220 kWh/anno).
3. `/v1/pv/production` con config pv-sim di default → **identicità numerica**
   con i risultati locali di pv-sim (parità).
4. `arrays[]` multi-falda est/ovest → comportamento atteso con TMY
   (asimmetria W/E ≈ 0.75 documentata — vedi enhancement E9).
5. Batch ricerca tetti, weather con serie `15min`, errori (coordinate invalide,
   PVGIS down).
6. Comportamento dopo spin-down: seconda chiamata dopo 20 min → cold start +
   cache persa → re-fetch PVGIS.

## 10. Fasi di lavoro (Task)

Ordine esecuzione: **0 → 1 → 2 → 3 → 4** (fasi A, B, D, poi C in attesa del
deploy Render fatto dall'utente). La fase E (porting PHP) è una richiesta
separata futura.

Verifica per ogni task (AGENTS.md): `uv run pytest`, `uv run ruff check .`,
`uv run ruff format .`, `uv run pyright src/`, poi commit convenzionale.

## Task 0 — Fase 0: versionare il piano nel repo

- Copiare questo file in `docs/plans/2026-12-05-pvlib-core-service.md`.
- Commit `docs: add pvlib-core service plan`.
- **Expected**: file presente in `docs/plans/`, commit visibile in `git log`.

## Task 1 — Fase A: refactor libreria (su `main`)

Obiettivo: `weather.py` e `pv_model.py` diventano package `weather/` e `pv/`
con interfaccia provider, fix del bug indice cacheizzato, supporto `arrays[]`
multi-falda, golden vectors. Firme pubbliche esistenti (`get_weather`,
`run_pv_model`) invariate: `cli.py` e `worker/jobs.py` intatti.

Steps (TDD, in ordine):
1. Leggere `src/engine/weather.py`, `src/engine/pv_model.py`, `src/worker/jobs.py`,
   `src/engine/cli.py`, suite `tests/` esistente (47 test).
2. **Test red**: interfaccia `WeatherProvider` (implementazione locale
   `PvgisTmyProvider` con cache LRU) → implementare finché green.
3. **Test red**: bug indice in-place — seconda chiamata `get_weather` con
   `tz`/`year` diversi sulla stessa lat/lon deve restituire dati corretti
   (oggi corrotti dal mutamento in-place del DataFrame cacheizzato) → fix con
   `.copy()` → green.
4. **Test red**: `pv/model.py` con `arrays[]` (più falde, clipping
   sull'inverter comune) → implementare → green.
5. **Golden vectors**: fixture weather deterministica in `tests/fixtures/`
   (catturata PRIMA del refactor da PVGIS o generata deterministica) →
   snapshot `annual_kwh` + somma serie → `tests/golden/`, uguaglianza
   rigida.
6. Suite completa 47+nuovi verdi, ruff, pyright, format. Commit.

**Expected**: pytest tutti verdi; ruff+pyright puliti; `git diff` non tocca
`cli.py`/`jobs.py` salvo import.

## Task 2 — Fase B: branch `pvlib-service` + adapter API

Obiettivo: branch long-lived con FastAPI adapter che espone la libreria,
autosufficiente (Dockerfile minimale), pronto per Render.

Steps (TDD, in ordine):
1. Creare branch `pvlib-service` da `main`.
2. **Test red**: `src/service/` con FastAPI TestClient — `/health` 200;
   `/v1/weather?lat&lon` → aggregati; `POST /v1/pv/production` con
   `arrays[]` → `annual_kwh`/`monthly_kwh` (+ serie solo a richiesta);
   batch endpoint; errore coordinate invalide 422; meteo non disponibile 502.
   Weather provider mockato nei test (nessuna rete in CI).
3. Implementare adapter → green. OpenAPI automatica; auth `X-API-Key`
   opzionale via env (`API_KEY` vuota = disabilitata).
4. `Dockerfile` (python:3.12-slim + uv, solo engine+service, CMD uvicorn
   `0.0.0.0:$PORT`), `render.yaml` (free web service, health `/health`),
   `README.md` (env vars, deploy da branch, cold start, ore free).
5. `docker build` + smoke test locale (`curl /health`, una produzione).
6. Commit sul branch (ruff/pyright/pytest verdi anche lì).

**Expected**: `docker build` OK; curl locale OK; suite verde sul branch.

## Task 3 — Fase D: modalità API per pv-sim (su `main`)

Obiettivo: `PVLIB_ENDPOINT` opzionale; se impostato, pv-sim ottiene la serie
FV dal servizio invece che dal calcolo locale in-processo.

Ruling previsto (da confermare nel ledger): il seam è la **facciata di
produzione** (un'operazione "serie FV da location+params"). Se `PVLIB_ENDPOINT`
è vuoto → provider locale (weather+pv in processo, default invariato). Se
impostato → `HttpProvider` che chiama `POST /v1/pv/production` con
`output.series=15min` e ritorna la stessa serie. Un solo salto HTTP, massima
coerenza con il servizio.

Steps (TDD):
1. **Test red**: con `PVLIB_ENDPOINT` impostato, il job usa l'HTTP provider
   (chiamata mockata, nessuna rete) → green implementando `HttpProvider`.
2. **Test red**: con `PVLIB_ENDPOINT` vuoto, comportamento identico all'oggi
   (regressione) → green.
3. Config in `src/web/config.py`; errore rete servizio → stato `failed` con
   messaggio user-friendly (stesso pattern del messaggio PVGIS).
4. Suite completa + ruff + pyright. Commit su `main`.

**Expected**: pytest verdi; default invariato; modalità API testata con mock.

## Task 4 — Fase C: deploy Render + test live (bloccato sull'utente)

L'utente collega il repo a Render scegliendo il branch `pvlib-service` e
fornisce l'URL. Poi, su richiesta, eseguire la sezione 9 del piano (health,
cold start, benchmark Roma 6 kWp ≈ 7220 kWh, parità con pv-sim locale,
multi-falda est/ovest, batch, serie 15min, errori, comportamento post
spin-down). Esito: API verificata.

## 11. Chiamate minori (dell'implementatore)

- Auth: semplice `X-API-Key` opzionale via env.
- Batch con tetto configurabile (`BATCH_MAX_SITES`) per non martellare PVGIS.
- Nomi endpoint e versioning (`/v1/`) come da tabella.

## Riferimenti

- Analisi esistente: uso pvlib confinato a `src/engine/weather.py` +
  `src/engine/pv_model.py` (~100 righe di colla pvlib); interfaccia naturale
  `PVSystemParams` → serie kW 15-min.
- `docs/handoffs/2026-08-05-test-session-1.md`: benchmark e enhancement E9
  (asimmetria est/ovest TMY, PM/AM DNI = 0.79).
- `docs/adr/0002-pvgis.md`: scelta fonte dati meteo.
- Vincoli Render free aggiornati al 2026-12: 512 MB / 0.1 CPU, spin-down 15
  min, cold start ~1 min, 750 ore/mese, filesystem effimero.
