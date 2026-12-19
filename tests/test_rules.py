"""Quick checks of the job rules. Run with: python -m pytest tests -q"""
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "scripts"))

import fetch_feed as feed  # noqa: E402
import weekly_emails as weekly  # noqa: E402


def test_senior_pay_moves_high_salaries_to_experienced():
    assert feed.senior_pay("£50,000 a year")
    assert feed.senior_pay("£77.79 an hour")


def test_entry_level_pay_stays():
    assert not feed.senior_pay("£15.45 an hour")
    assert not feed.senior_pay("£29,561 to £29,983 a year")
    assert not feed.senior_pay("")


def test_full_time_equivalent_is_not_treated_as_senior():
    assert not feed.senior_pay("£43,339 a year (full-time equivalent)")


def test_weekly_email_pay_shows_unit():
    assert weekly.pay_text({"salary": "£13.00 an hour"}) == "£13.00 an hour"
    long = {"salary": "£12,317 to £24,634 a year Full time salary £29,000 pro rata for 20 hours"}
    assert weekly.pay_text(long) == "£12,317 to £24,634 a year"
    assert weekly.pay_text({}) == "Pay in advert"


def test_weekly_email_hides_senior_jobs_from_entry_emails():
    assert weekly.too_senior({"salary": "£50,000 a year"})
    assert not weekly.too_senior({"salary": "£12.71 an hour"})


def test_rules_version_is_set():
    assert isinstance(feed.RULES_VERSION, int) and feed.RULES_VERSION >= 9


def test_checked_job_pages_have_valid_jobposting():
    import datetime as dt, json, re, sys, pathlib
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "scripts"))
    import build_pages as bp
    base = (pathlib.Path(__file__).resolve().parents[1] / "index.html").read_text()
    jobs = bp.checked_jobs(base)
    assert jobs, "no checked jobs found"
    pages = set()
    for j in jobs:
        assert j["page"].startswith("/job/") and j["page"] not in pages
        pages.add(j["page"])
        d = json.loads(bp.job_schema(j, employer_posted=False).replace("<\\/", "</"))
        for k in ("title", "description", "datePosted", "hiringOrganization", "jobLocation"):
            assert d.get(k), (k, j["title"])
        if j.get("closes"):  # Google: give validThrough only when the advert has a closing date
            assert d["validThrough"][:10] >= dt.date.today().isoformat()
        else:
            assert "validThrough" not in d
        assert "baseSalary" not in d, "only employers can provide baseSalary"
        page = bp.checked_page(j)
        assert "posted directly by the employer" not in page


def test_jobs_listed_line_has_real_count_in_html():
    """Tools that do not run JavaScript must not see '0 jobs listed' next to a list of jobs."""
    import json
    import build_pages as bp
    checked = [{"title": "Barista", "employer": "Cafe Ltd", "borough": "Ealing", "link": "https://x.test/a"}]
    feed = [
        {"title": "Barista", "employer": "Cafe", "borough": "Ealing", "source": "Reed", "link": "https://x.test/a?utm=1"},  # repeat
        {"title": "Cleaner", "employer": "Clean Co", "borough": "Brent", "source": "Reed", "link": "https://x.test/b"},
        {"title": "Driver", "employer": "Van Co", "borough": "Barnet", "source": "Adzuna", "link": "https://x.test/c"},
        {"title": "No source", "employer": "Z", "borough": "Barnet", "link": "https://x.test/d"},  # page script ignores it
    ]
    page = ('<li><b id="total">0</b> jobs listed</li><script id="jobs-data" type="application/json">%s</script>'
            % json.dumps(checked))
    assert bp.total_listed(page, feed) == 3
    assert '<b id="total">3</b> jobs listed' in bp.put_total(page, 3)
    assert '<b id="total">0</b>' not in bp.put_total(page, 3)


def test_closed_checked_jobs_are_dropped_from_the_page():
    """A checked job must not be published after its closing date, even between the Mon/Thu checks."""
    import datetime
    import json
    import build_pages as bp
    jobs = [
        {"title": "A", "link": "https://x.test/a", "notes": "Full-time. Closes 12 December 2026."},
        {"title": "B", "link": "https://x.test/b", "notes": "Closes 13 December 2026 at 5pm."},        # closes today: stays
        {"title": "C", "link": "https://x.test/c", "notes": "Closes tonight, 12 December 2026."},      # yesterday: goes
        {"title": "D", "link": "https://x.test/d", "notes": "No closing date given."},                 # unknown: stays
        {"title": "E", "link": "https://x.test/e", "notes": "Please apply by 3 December."},            # past: goes
    ]
    page = '<script id="jobs-data" type="application/json" data-updated="2026-12-09">%s</script>' % json.dumps(jobs)
    out = bp.drop_closed(page, datetime.date(2026, 12, 13))
    kept = [j["title"] for j in json.loads(out.split(">", 1)[1].rsplit("</script>", 1)[0])]
    assert kept == ["B", "D"]
    assert 'data-updated="2026-12-09"' in out


