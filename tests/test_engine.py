import io
import json
import urllib.error
from datetime import datetime, timedelta, timezone

import numpy as np
import pytest

from unscaled import __main__ as app
from unscaled import adaptive, config, cost, formats, geo, growth, ideas, publish, quality, selftest, store, trends, youtube


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "STATE", tmp_path / "state")
    for k in ("BUFFER_API_KEY", "PUBLISH_PAUSED", "BUFFER_ORG_ID", *youtube.SECRETS):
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


def sent(day, pf="tiktok", views=100, watched=70, follows=None, **post):
    """A public post with a 72 h measurement."""
    m = {k: v for k, v in (("views", views), ("avgViewPercentage", watched), ("follows", follows)) if v is not None}
    return {"key": day, "title": "t", "format": "race", "hook": "x", "countries": [], "duration": 20, "day": day, **post,
            "channels": {pf: {"id": day, "status": "sent", "public": "x", "due": day + "T16:30:00Z", "metrics": m, "snaps": {"72": m}}}}


def test_growth_prefers_what_worked():
    posts = [sent("2027-01-05", views=100 if i % 2 else 9000, format="race" if i % 2 else "true_size") for i in range(40)]
    first = [growth.format_order(posts, np.random.default_rng(s))[0] for s in range(60)]
    assert first.count("race") < first.count("true_size")


def test_nothing_is_learned_from_few_or_unmeasured_posts():
    few = [sent("2027-01-05", views=100 * i) for i in range(1, 8)]
    blank = sent("2027-01-05")
    blank["channels"]["tiktok"]["snaps"] = {}
    assert growth.rewards(few) == [] == growth.rewards([blank] * 20)


def test_follower_conversion_beats_mere_views():
    posts = [sent("2027-01-05", "youtube", views=1000, follows=1) for _ in range(8)]
    loud, loved = sent("2027-01-05", "youtube", views=4000, follows=0), sent("2027-01-05", "youtube", views=1000, follows=30)
    r = {id(p): x for p, _, x in growth.rewards([*posts, loud, loved])}
    assert r[id(loved)] > r[id(loud)]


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
FakeBuffer = lambda: selftest.SimulatedBuffer(disconnected=("instagram",))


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


def yt(sim):
    return youtube.YouTube(sim)


@pytest.fixture
def yt_env(monkeypatch):
    for k in youtube.SECRETS:
        monkeypatch.setenv(k, "x")
    monkeypatch.setattr(youtube.time, "sleep", lambda s: None)


def test_full_cycle_is_idempotent(monkeypatch, tmp_path, yt_env):
    f, y = FakeBuffer(), selftest.SimulatedYouTube()
    clients = lambda: [publish.Buffer("k", f), yt(y)]
    monkeypatch.setitem(config.CFG["publishing"], "live", list(publish.PLATFORMS))
    monkeypatch.setattr(publish.Hub, "from_env", classmethod(lambda cls: cls(clients())))
    monkeypatch.setattr(trends, "collect", lambda codes: CALM)
    (tmp_path / "video.mp4").write_bytes(b"x")
    monkeypatch.setattr(app, "produce", lambda posts, tr, seed, focus=None: (
        formats.half_world(["SP.POP.TOTL", "AG.LND.FRST.K2", "AG.PRD.CREL.MT"][len(posts)]), tmp_path, 20.0))
    monkeypatch.setattr(store, "now", lambda: datetime(2027, 1, 5, 9, tzinfo=timezone.utc))
    assert app.run() == 0
    posts = store.load("posts", [])
    assert [p["day"] for p in posts] == ["2027-01-05", "2027-01-06", "2027-01-07"]
    assert all(set(p["channels"]) == {"tiktok", "youtube"} for p in posts)  # disconnected channel is skipped
    assert all(v["status"]["privacyStatus"] == "private" and v["status"]["publishAt"] > "2027-01-05T09" for v in y.videos.values())
    n = (len(f.posts), len(y.videos))
    assert app.run() == 0 and (len(f.posts), len(y.videos)) == n == (3, 3)
    (config.STATE / "posts.json").unlink()  # even lost state must not lead to double posting
    assert app.run() == 0 and (len(f.posts), len(y.videos)) == n
    # an unreleased platform is never used, a dead service is reported
    monkeypatch.setitem(config.CFG["publishing"], "live", ["instagram"])
    assert app.run() == 1 and (len(f.posts), len(y.videos)) == n
    assert "neu verbinden" in (tmp_path / "dashboard" / "index.html").read_text()


