# jetlog

Tests whether a company's own jet gives away a merger: did the buyer's jet go to the target's home city
in the 60 days before the announcement, more than it normally does? It follows planes registered to
companies, not people.

It lives beside the `eugrid` API and does not depend on it.

```
pip install '.[jets]'
python -m jetlog.mergers tracks results    # first run reads about 1,200 days of flights; allow several hours
```

## Result, December 2026

20 US mergers, picked before looking at any flight. 17 can be tested. In the other three no jet of the
buyer's own was seen flying in one of the two periods.

| | Last 60 days | Normal |
| --- | --- | --- |
| **Planned test:** visits to the target's city | 28 | 23.3 |
| Same jets, the other cities on the list | 374 | 390.1 |
| **Follow-up:** deals with at least one visit | 15 of 17 | 10.3 |
| Same jets, the other cities on the list | 115 of 272 | 116.2 |

- **The planned test found no clear signal.** 28 visits against 23.3 can easily be chance (p = 0.19).
- **The follow-up looks better but is not proof.** Chance alone would rarely give 15 of 17 (p = 0.002),
  but this question was thought of after seeing the data. It needs new mergers to confirm it.
- **A visit alone says little.** The same jets also visited 42% of the unrelated cities in those 60 days.

"Normal" is the same jets 61 to 300 days before the announcement, scaled to 60 days.
[`results/deals.csv`](results/deals.csv) has every deal, [`results/visits.csv`](results/visits.csv)
every visit.

## How it decides

- **Visit:** on the ground or below about 3,000 feet within 50 km of the target's head office. Days in a
  row count once. The plane's owner is checked against the registry name stored with that day's flight; a
  blank name is accepted.
- **Deals:** signed, $2bn or more, head offices 250 km+ apart, buyer has jets in its own name.

## Limits

- Most large companies hide jets behind trusts and leasing firms or charter them. None of that is seen.
- Big cities are visited for many reasons, and a visit does not show who was on board.
- Some deals were in the news days before the announcement, so a late visit is not always early warning.
- The mergers were listed from general knowledge, not drawn from a complete database.
- Seven days are missing: four were never published and three files are damaged.

## Sources

Flights: [adsb.lol](https://www.adsb.lol/docs/open-data/historical/), ODbL 1.0, daily since 12 March
2023. `results/visits.csv` is derived from it, so it is ODbL too. Owners to search for:
[tar1090-db](https://github.com/wiedehopf/tar1090-db).
