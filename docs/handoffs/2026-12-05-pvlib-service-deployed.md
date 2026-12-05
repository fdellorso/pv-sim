# Handoff — pvlib-service: estrazione, deploy Render e verifica live — 2026-12-05

## Stato

Piano `docs/plans/2026-12-05-pvlib-core-service.md` **completato al 100%**
(Tasks 0-4). La parte pvlib di PV-Sim è ora una libreria condivisa su `main`
+ un servizio API autonomo sul branch `pvlib-service`, **deployato e
verificato su Render free**: <https://pvlib-api.onrender.com>.

## Cosa c'è

- **`main`** (libreria): `src/engine/weather/` (protocollo `WeatherProvider`,
  `PvgisTmyProvider` LRU, fix mutazione in-place del cache), `src/engine/pv/`
  (`run_pv_arrays` multi-falda, `PVModelOptions` — temperatura/AOI/spectral/
  `gamma_pdc`/racking/module_type, aggregazioni `annual_kwh`/`monthly_kwh`,
  golden vectors in `tests/golden/` per la parità del porting PHP,
  `HttpPvSource` per la modalità `PVLIB_ENDPOINT`), docs aggiornati.
  77 test.
- **`pvlib-service`** (deploy, long-lived come `desktop`, sincronizzato DA
  `main`): `src/service/` FastAPI — `/health`, `/v1/weather`,
  `/v1/pv/production`, `/v1/pv/production:batch` — + `Dockerfile.service`,
  `render.yaml`, `README.service.md`. 102 test.
- **Config review**: `agents.review` pinnato a `opencode-go/gpt-6-luna` in
  `opencode.json` + sezione `## Review` in `AGENTS.md` (replica del setup di
  geomaproofL). I review (2: uno con modello di sessione, uno con gpt-6-luna)
  hanno prodotto 4 Important, tutti fixati; i 7 minor sono tutti chiusi.

## Verifica live su Render (Task 4, 10/10)

| Test | Esito |
|---|---|
| Build/deploy da branch | ✅ commit `c651070`, `Dockerfile.service` |
| `/health` | ✅ 200 (0.2s caldo); health check `/health` attivo in dashboard |
| Meteo Roma/Milano/Palermo | ✅ 1630/1502/1737 kWh/m², `n_points 35037`, gerarchia corretta |
| **Parità numerica vs locale** | ✅ `annual_kwh 8486.164792896889` **byte-identico** (mensili compresi), verificato 3 volte |
| Multi-falda est/ovest | ✅ W/E = 0.73 (asimmetria TMY, §E9), additività esatta |
| Serie | ✅ 15min 35037 punti/407 KB · hourly 8760 |
| Batch opzione A | ✅ results parziali + `errors[{site_index, code}]`, sempre 200 |
| Errori | ✅ tutti `application/problem+json` (422/401/400/502) |
| pv-sim `HttpPvSource` vs live | ✅ `index equal` (DST +02:00 estate) + valori a 1e-12 |
| Auth `X-API-Key` | ✅ 401 senza/sbagliata, 200 con key; `/health` aperto |
| Cold start post spin-down | ✅ **47.3s** wake, re-fetch PVGIS con dati identici, poi 0.24s caldo |

## Contratto API (sintesi)

- `GET /health` — sempre aperto (Render).
- `GET /v1/weather?lat&lon&tz&year&resolution` — aggregati GHI kWh/m² + serie opzionale.
- `POST /v1/pv/production` — `location` + `arrays[]` (max 20/sito) +
  `inverter_power_kw` (default = DC totale) + `system_losses_pct` +
  `models` (default = legacy pv-sim) + `output.series` (`15min`|`hourly`).
- `POST /v1/pv/production:batch` — max `BATCH_MAX_SITES` (10) siti e
  `BATCH_ARRAY_BUDGET` (50) arrays cumulati; successi in `results`, falliti
  in `errors` con `site_index`; PVGIS giù → short-circuit (1 fetch).
- Auth opzionale `X-API-Key` (impostata su Render); errori uniformi
  problem+json con `code`; config validata all'avvio (boot fail-fast).

## Decisioni che contano (rulings)

- Limite array sul **bordo del servizio** (schema/budget), non in engine —
  la libreria resta flessibile per i chiamanti locali.
- Input meteo dal client (`weather` esplicita / `CsvWeatherProvider`)
  **differito**: tutti i consumatori noti partono da coordinate.
- pv-sim: default **libreria locale**, `PVLIB_ENDPOINT` = modalità opzionale
  (coerenza + cache condivisa). Un solo salto HTTP con serie 15min.
- Branch `pvlib-service` **non si mergea**: deploy long-lived, disciplina
  identica a `desktop` (fix su `main` → merge nel branch).
- Immagine servizio con dipendenze lockate complete (~1.4 GB): zero drift da
  `uv.lock`; ottimizzazione possibile in futuro.

## Minor residui

**Nessuno** — tutti i 7 minor dei review sono stati chiusi in sessione
(batch parziale, `PVGIS_CACHE_SIZE`, problem+json, `hmac.compare_digest`,
`docs/architecture.md`, validazione env, fixture autouse).

## Prossima sessione

1. **Fase E (richiesta separata)**: porting PHP/Laravel del dominio — la
   validazione usa i golden vector di `tests/golden/` + la parità via API
   live (entrambi già verificati come funzionanti).
2. Quando l'app Laravel consumerà l'API: niente contratto instabile — forma
   errori, batch parziale e limiti sono già stabili e documentati in
   `README.service.md`.
3. Ottimizzazioni opzionali: immagine slim (dep group `service`), keep-alive
   `/health` se la latenza del cold start (47s) dovesse disturbare i client.

## Comandi di verifica

```bash
uv run pytest            # 102 (branch) / 77 (main)
uv run ruff check . && uv run pyright src/
curl -H "X-API-Key: <key>" https://pvlib-api.onrender.com/v1/weather?lat=41.9&lon=12.5&tz=Europe/Rome
git log --oneline -5     # main vs pvlib-service
```