def test_youtube_lost_reply_never_duplicates(tmp_path, yt_env):
    (tmp_path / "v.mp4").write_bytes(b"x")
    y, v = selftest.SimulatedYouTube(), {"title": "t", "text": "hello  world"}
    c = yt(y)
    c.connect()
    y.lose_reply = True
    a = c.publish("youtube", "UC", tmp_path / "v.mp4", v, store.now())
    y.lose_reply = False
    assert c.publish("youtube", "UC", tmp_path / "v.mp4", v, store.now()) == a and len(y.videos) == 1


def test_youtube_refuses_a_foreign_channel_without_naming_it(yt_env):
    hub = publish.Hub([yt(selftest.SimulatedYouTube("@someone-private")), publish.Buffer("k", FakeBuffer())])
    assert "youtube" not in hub.connect() and "tiktok" in hub.route
    assert len(hub.errors) == 1 and "private" not in hub.errors[0]


@pytest.mark.parametrize("status,want", [
    ({"uploadStatus": "processed", "privacyStatus": "public"}, "sent"),
    ({"uploadStatus": "processed", "privacyStatus": "private", "publishAt": "2027-01-01T00:00:00Z"}, "scheduled"),
    ({"uploadStatus": "processed", "privacyStatus": "private"}, "error"),
    ({"uploadStatus": "rejected", "privacyStatus": "public", "rejectionReason": "duplicate"}, "error")])
def test_youtube_status_comes_from_the_platform(status, want, yt_env):
    y = selftest.SimulatedYouTube()
    y.videos["v"] = {"id": "v", "status": status, "statistics": {"viewCount": "7"}}
    d = yt(y).details("v")
    assert d["status"] == want and {"type": "views", "value": 7} in d["metrics"]


def test_uncollected_metrics_stay_missing():
    hub = publish.Hub([publish.Buffer("k", FakeBuffer())])
    hub.connect()
    p = [{"channels": {"tiktok": {"id": "x", "due": store.iso(store.now() - timedelta(days=1)), "status": "scheduled"}}}]
    app.sync(hub, p)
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


def test_integration_check_leaves_nothing_public(monkeypatch, tmp_path, yt_env):
    f, y = selftest.SimulatedBuffer(), selftest.SimulatedYouTube()
    monkeypatch.setattr(config, "OUT", tmp_path)
    monkeypatch.setattr(selftest.render, "render", lambda beats, out, seed: (out.mkdir(), (out / "video.mp4").write_bytes(b"x")))
    monkeypatch.setattr(selftest.quality, "check_video", lambda p: [])
    sent, submit = [], publish.Buffer.submit
    monkeypatch.setattr(publish.Buffer, "submit", lambda self, i: (sent.append(i), submit(self, i))[1])
    monkeypatch.setattr(publish.Buffer, "details", lambda self, i: next(p for p in f.posts if p["id"] == i))
    assert selftest.check(publish.Hub([publish.Buffer("k", f), yt(y)]), wait=lambda s: None) == 0
    assert len(sent) == 2 and all(i["saveToDraft"] for i in sent) and not f.posts
    (v,) = y.videos.values()
    assert v["status"]["privacyStatus"] == "private" and "publishAt" not in v["status"]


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


def test_better_retention_wins_at_equal_views():
    r = growth.rewards([sent("2027-01-05", watched=95 if i % 2 else 40) for i in range(8)])
    assert r[1][2] > r[0][2]


@pytest.mark.parametrize("stored,kind", [
    ('"refresh_token": "1//0abc_def-%s",' % ("x" * 80), "Format eines Refresh Tokens"), ("1//0abc", "kurz"),
    ("4/0Asecret", "Authorization Code"), ("ya29.secret", "Access Token"), ("secret", "kein bekanntes")])
