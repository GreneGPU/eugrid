"""Tanker calls at every Finnish port, from Fintraffic's official port call service.

These are declared by the ships' agents, so the previous and next port and whether the ship loads
or unloads are reported facts, not guesses. No key is needed.
Source: Fintraffic / digitraffic.fi, license CC 4.0 BY
"""

from datetime import datetime, timedelta

import httpx

URL = "https://meri.digitraffic.fi/api/port-call/v1/"
TANKERS = {80, 81, 82, 83, 96}
ANCHORAGE = "FIANK"  # used for ships that only wait at anchor; not a port
MAX_DAYS = 3  # the service refuses answers with over 1000 port calls


def stamp(text):
    return int(datetime.fromisoformat(text).timestamp()) if text else None


def port_names(client):
    ports = client.get("ports").raise_for_status().json()["ssnLocations"]["features"]
    names = {p["locode"]: p["properties"] for p in ports}
    return {
        code: (p["locationName"].split(" (")[0].strip(), p["country"]) for code, p in names.items()
    }


def cargo(call):
    unloads, loads = call["discharge"] in (1, 2), not call["notLoading"]
    if unloads and loads:
        return "unloaded and loaded"
    return "unloaded" if unloads else "loaded" if loads else "no cargo handled"


def visit(call, names):
    """One port call as a log row, or None when the ship is no tanker or has not arrived."""
    areas = call["portAreaDetails"]
    arrivals = [stamp(a["ata"]) for a in areas if a.get("ata")]
    if call["vesselTypeCode"] not in TANKERS or call["portToVisit"] == ANCHORAGE or not arrivals:
        return None
    left = [stamp(a.get("atd")) for a in areas]

    def port(code):
        name, country = names.get(code, (code, None))
        return (f"{name}, {country}" if country and country != "Finland" else name) or None

    draughts = [(a.get("arrivalDraught") or None, a.get("departureDraught") or None) for a in areas]
    gone = all(left)
    return {
        "country": "Finland",
        "terminal": names.get(call["portToVisit"], (call["portToVisit"],))[0],
        "imo": call["imoLloyds"] or None,
        "mmsi": call["mmsi"] or None,
        "name": (call["vesselName"] or "").strip().upper(),
        "arrival": min(arrivals),
        "departure": max(left) if gone else None,
        "came_from": port(call["prevPort"]),
        "came_from_kind": "declared",
        "went_to": port(call["nextPort"]) if gone else None,
        "went_to_kind": "declared" if gone else "still_there",
        "draught_arrival": draughts[0][0],
        "draught_departure": draughts[-1][1],
        "cargo_declared": cargo(call),
        "source": "Fintraffic / digitraffic.fi, CC BY 4.0",
    }


def visits(start, end):
    """Tanker calls that arrived from `start` up to, but not including, `end` (dates)."""
    found = {}
    with httpx.Client(base_url=URL, timeout=60) as client:
        names = port_names(client)
        while start < end:
            stop = min(start + timedelta(MAX_DAYS), end)
            params = {"ataFrom": f"{start}T00:00:00Z", "ataTo": f"{stop}T00:00:00Z"}
            answer = client.get("port-calls", params=params).raise_for_status().json()
            for call in answer["portCalls"]:
                if row := visit(call, names):
                    found[call["portCallId"]] = row
            start = stop
    return sorted(found.values(), key=lambda v: v["arrival"])