def test_newcomers_tag_skips_jobs_newcomers_cannot_meet():
    job = {"jobType": "Part-time"}
    for text in ("Security Officer. SC clearance required.",
                 "Security guard, must hold security clearance",
                 "Warehouse operative. Must have lived in the UK for 3 years.",
                 "Cleaner. Applicants must have been resident in the UK for 3 years",
                 "Care assistant. You must be a British citizen.",
                 "Kitchen porter. GCSE English and maths at grade 4",
                 "Driver. Three A levels needed"):
        assert "Newcomers" not in feed.groups_for(job, text), text
    for text in ("Warehouse operative. You must have the right to work in the UK.",
                 "Cleaner, full training provided",
                 "Security officer. SIA licence needed, DBS check."):
        assert "Newcomers" in feed.groups_for(job, text), text


def test_nearest_tube_station_only_when_close():
    import add_stations as a
    stations = {"Bethnal Green": (51.5270, -0.0549)}
    jobs = [{"area": "Bethnal Green (E2 0ET)"}, {"area": "Far away (CR0 4YD)"}, {"area": "Holborn"}]
    where = {"E20ET": (51.5275, -0.0550), "CR04YD": (51.37, -0.08)}
    assert a.tag(jobs, where, stations) == 1
    assert jobs[0]["station"] == "Bethnal Green"
    assert "station" not in jobs[1] and "station" not in jobs[2]


def test_no_station_across_the_river():
    import add_stations as a
    assert a.nearest((51.5045, -0.0585), {"Bermondsey": (51.4979, -0.0637)}) == ""


def test_no_station_for_approximate_location():
    import add_stations as a
    assert a.postcode_of({"area": "Barking (IG11 8BL area)"}) == ""
    assert a.postcode_of({"area": "SW17 7DF area"}) == ""
    assert a.postcode_of({"postcode": "E2 0ET", "approx": True}) == ""
    assert a.postcode_of({"area": "Greenford (UB6 0TP)"}) == "UB60TP"


def test_checked_jobs_newcomer_tag():
    import refresh_jobs as r
    tag = lambda notes: r.untag_newcomers({"title": "Apprentice", "notes": notes, "bestFor": "Parents, Newcomers"})["bestFor"]
    assert tag("Needs GCSE English and maths at grade 4. Closes 1 January 2027.") == "Parents"
    assert tag("GCSE English and maths at grade 4 desirable.") == "Parents, Newcomers"
    assert tag("No GCSEs needed; training given.") == "Parents, Newcomers"
    assert tag("Needs security clearance.") == "Parents"


def test_stations_named_with_their_lines():
    import add_stations as a
    p = {"stopType": "NaptanMetroStation", "lat": 51.5, "lon": 0.01}
    got = a.stations_from([dict(p, commonName="Stratford Underground Station", modes=["tube"]),
                           dict(p, commonName="Stratford Rail Station", stopType="NaptanRailStation",
                                modes=["elizabeth-line", "national-rail"])])
    assert list(got) == ["Stratford (Tube, Elizabeth line)"]


def test_yearly_pay_from_notes():
    import build_pages as b
    assert b.yearly_pay({"notes": "Office job. £25,868 a year actual (full-time equivalent £30,081)."}) == "£25,868 a year actual"
    assert b.yearly_pay({"notes": "£5,314 to £5,390 a year (Scale 2)."}) == "£5,314 to £5,390 a year"
    assert b.yearly_pay({"pay": "£14.80", "notes": "£28,000 a year."}) == ""


def test_count_heading_and_dates_are_written_into_html():
    """Tools that do not run JavaScript must see the real count and the real last-checked date."""
    import build_pages as bp
    page = ('<span id="checkedon">24 November 2026</span><b id="updated">recently</b>'
            '<h2 class="count" id="count" aria-live="polite"></h2>'
            '<script id="jobs-data" type="application/json" data-updated="2026-12-17">[]</script>')
    out = bp.put_count(bp.put_updated(page), 5, "Hounslow")
    assert '<b id="updated">Thu 17 Dec</b>' in out
    assert 'id="checkedon">17 December 2026<' in out
    assert 'id="count" aria-live="polite"><b>5</b> jobs in Hounslow</h2>' in out
    assert '<b>1</b> job in Brent' in bp.put_count(page, 1, "Brent")