def test_rejected_token_is_explained_without_revealing_it(stored, kind, monkeypatch, yt_env):
    monkeypatch.setenv("YOUTUBE_REFRESH_TOKEN", stored)

    def refuse(req, timeout=0):
        raise urllib.error.HTTPError(req.full_url, 400, "", {}, io.BytesIO(b'{"error":"invalid_grant","error_description":"Bad Request"}'))
    with pytest.raises(publish.PublishError) as e:
        youtube.YouTube(refuse).connect()
    assert kind in str(e.value) and "secret" not in str(e.value) and "0abc" not in str(e.value)
    if stored.startswith('"'):
        assert youtube.refresh_token() == "1//0abc_def-" + "x" * 80


# --- adaptive publishing
def on(monkeypatch, day, hour=6):
    monkeypatch.setattr(store, "now", lambda: datetime.fromisoformat(f"{day}T{hour:02}:23:00+00:00"))


def simulate(monkeypatch, views, days=60, watched=lambda n: 70, pf="tiktok", hook=lambda ad, posts: ""):
    """Daily decisions with invented audiences; views(n, i) = views of the i-th of n videos of that day."""
    ad, posts, start = {"platforms": {}}, [], "2027-01-01"
    rng = np.random.default_rng(3)
    for k in range(days):
        on(monkeypatch, day := adaptive.plus(start, k))
        for p in posts:  # results become visible after three days
            ch = p["channels"][pf]
            if p["day"] <= adaptive.plus(day, -4) and not ch["snaps"]:
                ch["snaps"], ch["metrics"] = {"72": p["m"]}, p["m"]
        adaptive.decide(ad, posts, {pf: hook(ad, posts)})
        n = adaptive.plan(ad, pf, day)["n"]
        for i in range(n):
            v = views(n, i)
            p = sent(day, pf, v and int(v * rng.lognormal(0, .15)), watched(n))
            p["m"], p["channels"][pf]["snaps"], p["channels"][pf]["metrics"] = p["channels"][pf]["metrics"], {}, {}
            posts.append(p)
    e = ad["platforms"][pf]
    return e, [d["action"] for d in e["decisions"]], posts


def test_frequency_rises_one_step_after_a_won_test(monkeypatch):
    e, acts, posts = simulate(monkeypatch, lambda n, i: 200, days=32)
    assert acts == ["Test gestartet", "erhöht", "Test gestartet"] and e["freq"] == 2
    first_week = [p for p in posts if p["day"] <= "2027-01-07"]
    assert len(first_week) == 7
    won = e["decisions"][1]["numbers"]
    assert won["days_a"] == won["days_b"] == 7 and won["ratio"] > 1.25 and won["p"] <= .05


@pytest.mark.parametrize("views,watched", [
    (lambda n, i: 200 / n, lambda n: 70),            # the second video only splits the same audience
    (lambda n, i: 200, lambda n: 70 if n == 1 else 50),  # more views, but people leave earlier
    (lambda n, i: None, lambda n: None),             # nothing is reported
    (lambda n, i: 200, lambda n: None),              # retention unknown
    (lambda n, i: 5, lambda n: 70)])                 # far too few views to conclude anything
def test_frequency_never_rises_without_evidence(monkeypatch, views, watched):
    e, acts, _ = simulate(monkeypatch, views, watched=watched)
    assert e["freq"] == 1 and "erhöht" not in acts


