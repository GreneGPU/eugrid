from dataclasses import dataclass, field
from datetime import UTC, datetime

DATASETS = {
    "demand": {"unit": "MW", "title": "Electricity demand (total load)"},
    "generation": {"unit": "MW", "title": "Generation by type"},
    "capacity": {"unit": "MW", "title": "Installed capacity by type"},
    "prices": {"unit": "EUR/MWh", "title": "Day-ahead prices"},
    "flows": {"unit": "MW", "title": "Physical cross-border flows"},
    "reservoirs": {"unit": "MWh", "title": "Hydro reservoir storage"},
    "outages": {"unit": "MW", "title": "Power plant and grid outages"},
}

# ENTSO-E production types B01..B20, also used (as 1..19, 100) by Nord Pool.
FUELS = {
    1: "biomass", 2: "lignite", 3: "coal_gas", 4: "gas", 5: "hard_coal", 6: "oil", 7: "oil_shale",
    8: "peat", 9: "geothermal", 10: "hydro_pumped_storage", 11: "hydro_run_of_river",
    12: "hydro_reservoir", 13: "marine", 14: "nuclear", 15: "other_renewable", 16: "solar",
    17: "waste", 18: "wind_offshore", 19: "wind_onshore", 20: "other", 25: "battery", 100: "other",
}


@dataclass(frozen=True)
class SourceInfo:
    id: str
    name: str
    url: str
    terms: str
    attribution: str


@dataclass
class Result:
    rows: list[dict]
    warnings: list[str] = field(default_factory=list)
    licence: str | None = None  # as stated by the source for this very answer


def iso(dt: datetime) -> str:
    return dt.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_utc(text: str) -> datetime:
    """Parse upstream timestamps; naive ones are UTC. Trims 7-digit fractions."""
    text = text.strip()
    if "." in text:
        head, frac = text.split(".", 1)
        tail = frac.lstrip("0123456789")
        text = head + tail
    dt = datetime.fromisoformat(text)
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)
