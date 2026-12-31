import json
import urllib.error
from datetime import datetime, timedelta, timezone

import numpy as np
import pytest

from unscaled import __main__ as app
from unscaled import config, cost, formats, geo, growth, ideas, publish, quality, selftest, store, trends


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "STATE", tmp_path / "state")
    for k in ("BUFFER_API_KEY", "PUBLISH_PAUSED", "BUFFER_ORG_ID", "YOUTUBE_API_KEY"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(app.dashboard, "ROOT", tmp_path)
    monkeypatch.setattr(app.time, "sleep", lambda s: None)
    monkeypatch.setattr(publish.time, "sleep", lambda s: None)


CALM = {"countries": {}}


# --- facts and geometry
@pytest.mark.parametrize("code,km2", [("AUS", 7.74e6), ("BRA", 8.51e6), ("CHE", 41290), ("GRL", 2.166e6)])
def test_areas_match_official_values(code, km2):
    assert geo.area(code) == pytest.approx(km2, rel=.03)


def test_projections_preserve_area():
    for proj in (geo.equal_earth, lambda q: geo.laea(q, geo.center("BRA"))):
        a = sum(geo.planar_area([proj(q) for q in p]) for p in geo.countries()["BRA"]["polys"])
        assert a == pytest.approx(geo.area("BRA"), rel=.005)


def test_small_dependencies_do_not_inherit_parent_data():
    from unscaled import data
    s = data.series("AG.SRF.TOTL.K2")
    assert sum(1 for c in s if geo.countries()[c]["wb"] == "AUS") == 1


def test_disagreeing_area_sources_are_rejected():
    with pytest.raises(formats.Unsuitable):
        formats.checked_area("NOR")  # sources differ on whether territories count


def all_stories():
    yield formats.true_size("GRL", "AUS", "lying")
    yield formats.shape_quiz(("ITA", "CHL", "VNM", "LAO"), "last")
    for h in formats.HOOKS["further_north"]:
        yield formats.further_north(ideas.city_pairs()[:1] + ideas.city_pairs()[-1:], h)
    for i in formats.HALVES:
        for h in formats.HOOKS["half_world"]:
            yield i, h, formats.half_world
    for i in formats.RACES:
        for h in formats.HOOKS["race"]:
            yield i, h, formats.race


def test_every_story_passes_the_editorial_gate():
    n = 0
    for s in all_stories():
        if isinstance(s, tuple):
            try:
                s = s[2](s[0], s[1])
            except formats.Unsuitable:
                continue
        assert quality.check_story(s) == [], s.key
        for pf in publish.PLATFORMS:
            v = quality.adapt(s, pf)
            assert "AI voice" in v["text"] and "Data:" in v["text"]
            assert not set("<>") & set(v["text"] + v["title"])
        n += 1
    assert n >= 15


def test_gate_catches_invented_number():
    s = formats.true_size("GRL", "AUS")
    s.beats[3].say = "In reality, Australia is 9.9 times bigger."
    assert any("without a fact" in e for e in quality.check_story(s))


def test_quakes_with_possible_casualties_are_never_used():
    f = {"properties": {"type": "earthquake", "mag": 5, "alert": "orange", "place": "x", "time": 1},
         "geometry": {"coordinates": [0, 0, 0]}}
    with pytest.raises(formats.Unsuitable):
        formats.quake_week({"features": [f] * 30, "metadata": {"generated": 1}})


# --- trends
def test_country_in_bad_news_is_vetoed(monkeypatch):
    monkeypatch.setattr(trends, "pageviews", lambda cs, e, k: {c: {"day": e.strftime("%Y%m%d"), "views": [100] * 14} for c in cs})
    monkeypatch.setattr(trends, "headlines", lambda: [("wikipedia_news", "Dozens killed in Peru"), ("g", "Chile wins cup")])
    t = trends.collect(["PER", "CHL"])
    assert not trends.allowed("PER", t) and trends.allowed("CHL", t)
    assert not trends.allowed("UKR", t)


def test_unexplained_spike_is_vetoed(monkeypatch):
    monkeypatch.setattr(trends, "pageviews", lambda cs, e, k: {c: {"day": e.strftime("%Y%m%d"), "views": [100] * 11 + [900] * 3} for c in cs})
    monkeypatch.setattr(trends, "headlines", lambda: [("wikipedia_news", "nothing")])
    assert not trends.allowed("PER", trends.collect(["PER"]))


def test_without_news_only_neutral_formats_remain(monkeypatch):
    def down():
        raise RuntimeError("offline")
    monkeypatch.setattr(trends, "pageviews", lambda cs, e, k: {})
    monkeypatch.setattr(trends, "headlines", down)
    t = trends.collect(ideas.KNOWN)
    assert all(ideas.next_story([], t, f"s{i}").format in ("half_world", "race") for i in range(6))


def test_short_news_outage_reuses_last_verdict(monkeypatch):
    monkeypatch.setattr(trends, "pageviews", lambda cs, e, k: {})
    monkeypatch.setattr(trends, "headlines", lambda: [("un_news", "Dozens killed in Peru")])
    trends.collect(["PER", "CHL"])
    assert "Dozens" not in (config.STATE / "trends.json").read_text()

    def down():
        raise RuntimeError("offline")
    monkeypatch.setattr(trends, "headlines", down)
    t = trends.collect(["PER", "CHL", "ITA"])
    assert [trends.allowed(c, t) for c in ("PER", "CHL", "ITA")] == [False, True, False]


# --- planning
def test_ideas_never_repeat_and_vary():
    posts = []
    for i in range(14):
        s = ideas.next_story(posts, CALM, f"d{i}") if i % 5 else formats.true_size("GRL", "AUS")
        posts.append({"key": s.key + (str(i) if not i % 5 else ""), "format": s.format, "hook": s.hook,
                      "countries": s.countries, "channels": {}})
    assert len({p["key"] for p in posts}) == 14 and len({p["format"] for p in posts}) >= 3


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def deny(*a, **k):
        raise urllib.error.URLError("offline test")
    monkeypatch.setattr(ideas, "fetch_json", deny)


def test_growth_prefers_what_worked():
    old = store.iso(store.now() - timedelta(days=5))
    posts = [{"key": str(i), "format": "race" if i % 2 else "true_size", "hook": "x", "countries": [], "channels": {
        "tiktok": {"status": "sent", "due": old, "slot": "16:30", "metrics": {"views": 100 if i % 2 else 9000}}}} for i in range(40)]
    first = [growth.format_order(posts, np.random.default_rng(s))[0] for s in range(60)]
    assert first.count("race") < first.count("true_size")


def test_fresh_posts_do_not_count():
    p = {"format": "race", "hook": "x", "channels": {"tiktok": {"status": "sent", "due": store.iso(store.now()), "metrics": {"views": 9}}}}
    assert growth.rewards([p]) == []


# --- money
def test_budget_fails_closed():
    with pytest.raises(cost.BudgetError):
        cost.record(1, "tool")
    store.save("approvals", [{"purpose": "tool", "max_amount": 500}])
    cost.record(49, "tool")
    with pytest.raises(cost.BudgetError):
        cost.record(2, "tool")
    with pytest.raises(cost.BudgetError):
        cost.authorize(-5, "tool")
    assert cost.spent() == 49


# --- publishing
FakeBuffer = lambda: selftest.SimulatedBuffer(disconnected=("youtube",))


def make(fake):
    b = publish.Buffer("k", fake)
    b.connect()
    return b


def test_lost_reply_and_repeat_never_duplicate():
    f = FakeBuffer()
    b, v = make(f), {"title": "t", "text": "hello  world"}
    f.lose_reply = True
    a = b.create("tiktok", "tiktok", "a1", v, store.now())
    f.lose_reply = False
    assert b.create("tiktok", "tiktok", "a1", v, store.now()) == a and len(f.posts) == 1


@pytest.mark.parametrize("live,paused", [([], ""), (["tiktok"], "true")])
def test_run_without_go_does_nothing(monkeypatch, live, paused):
    monkeypatch.setenv("BUFFER_API_KEY", "k")
    monkeypatch.setenv("PUBLISH_PAUSED", paused)
    monkeypatch.setitem(config.CFG["publishing"], "live", live)
    monkeypatch.setattr(app, "cycle", lambda *a: pytest.fail("must not publish"))
    assert app.run() == 0


def test_full_cycle_is_idempotent(monkeypatch, tmp_path):
    f = FakeBuffer()
    monkeypatch.setenv("BUFFER_API_KEY", "k")
    monkeypatch.setitem(config.CFG["publishing"], "live", list(publish.PLATFORMS))
    real = publish.Buffer
    monkeypatch.setattr(publish, "Buffer", lambda key: real(key, f))
    monkeypatch.setattr(trends, "collect", lambda codes: CALM)
    (tmp_path / "video.mp4").write_bytes(b"x")
    monkeypatch.setattr(app, "produce", lambda posts, tr, seed: (
        formats.half_world(["SP.POP.TOTL", "AG.LND.FRST.K2", "AG.PRD.CREL.MT"][len(posts)]), tmp_path, 20.0))
    monkeypatch.setattr(store, "now", lambda: datetime(2027, 1, 5, 9, tzinfo=timezone.utc))
    assert app.run() == 0
    posts = store.load("posts", [])
    assert [p["day"] for p in posts] == ["2027-01-05", "2027-01-06", "2027-01-07"]
    assert all(set(p["channels"]) == {"tiktok", "instagram"} for p in posts)  # disconnected channel is skipped
    n = len(f.posts)
    assert app.run() == 0 and len(f.posts) == n == 6
    (config.STATE / "posts.json").unlink()  # even lost state must not lead to double posting
    assert app.run() == 0 and len(f.posts) == n
    # an unreleased platform is never used, repeated errors pause a platform
    monkeypatch.setitem(config.CFG["publishing"], "live", ["youtube"])
    assert app.run() == 1 and len(f.posts) == n
    assert "neu verbinden" in (tmp_path / "dashboard" / "index.html").read_text()


def test_uncollected_metrics_stay_missing():
    b = make(FakeBuffer())
    p = [{"channels": {"tiktok": {"id": "x", "due": store.iso(store.now() - timedelta(days=1)), "status": "scheduled"}}}]
    app.sync(b, p)
    assert p[0]["channels"]["tiktok"]["status"] == "sent" and "metrics" not in p[0]["channels"]["tiktok"]


def test_corrupt_state_stops_instead_of_republishing(tmp_path):
    config.STATE.mkdir(parents=True)
    (config.STATE / "posts.json").write_text("{broken")
    with pytest.raises(json.JSONDecodeError):
        store.load("posts", [])


def test_repeated_errors_trip_the_breaker():
    err = lambda days: {"channels": {"tiktok": {"status": "error", "due": store.iso(store.now() - timedelta(days=days))}}}
    assert app.tripped([err(1), err(2), err(3)], "tiktok")
    assert not app.tripped([err(1), err(2), err(9)], "tiktok") and not app.tripped([err(1)] * 3, "youtube")


def test_integration_check_leaves_no_public_or_draft_post(monkeypatch, tmp_path):
    f = selftest.SimulatedBuffer()
    monkeypatch.setenv("BUFFER_API_KEY", "k")
    monkeypatch.setattr(config, "OUT", tmp_path)
    monkeypatch.setattr(selftest.render, "render", lambda beats, out, seed: (out.mkdir(), (out / "video.mp4").write_bytes(b"x")))
    monkeypatch.setattr(selftest.quality, "check_video", lambda p: [])
    sent, submit = [], publish.Buffer.submit
    monkeypatch.setattr(publish.Buffer, "submit", lambda self, i: (sent.append(i), submit(self, i))[1])
    real_details = publish.Buffer.details
    monkeypatch.setattr(publish.Buffer, "details", lambda self, i: {**real_details(self, i), "status": next(
        "draft" if p["status"] == "draft" else "sent" for p in f.posts if p["id"] == i)})
    assert selftest.check(client=lambda k: publish.Buffer(k, f), wait=lambda s: None) == 0
    assert len(sent) == 3
    for i in sent:
        assert i.get("saveToDraft") or i["metadata"]["youtube"]["privacy"] == "private"
    assert [p["channelId"] for p in f.posts] == ["youtube"]


@pytest.mark.parametrize("city,lat", [("Rome/ITA", 41.9), ("New York/USA", 40.7), ("Vancouver/CAN", 49.3), ("Oslo/NOR", 59.9)])
def test_city_latitudes(city, lat):
    from unscaled import data
    assert data.cities()[city]["lat"] == pytest.approx(lat, abs=.2)


def test_repository_contains_no_secrets_or_private_addresses():
    import re
    import subprocess
    files = subprocess.run(["git", "ls-files"], cwd=config.ROOT, capture_output=True, text=True, check=True).stdout.split()
    bad = re.compile(r"gh[pousr]_[A-Za-z0-9]{20}|github_pat_[A-Za-z0-9]{10}|AKIA[0-9A-Z]{16}|-----BEGIN [A-Z ]*PRIVATE|"
                     r"[\w.+-]+@(?:gmail|outlook|hotmail|bluewin|icloud|gmx|proton)\.\w+", re.I)
    assert files
    for f in files:
        if not f.endswith((".png", ".ttf", ".gz")):
            assert not bad.search((config.ROOT / f).read_text()), f


def test_old_pageviews_keep_popularity_but_not_growth():
    end = store.now()
    day = lambda n: (end - timedelta(days=n)).strftime("%Y%m%d")
    spike = [100] * 11 + [900] * 3
    usual, growth = trends.signals({"A": {"day": day(1), "views": spike}, "B": {"day": day(40), "views": spike},
                                    "C": {"day": day(120), "views": spike}}, end)
    assert set(usual) == {"A", "B"} and usual["B"] == 100  # a short spike does not make a country popular
    assert growth == {"A": 9.0}


def test_without_pageviews_large_countries_count_as_better_known(monkeypatch):
    monkeypatch.setattr(trends, "pageviews", lambda cs, e, k: {})
    monkeypatch.setattr(trends, "headlines", lambda: [])
    c = trends.collect(ideas.KNOWN)["countries"]
    assert c["IND"]["popularity"] > c["DEU"]["popularity"] > c["ISL"]["popularity"]
    assert {x["velocity"] for x in c.values()} == {1.0}