def test_useless_extra_video_is_dropped_again(monkeypatch):
    ad = {"platforms": {}}
    e = adaptive.entry(ad, "tiktok")
    e.update(freq=2, verify=True)
    posts = [sent(f"2026-12-{d:02}") for d in range(1, 20)]
    on(monkeypatch, "2027-01-01")
    adaptive.decide(ad, posts, {"tiktok": ""})
    assert (e["test"]["a"], e["test"]["b"]) == (1, 2)
    for day in e["test"]["days"]:
        n = adaptive.plan(ad, "tiktok", day)["n"]
        posts += [sent(day, views=200 // n) for _ in range(n)]
    on(monkeypatch, "2027-01-20")
    adaptive.decide(ad, posts, {"tiktok": ""})
    assert e["freq"] == 1 and e["decisions"][-1]["action"] == "reduziert"


@pytest.mark.parametrize("cause", ["problem", "errors", "computing time", "retention"])
def test_trouble_lowers_the_frequency_at_once(monkeypatch, cause):
    on(monkeypatch, "2027-02-01")
    ad = {"platforms": {}}
    e = adaptive.entry(ad, "tiktok")
    e["freq"] = 3
    adaptive.plan(ad, "tiktok", "2027-02-02")
    posts = [sent(f"2027-01-{d:02}", watched=80 if d < 19 or cause != "retention" else 50) for d in range(1, 29)]
    if cause == "errors":
        for p in posts[-2:]:
            p["channels"]["tiktok"]["status"] = "error"
    if cause == "computing time":
        cost.add_runtime(1200)
    adaptive.decide(ad, posts, {"tiktok": "gesperrt" if cause == "problem" else ""})
    want = 2 if cause == "retention" else 1
    assert e["freq"] == want == adaptive.plan(ad, "tiktok", "2027-02-02")["n"] and e["test"] is None
    adaptive.decide(ad, posts, {"tiktok": "gesperrt" if cause == "problem" else ""})
    assert e["freq"] == want  # the same finding does not lower it a second time


def test_better_time_becomes_the_main_time(monkeypatch):
    on(monkeypatch, "2027-01-01")
    ad = {"platforms": {}}
    e = adaptive.entry(ad, "tiktok")
    e["next"] = "slot"
    posts = [sent(f"2026-12-{d:02}") for d in range(1, 20)]
    adaptive.decide(ad, posts, {"tiktok": ""})
    old, new = e["test"]["a"], e["test"]["b"]
    for day in e["test"]["days"]:
        p = adaptive.plan(ad, "tiktok", day)
        assert p["n"] == 1  # only one thing changes at a time
        posts.append(sent(day, views=400 if p["slots"][0] == new else 100))
    on(monkeypatch, "2027-01-20")
    adaptive.decide(ad, posts, {"tiktok": ""})
    assert e["slots"][0] == new and old in e["slots"] and e["freq"] == 1


def test_every_weekday_occurs_in_both_arms(monkeypatch):
    on(monkeypatch, "2027-01-20")
    ad = {"platforms": {}}
    adaptive.decide(ad, [sent(f"2027-01-{d:02}") for d in range(1, 16)], {"tiktok": ""})
    arm = {}
    for day in adaptive.entry(ad, "tiktok")["test"]["days"]:
        arm.setdefault(datetime.fromisoformat(day).weekday(), set()).add(adaptive.plan(ad, "tiktok", day)["arm"])
    assert len(arm) == 7 and all(a == {"A", "B"} for a in arm.values())


def gaps(posts, freq=1, waiting=None, free=10, per_day=None, pfs=("tiktok", "youtube")):
    ad = {"platforms": {}}
    for pf in pfs:
        adaptive.entry(ad, pf)["freq"] = freq
    return app.gaps(ad, posts, dict.fromkeys(pfs), waiting or {pf: [] for pf in pfs}, {pf: (free, per_day) for pf in pfs})


def test_plan_is_filled_exactly_once(monkeypatch):
    on(monkeypatch, "2027-01-05", 9)
    days = ["2027-01-05", "2027-01-06", "2027-01-07"]
    assert gaps([], 1) == [(d, ["tiktok", "youtube"]) for d in days]
    posts = [{"day": d, "channels": {"youtube": {}}} for d in days]
    assert gaps(posts) == [(d, ["tiktok"]) for d in days]  # a new platform starts at once
    posts[0]["tried"] = ["tiktok"]  # a refused post is not repeated
    assert gaps(posts) == [(d, ["tiktok"]) for d in days[1:]]
    assert gaps([], 1, {"tiktok": days, "youtube": days}) == []  # known to the service, lost in our state
    assert gaps([{"day": days[0], "trend": "ITA", "channels": {"tiktok": {}, "youtube": {}}}])[0] == (days[0], ["tiktok", "youtube"])


def test_full_queue_and_network_limit_hold_production_back(monkeypatch):
    on(monkeypatch, "2027-01-05", 9)
    assert gaps([], 3, free=0) == []
    assert len(gaps([], 1, free=2)) == 2
    assert [d for d, _ in gaps([], 3, per_day=1)] == ["2027-01-05", "2027-01-06", "2027-01-07"]
    assert len(gaps([], 3)) == config.CFG["publishing"]["max_new_per_run"]


def test_two_posts_a_day_get_different_swiss_times(monkeypatch):
    on(monkeypatch, "2027-07-05")
    ad, day = {"platforms": {}}, "2027-07-06"
    first = app.free_slot(ad, [], "tiktok", day)
    assert store.iso(first) == "2027-07-06T15:30:00Z"  # 17:30 in summer time
    assert app.free_slot(ad, [{"day": day, "channels": {"tiktok": {"due": store.iso(first)}}}], "tiktok", day) > first


class Service:
    def __init__(self, d):
        self.d = d

    def connect(self):
        return {"tiktok": {"id": "c"}}

    def details(self, i):
        return self.d


def test_measurements_are_kept_at_fixed_ages_and_zeros_are_unknown(monkeypatch):
    on(monkeypatch, "2027-01-08", 18)
    hub = publish.Hub([Service({"status": "sent", "externalLink": None, "error": None, "metricsUpdatedAt": "2027-01-08T17:30:00Z", "metrics": [
        {"type": "views", "value": 50}, {"type": "reactions", "value": 4}, {"type": "reach", "value": 0}, {"type": "averageTimeWatched", "value": 15}]})])
    hub.connect()
    p = [{"duration": 20, "channels": {"tiktok": {"id": "x", "due": "2027-01-05T16:30:00Z", "status": "scheduled"}}}]
    app.sync(hub, p)
    ch = p[0]["channels"]["tiktok"]
    assert ch["metrics"] == {"views": 50, "likes": 4, "averageTimeWatched": 15, "avgViewPercentage": 75.0}
    assert app.clean([{"type": "views", "value": 0}, {"type": "avgViewPercentage", "value": 0}], "youtube", 20) == {"views": 0}
    assert set(ch["snaps"]) == {"48", "72"} and ch["public"]  # counted views prove that it is visible


def test_accepted_is_not_counted_as_public(monkeypatch):
    monkeypatch.setattr(app, "fetch_json", lambda *a, **k: {"message": "Something went wrong"})
    ch = {"status": "sent", "url": "https://www.tiktok.com/@x/video/1"}
    assert not app.is_public("tiktok", ch) and not app.is_public("instagram", ch) and app.is_public("youtube", ch)
    monkeypatch.setattr(app, "fetch_json", lambda *a, **k: {"author_url": "u"})
    assert app.is_public("tiktok", ch) and not app.is_public("tiktok", {**ch, "status": "scheduled"})


def test_extra_trend_slot_only_outside_tests_and_once_a_week(monkeypatch):
    on(monkeypatch, "2027-01-20")
    hot = {"countries": {"ITA": {"velocity": 3, "popularity": .8, "in_news": 1, "veto": False},
                         "PER": {"velocity": 9, "popularity": .8, "in_news": 1, "veto": True}}}
    posts, ad = [sent(f"2027-01-{d:02}") for d in range(1, 16)], {"platforms": {}}
    assert adaptive.trend_topic(ad, posts, hot, ["tiktok"]) == ("ITA", ["tiktok"])
    assert adaptive.trend_topic(ad, posts[12:], hot, ["tiktok"]) is not None
    assert adaptive.trend_topic(ad, posts + [sent("2027-01-18", trend="CHL")], hot, ["tiktok"]) is None
    adaptive.entry(ad, "tiktok")["test"] = {"days": ["2027-01-20"]}
    assert adaptive.trend_topic(ad, posts, hot, ["tiktok"]) is None
    assert ideas.next_story([], CALM, "x", focus="ITA").format == "true_size"


def test_dashboard_and_monthly_report_show_missing_data_as_missing(monkeypatch, tmp_path):
    on(monkeypatch, "2027-02-06")
    posts = [sent(f"2027-01-{d:02}") for d in range(1, 16)]
    store.save("posts", posts)
    ad = adaptive.load()
    adaptive.decide(ad, posts, {"tiktok": "", "instagram": ""})
    store.save("adaptive", ad)
    app.dashboard.build()
    app.dashboard.report()
    html = (tmp_path / "dashboard" / "index.html").read_text()
    rep = (tmp_path / "dashboard" / "reports" / "2027-01.md").read_text()
    assert "1 gegen 2" in html and "wartet auf den ersten" in html and "| instagram | 0 | nicht verfügbar" in rep
