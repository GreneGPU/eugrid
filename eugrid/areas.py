"""Countries, bidding zones and their EIC codes.

Users pass a country ("DK") or a bidding zone ("DK1"). A country is one national
total for demand and generation, and a set of zones for prices, flows and outages.
"""

from dataclasses import dataclass

from .errors import UnknownArea

ZONES: dict[str, str] = {
    "AL": "10YAL-KESH-----5", "AT": "10YAT-APG------L", "BA": "10YBA-JPCC-----D",
    "BE": "10YBE----------2", "BG": "10YCA-BULGARIA-R", "CH": "10YCH-SWISSGRIDZ",
    "CY": "10YCY-1001A0003J", "CZ": "10YCZ-CEPS-----N", "DE-LU": "10Y1001A1001A82H",
    "DK1": "10YDK-1--------W", "DK2": "10YDK-2--------M", "EE": "10Y1001A1001A39I",
    "ES": "10YES-REE------0", "FI": "10YFI-1--------U", "FR": "10YFR-RTE------C",
    "GB": "10YGB----------A", "GR": "10YGR-HTSO-----Y", "HR": "10YHR-HEP------M",
    "HU": "10YHU-MAVIR----U", "IE-SEM": "10Y1001A1001A59C", "IT-NORTH": "10Y1001A1001A73I",
    "IT-CNORTH": "10Y1001A1001A70O", "IT-CSOUTH": "10Y1001A1001A71M",
    "IT-SOUTH": "10Y1001A1001A788", "IT-CALABRIA": "10Y1001C--00096J",
    "IT-SICILY": "10Y1001A1001A75E", "IT-SARDINIA": "10Y1001A1001A74G",
    "LT": "10YLT-1001A0008Q", "LV": "10YLV-1001A00074", "MD": "10Y1001A1001A990",
    "ME": "10YCS-CG-TSO---S", "MK": "10YMK-MEPSO----8", "MT": "10Y1001A1001A93C",
    "NL": "10YNL----------L", "NO1": "10YNO-1--------2", "NO2": "10YNO-2--------T",
    "NO3": "10YNO-3--------J", "NO4": "10YNO-4--------9", "NO5": "10Y1001A1001A48H",
    "PL": "10YPL-AREA-----S", "PT": "10YPT-REN------W", "RO": "10YRO-TEL------P",
    "RS": "10YCS-SERBIATSOV", "SE1": "10Y1001A1001A44P", "SE2": "10Y1001A1001A45N",
    "SE3": "10Y1001A1001A46L", "SE4": "10Y1001A1001A47J", "SI": "10YSI-ELES-----O",
    "SK": "10YSK-SEPS-----K", "UA": "10Y1001C--00003F", "XK": "10Y1001C--00100H",
}

# EIC codes that only appear in upstream answers, mapped to the name we report.
EXTRA_EIC = {
    "10YDE-VE-------2": "DE-50HERTZ", "10YDE-RWENET---I": "DE-AMPRION",
    "10YDE-EON------1": "DE-TENNET", "10YDE-ENBW-----N": "DE-TRANSNETBW",
    "10Y1001A1001A83F": "DE", "10Y1001A1001A65H": "DK", "10YNO-0--------C": "NO",
    "10YSE-1--------K": "SE", "10YIT-GRTN-----B": "IT", "10YLU-CEGEDEL-NQ": "LU",
}
GERMAN_TSOS = [k for k, v in EXTRA_EIC.items() if v.startswith("DE-")]


@dataclass(frozen=True)
class Country:
    code: str
    name: str
    eic: str  # code used for national totals
    zones: tuple[str, ...]
    eu: bool
    note: str = ""


def _c(code, name, eu, zones=None, eic=None, note=""):
    zones = tuple(zones or (code,))
    return Country(code, name, eic or ZONES[zones[0]], zones, eu, note)


