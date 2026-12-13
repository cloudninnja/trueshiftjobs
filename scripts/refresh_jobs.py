#!/usr/bin/env python3
"""Rebuild the checked-jobs list on the home page from the TrueShift jobs sheet.

Usage:
    python3 scripts/refresh_jobs.py WORKDIR [--today YYYY-MM-DD] [--dry-run] [--force]

WORKDIR holds one JSON file per sheet tab: Central.json, North.json, East.json,
South.json and West.json. Each file is a saved readCells result for the whole tab
(columns A:N, header in row 1), either the raw saved tool result or a plain
{"rows": {"15": [14 cell values], ...}} file that holds at least the Approved and
Shared rows (the row number is the key; the 14 values run from column A to N).

The script keeps rows whose Status is Approved or Shared, drops any whose closing
date has already passed, removes duplicate links, sorts them and replaces only the
<script id="jobs-data"> block of index.html. It prints a short summary.
"""
import argparse
import datetime
import json
import pathlib
import re
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from fetch_feed import NEWCOMER_BLOCK  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parent.parent
INDEX = ROOT / "index.html"
TABS = ["Central", "North", "East", "South", "West"]  # same order as the sheet's tabs
LIVE = {"approved", "shared"}
MONTHS = {m: i for i, m in enumerate(
    ["january", "february", "march", "april", "may", "june", "july",
     "august", "september", "october", "november", "december"], 1)}
CLOSES = re.compile(r"\bCloses (\d{1,2}) ([A-Za-z]+) (\d{4})")
APPLY_BY = re.compile(r"\bapply by (\d{1,2}) ([A-Za-z]+)(?: (\d{4}))?")
BLOCK = re.compile(r'<script id="jobs-data" type="application/json" data-updated="([^"]*)">')


def load_rows(path):
    data = json.loads(pathlib.Path(path).read_text(encoding="utf-8"))
    if isinstance(data, list):  # a saved tool result: a list of text parts
        for part in data:
            body = part.get("text", "") if isinstance(part, dict) else ""
            if body.lstrip().startswith("{"):
                try:
                    data = json.loads(body)
                    break
                except ValueError:
                    continue
    if isinstance(data, dict) and "value" in data:
        data = data["value"]
    return {int(k): v for k, v in data["rows"].items()}


def text(v):
    if v is None:
        return ""
    if isinstance(v, dict):
        for key in ("date", "shown", "markdown"):
            if key in v:
                return str(v[key]).strip()
        if "value" in v:
            return text(v["value"])
        if "number" in v:
            return "%g" % v["number"]
        return ""
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v).strip()


def closing_date(notes, today):
    """Earliest closing date mentioned in the notes ("Closes 7 December 2026", "apply by 3 December")."""
    found = []
    for rx in (CLOSES, APPLY_BY):
        for m in rx.finditer(notes):
            month = MONTHS.get(m.group(2).lower())
            if not month:
                continue
            year = int(m.group(3)) if m.group(3) else today.year
            try:
                found.append(datetime.date(year, month, int(m.group(1))))
            except ValueError:
                pass
    return min(found) if found else None


def job_from_row(tab, r):
    r = list(r) + [None] * (14 - len(r))
    notes = text(r[12])
    if notes.startswith("Auto-approved."):
        notes = notes[len("Auto-approved."):].strip()
    return {
        "title": text(r[1]), "employer": text(r[2]), "borough": text(r[3]), "region": tab,
        "area": text(r[4]), "bestFor": text(r[5]), "hours": text(r[6]), "pay": text(r[7]),
        "link": text(r[8]), "posted": text(r[9]), "found": text(r[10]),
        "checks": text(r[11]).lstrip("'"), "notes": notes, "jobType": text(r[13]),
    }


OPTIONAL = re.compile(r"desirable|preferred|not (needed|required)|\bno (GCSE|A[- ]level|qualification)", re.I)


def untag_newcomers(job):
    """Drop "Newcomers" when the job asks for something people new to the UK cannot meet (same rule as the feed).
    Clauses saying a qualification is only desirable, or not needed, do not count."""
    needs = " ".join(c for c in re.split(r"[.;]\s", "%s. %s" % (job.get("title"), job.get("notes") or ""))
                     if not OPTIONAL.search(c))
    if NEWCOMER_BLOCK.search(needs):
        job["bestFor"] = ", ".join(g for g in (job.get("bestFor") or "").split(", ") if g != "Newcomers")
    return job


def read_current(html):
    m = BLOCK.search(html)
    end = html.index("</script>", m.end())
    return json.loads(html[m.end():end]), m, end


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("workdir")
    ap.add_argument("--today", default=datetime.date.today().isoformat())
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--force", action="store_true", help="skip the sanity check on the job count")
    args = ap.parse_args()
    today = datetime.date.fromisoformat(args.today)
    work = pathlib.Path(args.workdir)

    html = INDEX.read_text(encoding="utf-8")
    old_jobs, _, _ = read_current(html)

    keep, closed, dupes, seen = [], [], [], set()
    for ti, tab in enumerate(TABS):
        path = work / (tab + ".json")
        if not path.exists():
            sys.exit("Missing %s: read every tab before refreshing." % path)
        for row, r in sorted(load_rows(path).items()):
            if row == 1 or not r or text(r[0]).lower() not in LIVE:
                continue
            job = untag_newcomers(job_from_row(tab, r))
            if not (job["title"] and job["link"]):
                continue
            cd = closing_date(job["notes"], today)
            if cd and cd < today:
                closed.append(job)
            elif job["link"] in seen:
                dupes.append(job)
            else:
                seen.add(job["link"])
                keep.append(((job["posted"] or job["found"], ti, row), job))
    jobs = [j for _, j in sorted(keep, key=lambda kv: kv[0])]

    if not jobs or (len(jobs) < 0.5 * len(old_jobs) and not args.force):
        sys.exit("Only %d jobs came out (the page has %d). Check that every tab was read "
                 "in full; use --force only if that is right." % (len(jobs), len(old_jobs)))

    old_links = {j["link"] for j in old_jobs}
    new_links = {j["link"] for j in jobs}
    added = [j for j in jobs if j["link"] not in old_links]
    removed = [j for j in old_jobs if j["link"] not in new_links]

    body = json.dumps(jobs, ensure_ascii=False).replace("</", "<\\/")
    _, m, end = read_current(html)
    opening = '<script id="jobs-data" type="application/json" data-updated="%s">' % today.isoformat()
    new_html = html[:m.start()] + opening + body + html[end:]

    if not args.dry_run:
        INDEX.write_text(new_html, encoding="utf-8")

    by_region = {t: sum(1 for j in jobs if j["region"] == t) for t in TABS}
    print("jobs on page: %d (was %d)  %s" % (len(jobs), len(old_jobs), by_region))
    print("added %d, removed %d, dropped as closed %d, duplicate links %d"
          % (len(added), len(removed), len(closed), len(dupes)))
    for label, items in (("closed", closed), ("duplicate", dupes)):
        for j in items:
            print("  %s: [%s] %s - %s" % (label, j["region"], j["title"], j["employer"]))
    print("dry run: index.html not changed" if args.dry_run else "index.html updated, data-updated=" + today.isoformat())


if __name__ == "__main__":
    main()
