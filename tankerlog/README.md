# tankerlog

Logs which tankers call at oil terminals in Denmark, western and southern Sweden, Germany's Baltic
coast and Finland, which port they came from and where they went next. It also finds the same ships
in free satellite photos.

It lives beside the `eugrid` API and does not depend on it.

```
pip install .
tankerlog update data                      # fetch what is new; the first run reads 35 days (20 GB)
tankerlog export data Denmark > dk.csv     # one country, one terminal, or several of either
tankerlog export data Kalundborg Rostock > two.csv
```

`data/` then holds `all.csv` and a ready-made file for each country (`countries/denmark.csv`) and
terminal (`terminals/kalundborg.csv`).

**Automatic updates:** the `tanker log` workflow runs `update` every morning and saves the folder on
the branch `tanker-data`. GitHub only starts scheduled workflows from the default branch.

Satellite photos:

```
pip install '.[photos]'
tankerlog ingest 2026-12-01 2026-12-26     # about 600 MB downloaded per day
tankerlog photos 32UPG 2026-12             # tile 32UPG covers Kalundborg and the Great Belt
tankerlog identify S2A_32UPG_20261204_1_L2A 55.6848 10.9612
```

## Facts and guesses

| Column | What it is |
| --- | --- |
| `arrival`, `departure` | First and last time the ship lay still at the terminal's quays, from its tracker. UTC. |
| `came_from`, `went_to` | See the matching `_kind` column. Waiting at anchor is skipped. |
| `..._kind` = `port` | The ship was seen moored there. |
| `..._kind` = `declared` | The ship's agent reported it to the Finnish authorities. |
| `..._kind` = `left_coverage` | The signal was lost for over 6 hours; the name is only the water where it was lost. |
| `..._kind` = `last_seen` | The data starts or ends there. |
| `reported_destination` | Typed in by the crew. Can be old or wrong. |
| `draught_arrival`, `draught_departure` | How deep the ship sat, also typed in by the crew. |
| `cargo_declared` | Finland only: loaded or unloaded, as reported by the agent. |
| `cargo_guess` | **A guess** from the change in draught. The cargo itself is not in the data. |
| `earlier_visits` | Earlier visits by the same ship to the same terminal in this log, matched on its permanent IMO number. |

## Limits

- Trackers cover Danish waters and some way around them. Swedish and German terminals are at the edge,
  where ships can go unheard for hours, so short visits may be missing. Elbe ports, Norway, the
  Swedish east coast and the rest of Europe need another source.
- Gothenburg includes many small tankers that refuel other ships.
- Finland covers all tanker calls, chemicals and gas included, at every port.
- A ship that switches its tracker off, or is not registered as a tanker, is missing.
- Terminal areas are drawn by hand in `places.py`. Some quays there also serve other cargo.
- Data appears about three days late.
- Photos show a ship only in clear daylight. Length and width are measured in open water, not at a
  quay, where ship and quay run together at 10 metres per pixel.
- `identify` ranks known ships by size and colour. It is a shortlist, not proof.
  In a test on 41 sightings of 14 tankers, against about 94 known tankers, the right ship came first
  12 times and was in the top five 31 times.

## Sources

- Ship positions: Danish Maritime Authority, <http://aisdata.ais.dk>. Its
  [policy](https://dma.dk/safety-at-sea/navigational-information/ais-data/ais-data-management-policy-)
  forbids combining the data in ways that identify people. Keep this to ships and companies' cargo.
- Finnish port calls: Fintraffic / digitraffic.fi, license CC 4.0 BY. Rows are selected and reworded.
- Photos: Copernicus Sentinel-2, from
  [Sentinel-2 Cloud-Optimized GeoTIFFs](https://registry.opendata.aws/sentinel-2-l2a-cogs/).
- Terminals: ports with most liquid bulk in the
  [Danish port atlas](https://www.trm.dk/media/m1fmf1gi/havneatlas.pdf).
