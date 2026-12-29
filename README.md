# eugrid

One simple API for European electricity grid data. Same parameters, same JSON (or CSV) and same
units for every country: all 27 EU members plus Norway, Switzerland, Great Britain, Ukraine,
Moldova and the Western Balkans.

```
GET /v1/generation?area=DK1&start=2026-12-27&end=2026-12-28
```

```json
{
  "meta": {"dataset": "generation", "area": "DK1", "unit": "MW", "source": {"id": "energinet"}},
  "data": [
    {"start": "2026-12-27T00:00:00Z", "end": "2026-12-27T01:00:00Z", "area": "DK1",
     "type": "wind_offshore", "direction": "generation", "value": 1418.148}
  ]
}
```

(Values are illustrative and `meta` is shortened.)

## Run it

```
pip install .
eugrid        # http://127.0.0.1:8000, docs at /docs
```

or `docker build -t eugrid . && docker run -p 8000:8000 eugrid`.

No token is needed to start. A free ENTSO-E token (set `ENTSOE_TOKEN`) adds reservoirs outside
Norway, outages for every country, demand and generation per bidding zone, and faster answers.

**Getting an ENTSO-E token (free):** register at <https://transparency.entsoe.eu>, email
`transparency@entsoe.eu` from that address with the subject "Restful API access", and generate the
token under My Account once they reply. Callers can also send their own token in an
`X-ENTSOE-Token` header.

## Endpoints

| Endpoint | What you get | Unit |
| --- | --- | --- |
| `/v1/demand` | Total load | MW |
| `/v1/generation` | Generation by type; `direction` is `consumption` for pumping and charging | MW |
| `/v1/capacity` | Installed capacity by type, per year | MW |
| `/v1/prices` | Day-ahead prices per bidding zone | EUR/MWh |
| `/v1/flows` | Physical cross-border flows; positive means `from` -> `to` | MW |
| `/v1/reservoirs` | Energy stored in hydro reservoirs, weekly | MWh |
| `/v1/outages` | Power plant and grid outages; `value` is the capacity lost | MW |
| `/v1/areas` | Valid country and zone codes | |
| `/v1/coverage` | What works for each country right now | |

Data endpoints take `area` (a country such as `DK` or a zone such as `DK1`), `start`, `end`
(at most 366 days), `format=json|csv` and `source`. Times are UTC; `start` is inclusive, `end` is
exclusive. `/v1/outages` also takes `kind`.

```python
import pandas as pd
pd.read_csv("http://127.0.0.1:8000/v1/prices?area=DK&format=csv")
```

## Sources

| Source | Covers | Token |
| --- | --- | --- |
| [ENTSO-E Transparency Platform](https://transparency.entsoe.eu) | Every dataset, all countries, as far as each reports | Free token |
| [Energy-Charts](https://www.energy-charts.info) | Demand, generation, capacity, prices and flows for most countries; about 2 requests a minute | No token |
| [Elexon](https://bmrs.elexon.co.uk) | Great Britain: demand | No token |
| [Energinet](https://www.energidataservice.dk) | Denmark: demand, generation, prices, flows | No token |
| [NVE](https://www.nve.no) | Norway: reservoirs, with fill level | No token |
| [Nord Pool UMM](https://umm.nordpoolgroup.com) | Outages, mostly northern and western Europe | No token |

ENTSO-E is used first when there is a token, because its definitions are the same everywhere. If it
fails or has nothing, the next source is tried. Definitions differ between sources, so
set `source` when you need a consistent series.

## Limits worth knowing

- **Power cuts at customers are not covered.** `/v1/outages` lists plants and lines that are
  unavailable. We have not found an EU-wide feed of customer interruptions; they are published, if
  at all, by individual distribution companies. ENTSO-E's yearly
  [incident reports](https://eepublicdownloads.entsoe.eu/clean-documents/SOC%20documents/Incident_Classification_Scale/2024/2024_Incident_Classification_Scale_annual_report.pdf)
  describe major events, as PDF.
- **Without a token, answers can be slow and a day behind.** Energy-Charts delays or refuses calls
  beyond its limit, and its data for many countries runs about a day late. `meta.warnings` says
  where the data stops. Repeated queries are answered from the cache.
- **The code is open; the data has its own terms.** Only part of ENTSO-E's data is free to
  republish, and many price zones and Nord Pool messages are restricted. Running this for yourself is a
  different matter from offering a public service. Each answer carries its source's
  terms, and its licence where the source states one.
- Energy-Charts gives flows per country, not per zone.
- Without a token there is no demand, generation, capacity or flow data for Malta and Albania, and
  no prices for those two, Cyprus, Great Britain, Ukraine, Moldova, Bosnia, Kosovo or North
  Macedonia. Demand and generation for Ukraine and Montenegro had no recent data when tested.
- ENTSO-E support is tested against hand-written sample documents, not yet with a live token.
- ENTSO-E gives reservoir energy only, so `capacity` and `fill_percent` are empty for it.
- Data is fetched on request and cached in memory for minutes. Nothing is stored.

## Tanker log

[`tankerlog/`](tankerlog/README.md) is a separate tool in this repository: it logs tankers at oil
terminals in Denmark, Sweden, Germany and Finland, updates itself daily, and exports CSV by country
or terminal.

## Company jets

[`jetlog/`](jetlog/README.md) is a separate tool too: it tests whether company jets give away mergers.

## Develop

```
pip install -e '.[dev]'
pytest            # offline
pytest -m live    # calls the real sources; set ENTSOE_TOKEN to include ENTSO-E
```

To add a source, write a module in `eugrid/sources/` with `INFO`, `covers()` and `fetch()`, and add
it to `SOURCES` in `eugrid/service.py`.

Area codes and ENTSO-E query parameters were checked against
[entsoe-py](https://github.com/EnergieID/entsoe-py) (MIT).
