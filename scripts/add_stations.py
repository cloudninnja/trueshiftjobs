#!/usr/bin/env python3
"""Adds the nearest Tube, DLR, Overground or Elizabeth line station to jobs that give a full postcode.

Runs in the site build, before build_pages.py. Station positions come from the
TfL Unified API and postcode positions from postcodes.io (both free, no key).
A station is added only when it is within MAX_METRES in a straight line.
If either service is down the site still builds, just without station names.
"""
import json
import math
import pathlib
import re
import sys
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
MAX_METRES = 1000
BLOCK = re.compile(r'(<script id="jobs-data"[^>]*>)(.*?)(</script>)', re.S)
POSTCODE = re.compile(r"\b([A-Z]{1,2}\d[A-Z\d]?) ?(\d[A-Z]{2})\b")


def get_json(url, body=None):
    req = urllib.request.Request(url, data=json.dumps(body).encode() if body else None,
                                 headers={"Content-Type": "application/json", "User-Agent": "TrueShiftJobs/1.0"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.load(r)


def postcode_of(job):
    """The job's full postcode, or '' when the location is only approximate."""
    if job.get("approx") or re.search(r"\barea\b", str(job.get("area") or ""), re.I):
        return ""
    m = POSTCODE.search(str(job.get("postcode") or job.get("area") or "").upper())
    return m.group(1) + m.group(2) if m else ""


MODES = {"tube": "Tube", "dlr": "DLR", "overground": "Overground", "elizabeth-line": "Elizabeth line"}


def stations_from(stop_points):
    """{"Name (Tube, DLR)": (lat, lon)} from TfL stop points; one entry per station name."""
    found = {}
    for s in stop_points:
        if s.get("stopType") not in ("NaptanMetroStation", "NaptanRailStation") or not (s.get("lat") and s.get("lon")):
            continue
        name = re.sub(r"\s+(Underground|DLR|Rail)\s+Station$", "", s.get("commonName") or "")
        modes = {m for m in s.get("modes") or [] if m in MODES}
        if name and modes:
            point, have = found.get(name, ((s["lat"], s["lon"]), set()))
            found[name] = (point, have | modes)
    return {"%s (%s)" % (n, ", ".join(MODES[m] for m in MODES if m in modes)): point
            for n, (point, modes) in found.items()}


def all_stations():
    res = get_json("https://api.tfl.gov.uk/StopPoint/Mode/" + ",".join(MODES))
    return stations_from(res.get("stopPoints") or [])


def positions(postcodes):
    out = {}
    pcs = sorted(set(postcodes))
    for i in range(0, len(pcs), 100):
        res = get_json("https://api.postcodes.io/postcodes", {"postcodes": pcs[i:i + 100]})
        for item in res.get("result") or []:
            r = item.get("result") or {}
            if r.get("latitude") and r.get("longitude"):
                out[re.sub(r"\s+", "", item["query"]).upper()] = (r["latitude"], r["longitude"])
    return out


def metres(a, b):
    la1, lo1, la2, lo2 = map(math.radians, (*a, *b))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 12742000 * math.asin(math.sqrt(h))


# Rough line of the Thames (lat, lon), west to east. A station across the river is
# close on the map but not to walk to, so it is never shown.
THAMES = [(51.431, -0.321), (51.458, -0.308), (51.476, -0.317), (51.486, -0.288), (51.473, -0.256),
          (51.488, -0.243), (51.488, -0.230), (51.467, -0.214), (51.465, -0.188), (51.482, -0.172),
          (51.485, -0.150), (51.487, -0.127), (51.495, -0.122), (51.501, -0.122), (51.509, -0.117),
          (51.510, -0.104), (51.508, -0.088), (51.505, -0.075), (51.503, -0.056), (51.507, -0.043),
          (51.508, -0.030), (51.495, -0.028), (51.485, -0.010), (51.500, 0.000), (51.506, 0.006),
          (51.500, 0.012), (51.497, 0.040), (51.500, 0.070)]


def crosses_river(a, b):
    def turn(p, q, r):
        return (q[1] - p[1]) * (r[0] - p[0]) - (q[0] - p[0]) * (r[1] - p[1])
    return any(turn(a, b, c) * turn(a, b, d) < 0 and turn(c, d, a) * turn(c, d, b) < 0
               for c, d in zip(THAMES, THAMES[1:]))


def nearest(point, stations):
    """Name of the closest station within MAX_METRES on the same side of the river, else ''."""
    d, name = min(((metres(point, p), n) for n, p in stations.items() if not crosses_river(point, p)),
                  default=(None, ""))
    return name if d is not None and d <= MAX_METRES else ""


def tag(jobs, where, stations):
    n = 0
    for j in jobs:
        j.pop("station", None)
        point = where.get(postcode_of(j))
        name = nearest(point, stations) if point else ""
        if name:
            j["station"] = name
            n += 1
    return n


def main():
    page_file, feed_file = ROOT / "index.html", ROOT / "feed.json"
    page = page_file.read_text()
    m = BLOCK.search(page)
    checked = json.loads(m.group(2)) if m else []
    feed = json.loads(feed_file.read_text()) if feed_file.exists() else {}
    jobs = checked + (feed.get("jobs") or [])
    try:
        stations = all_stations()
        where = positions(pc for pc in map(postcode_of, jobs) if pc)
    except Exception as e:  # noqa: BLE001
        print("station lookup skipped:", e, file=sys.stderr)
        return
    if m:
        print("checked jobs with a station: %d of %d" % (tag(checked, where, stations), len(checked)))
        block = json.dumps(checked, ensure_ascii=False).replace("</", "<\\/")
        page_file.write_text(page[:m.start(2)] + block + page[m.end(2):])
    if feed.get("jobs"):
        print("feed jobs with a station: %d of %d" % (tag(feed["jobs"], where, stations), len(feed["jobs"])))
        feed_file.write_text(json.dumps(feed, ensure_ascii=False))


if __name__ == "__main__":
    main()
