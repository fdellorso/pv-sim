# pvlib-service

API HTTP generica che espone il motore FV di PV-Sim (pvlib) — pensata per
essere ospitata sul **piano free di Render** (`render.com`) e consumata da
client esterni (es. la webapp Laravel del porting PHP, la ricerca tetti).

Questo file vive sul **branch `pvlib-service`**: la parte autosufficiente
(adapter + Docker + deploy). La libreria di calcolo vive su `main` e arriva
qui via merge regolare (stessa disciplina del branch `desktop`: nessun doppio
sviluppo, i fix comuni si fanno su `main`).

## Endpoints

| Metodo | Path | Scopo |
|---|---|---|
| `GET` | `/health` | Liveness (health check di Render) |
| `GET` | `/v1/weather` | TMY per `lat`/`lon`/`tz`/`year`: aggregati GHI (kWh/m²) annuo e mensili, temperatura media; serie oraria/15-min con `resolution=hourly\|15min` |
| `POST` | `/v1/pv/production` | Produzione FV: `location` + `arrays[]` (tilt/azimuth/power per falda), inverter, perdite, modelli pvlib; aggregati di default, serie con `output.series` |
| `POST` | `/v1/pv/production:batch` | Stesso payload per più siti (ricerca tetti); solo aggregati |

Documentazione OpenAPI interattiva: `GET /docs`.

### Esempio

```bash
curl -X POST "$BASE_URL/v1/pv/production" \
  -H 'Content-Type: application/json' \
  -d '{
    "location": {"lat": 41.9, "lon": 12.5, "tz": "Europe/Rome"},
    "arrays": [{"tilt": 30, "azimuth": 180, "power_kw": 6.0}],
    "inverter_power_kw": 6.0,
    "system_losses_pct": 14.0,
    "output": {"series": null}
  }'
```

Risposta: `annual_kwh`, `monthly_kwh[12]`, `specific_yield_kwh_per_kwp`,
`installed_kw`, `inverter_power_kw`, `series` (opzionale). Con
`"series": "15min"` o `"hourly"` viene restituita la potenza istantanea (kW).

Errori: `422` validazione, `401` API key errata, `400` `invalid_model` /
`too_many_sites`, `502` `pvgis_unavailable` (PVGIS raggiungibile — riprovare).

## Variabili d'ambiente

| Variabile | Default | Scopo |
|---|---|---|
| `PORT` | iniettato da Render | Porta HTTP (l'immagine usa `${PORT:-8000}`) |
| `API_KEY` | vuota (auth disabilitata) | Se impostata, richiede l'header `X-API-Key` |
| `BATCH_MAX_SITES` | `10` | Limite siti per chiamata batch |
| `BATCH_ARRAY_BUDGET` | `50` | Budget cumulativo di `arrays` per chiamata batch |
| `PVGIS_CACHE_SIZE` | `32` | Siti in cache nella cache LRU PVGIS (in RAM) |

Tutti i valori numerici sono validati **all'avvio**: un valore non valido
fa fallire il boot con un messaggio chiaro (invece di 500 per richiesta).

Limiti di lavoro (per proteggere l'istanza free 512 MB): massimo **20
`arrays` per sito** (`422` oltre) e budget cumulativo batch
`400 too_many_arrays` oltre `BATCH_ARRAY_BUDGET`.

### Errori

Tutti gli errori rispondono in stile RFC-7807 con
`Content-Type: application/problem+json` e corpo
`{"type", "title", "status", "code", "detail"}`:

| Status | `code` |
|---|---|
| 422 | `validation_error` (campi/tz/limiti non validi) |
| 401 | `unauthorized` (API key mancante/sbagliata) |
| 400 | `invalid_model`, `too_many_sites`, `too_many_arrays` |
| 502 | `pvgis_unavailable` |

### Batch parziale

`POST /v1/pv/production:batch` restituisce **sempre 200** se la richiesta è
valida a livello di schema: i siti riusciti sono in `results`, quelli falliti
in `errors` (`{site_index, code, message}`) — un candidato fuori copertura o
con modello invalido non fa fallire l'intero batch. Se PVGIS è irraggiungibile
il batch si interrompe al primo fallimento: un solo tentativo di fetch, tutti
i siti restanti in `errors` come `pvgis_unavailable`.

Stato: **nessun disco persistente** (Render free non ne ha). La cache PVGIS
è in RAM (LRU 32 siti per processo): si svuota a ogni restart/spin-down, è
un comportamento previsto.

## Deploy su Render

1. Push del branch `pvlib-service` sul remote GitHub.
2. Render → **New → Web Service** → collega il repo → runtime **Docker**,
   render.yaml già pronto (`Dockerfile.service`, health `/health`, plan free).
   (In alternativa importa il blueprint `render.yaml`.)
3. Deploy branch: `pvlib-service`. Ogni push su quel branch rideploya
   automaticamente (`autoDeploy: true`).
4. L'URL pubblico è tipo `https://pvlib-service-xxxx.onrender.com`.

## Limiti del piano free (2026-12)

- **512 MB RAM / 0.1 CPU** — l'engine ci sta (pvlib+pandas+numpy ≈ 200 MB);
  il ModelChain è sub-secondo sulle ~35k serie 15-min.
- **Spin-down** dopo 15 min senza traffico in ingresso → **cold start ~1 min**
  alla richiesta successiva. Se serve latenza bassa continua: ping
  periodico su `/health` (es. UptimeRobot, gratuito) — attenzione: tiene
  sveglio il servizio e consuma le **750 ore/mese** del workspace.
- **750 ore free/mese** condivise tra tutti i servizi free; filesystem
  effimero (ogni redeploy perde lo stato locale, qui non c'è stato).
- `POST /v1/pv/production` con `output.series = "15min"` restituisce ~35k
  float (~500 KB JSON): usare gli aggregati dove basta.

## Sviluppo locale

```bash
uv run uvicorn src.service.main:app --port 8000   # API locale
uv run pytest tests/service -q                    # test API
docker build -f Dockerfile.service -t pvlib-service .
docker run -p 8000:8000 pvlib-service
curl -s localhost:8000/health
```