COUNTRIES: dict[str, Country] = {
    c.code: c
    for c in [
        _c("AT", "Austria", True), _c("BE", "Belgium", True), _c("BG", "Bulgaria", True),
        _c("HR", "Croatia", True), _c("CY", "Cyprus", True), _c("CZ", "Czechia", True),
        _c("DK", "Denmark", True, ["DK1", "DK2"], "10Y1001A1001A65H"),
        _c("EE", "Estonia", True), _c("FI", "Finland", True), _c("FR", "France", True),
        _c("DE", "Germany", True, ["DE-LU"], "10Y1001A1001A83F",
           "Prices are for the shared Germany-Luxembourg zone."),
        _c("GR", "Greece", True), _c("HU", "Hungary", True),
        _c("IE", "Ireland", True, ["IE-SEM"],
           note="All-island market zone, so figures include Northern Ireland."),
        _c("IT", "Italy", True, ["IT-NORTH", "IT-CNORTH", "IT-CSOUTH", "IT-SOUTH", "IT-CALABRIA",
                                 "IT-SICILY", "IT-SARDINIA"], "10YIT-GRTN-----B"),
        _c("LV", "Latvia", True), _c("LT", "Lithuania", True),
        _c("LU", "Luxembourg", True, ["DE-LU"], "10YLU-CEGEDEL-NQ",
           "Prices are for the shared Germany-Luxembourg zone."),
        _c("MT", "Malta", True), _c("NL", "Netherlands", True), _c("PL", "Poland", True),
        _c("PT", "Portugal", True), _c("RO", "Romania", True), _c("SK", "Slovakia", True),
        _c("SI", "Slovenia", True), _c("ES", "Spain", True),
        _c("SE", "Sweden", True, ["SE1", "SE2", "SE3", "SE4"], "10YSE-1--------K"),
        _c("AL", "Albania", False), _c("BA", "Bosnia and Herzegovina", False),
        _c("GB", "Great Britain", False), _c("XK", "Kosovo", False), _c("MD", "Moldova", False),
        _c("ME", "Montenegro", False), _c("MK", "North Macedonia", False),
        _c("NO", "Norway", False, ["NO1", "NO2", "NO3", "NO4", "NO5"], "10YNO-0--------C"),
        _c("RS", "Serbia", False), _c("CH", "Switzerland", False), _c("UA", "Ukraine", False),
    ]
}
ALIASES = {"EL": "GR", "UK": "GB", "DE_LU": "DE-LU", "DELU": "DE-LU", "SEM": "IE-SEM"}
EIC_TO_NAME = {**{v: k for k, v in ZONES.items()}, **EXTRA_EIC}

# Borders between zones, each listed once.
_BORDERS = """
AT:CH,CZ,DE-LU,HU,IT-NORTH,SI  BE:DE-LU,FR,GB,NL  BA:HR,ME,RS  BG:GR,MK,RO,RS
CH:DE-LU,FR,IT-NORTH  CZ:DE-LU,PL,SK  DE-LU:DK1,DK2,FR,NL,NO2,PL,SE4
DK1:DK2,GB,NL,NO2,SE3  DK2:SE4  EE:FI,LV  ES:FR,PT  FI:NO4,SE1,SE3  FR:GB,IT-NORTH
GB:IE-SEM,NL,NO2  GR:AL,IT-SOUTH,MK  HR:HU,RS,SI  HU:RO,RS,SI,SK,UA  IT-NORTH:IT-CNORTH,SI
IT-CNORTH:IT-CSOUTH  IT-CSOUTH:IT-SARDINIA,IT-SOUTH,ME  IT-SOUTH:IT-CALABRIA
IT-CALABRIA:IT-SICILY  IT-SICILY:MT  LT:LV,PL,SE4  ME:AL,RS,XK  MK:RS,XK  NL:NO2
NO1:NO2,NO3,NO5,SE3  NO2:NO5  NO3:NO4,NO5,SE2  NO4:SE1,SE2  PL:SE4,SK,UA  RO:MD,RS,UA
RS:XK  AL:XK  MD:UA  SE1:SE2  SE2:SE3  SE3:SE4  SK:UA
"""
NEIGHBOURS: dict[str, set[str]] = {z: set() for z in ZONES}
for _item in _BORDERS.split():
    _a, _bs = _item.split(":")
    for _b in _bs.split(","):
        NEIGHBOURS[_a].add(_b)
        NEIGHBOURS[_b].add(_a)


@dataclass(frozen=True)
class Area:
    code: str
    eic: str
    zones: tuple[str, ...]
    is_country: bool


def resolve(text: str) -> Area:
    code = text.strip().upper()
    code = ALIASES.get(code, code)
    if code in COUNTRIES:
        c = COUNTRIES[code]
        return Area(code, c.eic, c.zones, True)
    if code in ZONES:
        return Area(code, ZONES[code], (code,), False)
    raise UnknownArea(text)
