"""Soulseek through slskd: ranking, the job flow and the API client, against a fake slskd."""

import json
import re
import stat

import pytest

from codetta.core.slskd import (
    ARRIVED, DOWNLOADING, FAILED, FETCHED, NOTHING, SEARCHING, Soulseek, SoulseekStore, SlskdClient, SlskdError,
    SlskdSettings, _when, block_key, check, clean_url, folder_progress, name_match, rank, transfer_progress,
)


def f(name, size=1000, **kw):
    return {"filename": name, "size": size, **kw}


FLAC = [f("Music\\T-Pain\\Epiphany (2007)\\01 Bartender.flac", 30_000, bitDepth=16, sampleRate=44100),
        f("Music\\T-Pain\\Epiphany (2007)\\02 Church.flac", 30_000, bitDepth=16, sampleRate=44100)]
MP3 = [f("share/T-Pain - Epiphany/01 - Bartender.mp3", 9000, bitRate=320),
       f("share/T-Pain - Epiphany/02 - Church.mp3", 9000, bitRate=320)]


class FakeSlskd:
    """Answers like slskd's /api/v0, keeping just enough state."""

    def __init__(self, responses=None, key="codetta-test-key-0001"):
        self.key = key
        self.responses = responses if responses is not None else [
            {"username": "mp3guy", "files": MP3, "hasFreeUploadSlot": True, "uploadSpeed": 5_000_000, "queueLength": 0},
            {"username": "flacfan", "files": FLAC, "hasFreeUploadSlot": True, "uploadSpeed": 2_000_000, "queueLength": 1},
        ]
        self.searches = {}
        self.downloads = {}  # username -> list of transfers
        self.calls = []

    def __call__(self, method, url, headers, body):
        self.calls.append((method, url))
        if headers.get("X-API-Key") != self.key:
            return 401, b""
        path = url.split("/api/v0", 1)[1]
        data = json.loads(body) if body else None
        if path == "/application/version":
            return 200, b'"0.24.0"'
        if path == "/application":
            return 200, json.dumps({"server": {"isLoggedIn": True}}).encode()
        if path == "/shares":
            return 200, json.dumps({"local": [{"id": "1", "localPath": "/music", "files": 1200, "isExcluded": False}]}).encode()
        if path == "/options":
            return 200, json.dumps({"directories": {"downloads": "/app/downloads"}}).encode()
        if method == "POST" and path == "/searches":
            if not re.fullmatch(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", str(data.get("id"))):
                return 400, b'"The JSON value could not be converted to System.Nullable`1[System.Guid]. Path: $.id"'
            self.searches[data["id"]] = {"text": data["searchText"], "done": False}
            return 200, b"{}"
        if path.startswith("/searches/"):
            sid = path.split("/")[2]
            if path.endswith("/responses"):
                return 200, json.dumps(self.responses).encode()
            if method == "DELETE":
                return 204, b""
            s = self.searches[sid]
            return 200, json.dumps({"state": "Completed, TimedOut" if s["done"] else "InProgress",
                                    "isComplete": s["done"], "responseCount": len(self.responses)}).encode()
        if method == "POST" and path.startswith("/transfers/downloads/"):
            user = path.rsplit("/", 1)[1]
            self.downloads[user] = [{"id": f"t{i}", "filename": x["filename"], "size": x["size"],
                                     "state": "Queued, Remotely", "bytesTransferred": 0} for i, x in enumerate(data)]
            return 201, b""
        if method == "GET" and path == "/transfers/downloads":
            return 200, json.dumps([{"username": u, "directories": [{"directory": "x", "files": ts}]}
                                    for u, ts in self.downloads.items()]).encode()
        if method == "GET" and path.startswith("/transfers/downloads/"):
            user = path.rsplit("/", 1)[1]
            if user not in self.downloads:
                return 404, b""
            return 200, json.dumps({"username": user, "directories": [{"directory": "x", "files": self.downloads[user]}]}).encode()
        if method == "DELETE" and path.startswith("/transfers/downloads/"):
            return 204, b""
        if method == "POST" and path.startswith("/users/") and path.endswith("/directory"):
            folder = data["directory"]  # the whole folder: the 2 found files plus the rest, as bare names
            return 200, json.dumps([{"name": folder, "fileCount": 4, "files": [
                {"filename": "01 Bartender.flac", "size": 30_000, "bitDepth": 16, "sampleRate": 44100},
                {"filename": "02 Church.flac", "size": 30_000, "bitDepth": 16, "sampleRate": 44100},
                {"filename": "03 Buy U a Drank.flac", "size": 31_000, "bitDepth": 16, "sampleRate": 44100},
                {"filename": "folder.jpg", "size": 500}]}]).encode()
        return 404, b""

    def finish(self, user, state="Completed, Succeeded"):
        for t in self.downloads[user]:
            t["state"], t["bytesTransferred"] = state, t["size"]


@pytest.fixture
def setup(tmp_path):
    fake = FakeSlskd()
    store = SoulseekStore(tmp_path / "slskd.json")
    store.settings.choose = False  # these follow automatic downloads; picking first is tested separately
    store.settings.url, store.settings.api_key = "http://slskd:5030", "codetta-test-key-0001"
    clock = [1000.0]
    notes = []
    sk = Soulseek(store, fake, notify=lambda t, b, a: notes.append(t), clock=lambda: clock[0])
    return fake, store, sk, clock, notes


def test_clean_url():
    assert clean_url(" slskd:5030/ ") == "http://slskd:5030"
    assert clean_url("https://x.example/api/v0") == "https://x.example"


def test_name_match_and_wildcards():
    assert name_match("T-Pain Bartender", "T-Pain Epiphany 01 Bartender.flac") == 1.0
    assert name_match("*-Pain Bartender", "T-Pain Epiphany 01 Bartender.flac") == 1.0
    assert name_match("*ain Bartender", "T-Pain - Bartender") == 1.0
    assert name_match("Daft Punk", "T-Pain Bartender") == 0.0


def test_rank_prefers_lossless_and_drops_blocklisted():
    resp = FakeSlskd().responses
    cands = rank(resp, "T-Pain Epiphany", SlskdSettings(), set())
    assert [c["username"] for c in cands] == ["flacfan", "mp3guy"]
    assert cands[0]["lossless"] and cands[0]["quality"].startswith("FLAC 16-bit/44.1 kHz")
    blocked = {block_key("flacfan", "Music\\T-Pain\\Epiphany (2007)")}
    assert [c["username"] for c in rank(resp, "T-Pain Epiphany", SlskdSettings(), blocked)] == ["mp3guy"]
    assert [c["username"] for c in rank(resp, "T-Pain Epiphany", SlskdSettings(lossless_only=True), set())] == ["flacfan"]
    assert rank(resp, "Something Else Entirely", SlskdSettings(), set()) == []


def test_rank_skips_low_bitrate_and_locked_files():
    resp = [{"username": "u", "files": [f("a/T-Pain/01 Bartender.mp3", bitRate=128)]},
            {"username": "v", "files": [f("b/T-Pain/01 Bartender.mp3", bitRate=320, isLocked=True)]}]
    cands = rank(resp, "T-Pain Bartender", SlskdSettings(), set())
    assert len(cands) == 1 and cands[0]["score"] < rank(
        [{"username": "u", "files": [f("a/T-Pain/01 Bartender.mp3", bitRate=320)]}], "T-Pain Bartender", SlskdSettings(), set()
    )[0]["score"]


def test_check_reports_shares_and_downloads(setup):
    fake, store, sk, *_ = setup
    out = check(sk.client())
    assert out["ok"] and out["version"] == "0.24.0" and out["shared_folders"] == 1 and out["shared_files"] == 1200
    assert out["downloads_dir"] == "/app/downloads" and out["logged_in"] is True
    bad = check(SlskdClient("http://slskd:5030", "wrong", fake))
    assert not bad["ok"] and "API key" in bad["error"]


def test_full_flow_search_download_arrive(setup):
    fake, store, sk, clock, notes = setup
    job = sk.search("T-Pain Epiphany")
    assert job.status == SEARCHING and fake.searches[job.id]["text"] == "T-Pain Epiphany"
    sk.tick(lambda j: None)
    assert job.status == SEARCHING  # still listening
    fake.searches[job.id]["done"] = True
    sk.tick(lambda j: None)
    assert job.status == DOWNLOADING and job.current["username"] == "flacfan"
    assert "flacfan" in fake.downloads
    fake.finish("flacfan")
    sk.tick(lambda j: None)
    assert job.status == FETCHED
    sk.tick(lambda j: "@inbox/Epiphany (2007)")
    assert job.status == ARRIVED and job.inbox_key == "@inbox/Epiphany (2007)"
    # Saved, and readable by its owner only (it holds the API key).
    mode = stat.S_IMODE(store.file.stat().st_mode)
    assert mode == 0o600
    again = SoulseekStore(store.file)
    assert again.jobs[job.id].status == ARRIVED and again.settings.api_key == "codetta-test-key-0001"


def test_failed_download_moves_to_next_candidate(setup):
    fake, store, sk, clock, notes = setup
    job = sk.search("T-Pain Epiphany")
    fake.searches[job.id]["done"] = True
    sk.tick(lambda j: None)
    fake.finish("flacfan", "Completed, Rejected")
    sk.tick(lambda j: None)
    assert job.status == DOWNLOADING and job.current["username"] == "mp3guy"
    fake.finish("mp3guy", "Completed, Errored")
    sk.tick(lambda j: None)
    assert job.status == FAILED and notes and "couldn't get" in notes[-1]


def test_an_earlier_failed_try_at_the_same_files_never_fails_a_new_download(setup):
    fake, store, sk, clock, notes = setup
    job = sk.search("T-Pain Epiphany")
    fake.searches[job.id]["done"] = True
    sk.tick(lambda j: None)
    assert job.current["username"] == "flacfan"
    # slskd still lists last week's try at the same files, which failed, next to the new one.
    new = fake.downloads["flacfan"]
    old = [{**t, "id": "old-" + t["id"], "state": "Completed, Errored", "requestedAt": "2026-11-01T10:00:00.0000000"}
           for t in new]
    for t in new:
        t["requestedAt"] = "2026-11-30T10:00:00.0000000"
    fake.downloads["flacfan"] = old + new
    sk.tick(lambda j: None)
    assert job.status == DOWNLOADING and job.current["username"] == "flacfan"  # gave up on flacfan at once
    fake.finish("flacfan")
    for t in old:
        t["state"] = "Completed, Errored"  # finish() touched every listed transfer: put the old ones back
    sk.tick(lambda j: None)
    assert job.status == FETCHED


def test_stalled_queue_gives_way(setup):
    fake, store, sk, clock, notes = setup
    job = sk.search("T-Pain Epiphany")
    fake.searches[job.id]["done"] = True
    sk.tick(lambda j: None)
    clock[0] += 60
    sk.tick(lambda j: None)
    assert job.current["username"] == "flacfan" and "queue" in job.note
    clock[0] += 16 * 60
    sk.tick(lambda j: None)
    assert job.current["username"] == "mp3guy"


def test_nothing_found(setup):
    fake, store, sk, clock, notes = setup
    fake.responses = []
    job = sk.search("zzzz")
    fake.searches[job.id]["done"] = True
    sk.tick(lambda j: None)
    assert job.status == NOTHING and notes


def test_never_reaches_inbox(setup):
    fake, store, sk, clock, notes = setup
    job = sk.search("T-Pain Epiphany")
    fake.searches[job.id]["done"] = True
    sk.tick(lambda j: None)
    fake.finish("flacfan")
    sk.tick(lambda j: None)
    clock[0] += 11 * 60
    sk.tick(lambda j: None)
    assert job.status == FAILED and "/inbox" in job.note


def test_empty_query_and_unconfigured(tmp_path):
    sk = Soulseek(SoulseekStore(tmp_path / "s.json"), FakeSlskd())
    with pytest.raises(SlskdError, match="Connect"):
        sk.search("T-Pain")
    sk.store.settings.url, sk.store.settings.api_key = "http://x", "codetta-test-key-0001"
    with pytest.raises(SlskdError, match="at least two"):
        sk.search("  * ")


def test_env_overrides_saved_settings(tmp_path):
    store = SoulseekStore(tmp_path / "s.json", env_url="slskd:5030", env_key="k")
    assert store.url == "http://slskd:5030" and store.api_key == "k" and store.configured


def test_slskd_timestamps():
    assert _when("2026-11-18T18:50:00Z") == 1795027800.0
    assert _when("2026-11-18T18:50:00.1234567") == pytest.approx(1795027800.1234567, abs=1e-5)  # .NET: 7 digits, no zone = UTC
    assert _when("2026-11-18T19:50:00+01:00") == 1795027800.0
    assert _when(None) is None and _when("soon") is None


def test_transfer_progress_estimates_time_left():
    start = "2026-11-18T18:50:00Z"
    now = 1795027800.0 + 60  # a minute after the first file started
    ts = [{"filename": "a\\01.flac", "size": 100, "bytesTransferred": 100, "state": "Completed, Succeeded", "startedAt": start},
          {"filename": "a\\02.flac", "size": 100, "bytesTransferred": 50, "state": "InProgress", "startedAt": "2026-11-18T18:50:30Z"},
          {"filename": "a\\03.flac", "size": 100, "bytesTransferred": 0, "state": "Queued, Remotely"}]
    p = transfer_progress(ts, now)
    assert p["progress"] == 0.5 and p["finished"] == 1 and p["files"] == 3
    assert p["eta"] == 60  # 150 bytes in 60 s, 150 to go
    other = [{"username": "u", "directory": "b", "files": [{"filename": "b\\x.flac", "size": 5, "bytesTransferred": 0}]},
             {"username": "v", "directory": "a", "files": ts}]
    assert folder_progress(other, {"01.flac"}, now)["eta"] == 60
    assert folder_progress(other, {"nope.flac"}, now) is None
    assert transfer_progress([], now) is None
    assert transfer_progress([{"size": 10, "bytesTransferred": 0}], now)["eta"] is None  # nothing moved yet


# --- Picking the source first, fewer requests, leftovers ---------------------------------------------


def test_pick_the_source_first_then_download(setup):
    fake, store, sk, clock, notes = setup
    store.settings.choose = True
    job = sk.search("T-Pain Epiphany")
    fake.searches[job.id]["done"] = True
    sk.tick(lambda j: None)
    assert job.status == "choosing" and len(job.candidates) == 2 and not fake.downloads  # nothing downloads yet
    assert any("pick a source" in n for n in notes)
    c = job.candidates[1]
    assert {"username", "free_slot", "queue", "speed", "files"} <= set(c)
    sk.start(job, 1)
    assert job.status == DOWNLOADING and c["username"] in fake.downloads


def test_the_same_search_twice_is_one_request(setup):
    fake, store, sk, clock, notes = setup
    a = sk.search("T-Pain Epiphany")
    b = sk.search("t-pain   epiphany")
    assert a is b and sum(1 for m, u in fake.calls if m == "POST" and u.endswith("/searches")) == 1


def test_one_transfer_request_per_round_for_every_download(setup):
    fake, store, sk, clock, notes = setup
    one = sk.search("T-Pain Epiphany")
    two = sk.search("T-Pain Epiphany live")
    for j in (one, two):
        fake.searches[j.id]["done"] = True
    sk.tick(lambda j: None)  # both start downloading
    fake.calls.clear()
    sk.tick(lambda j: None)
    transfer_gets = [u for m, u in fake.calls if m == "GET" and "/transfers/downloads" in u]
    assert transfer_gets == ["http://slskd:5030/api/v0/transfers/downloads"]  # one, not one per job


def test_slskd_errors_back_off_instead_of_hammering(setup):
    fake, store, sk, clock, notes = setup
    job = sk.search("T-Pain Epiphany")
    fake.searches[job.id]["done"] = True
    sk.tick(lambda j: None)
    calls = []
    sk.request = lambda *a: calls.append(a) or (_ for _ in ()).throw(SlskdError("Couldn't reach slskd: refused"))
    sk.tick(lambda j: None)
    assert len(calls) == 1 and "trying again" in job.note
    sk.tick(lambda j: None)
    assert len(calls) == 1  # waiting before the next try
    clock[0] += 6
    sk.tick(lambda j: None)
    assert len(calls) == 2
    clock[0] += 6
    sk.tick(lambda j: None)
    assert len(calls) == 2  # the wait doubled (10 s)
    sk.request = fake
    clock[0] += 10
    sk.tick(lambda j: None)
    assert sk._failures == 0  # slskd answered: back to normal


def test_switching_source_remembers_what_already_arrived(setup):
    fake, store, sk, clock, notes = setup
    job = sk.search("T-Pain Epiphany")
    fake.searches[job.id]["done"] = True
    sk.tick(lambda j: None)
    user = job.current["username"]
    fake.downloads[user][0]["state"] = "Completed, Succeeded"  # one file made it...
    fake.downloads[user][1]["state"] = "Completed, Errored"  # ...then the source failed
    sk.tick(lambda j: None)
    assert job.current["username"] != user
    assert job.leftovers and job.leftovers[0]["files"] and len(job.leftovers[0]["files"]) == 1


def test_view_the_whole_folder_and_download_only_some(setup):
    """A search lists only the files that matched; the folder has more. Pick which ones come."""
    fake, store, sk, clock, notes = setup
    store.settings.choose = True
    job = sk.search("T-Pain Bartender")
    fake.searches[job.id]["done"] = True
    sk.tick(lambda j: None)
    i = next(n for n, c in enumerate(job.candidates) if c["username"] == "flacfan")
    files = sk.folder(job, i)
    names = [n["filename"].rsplit("\\", 1)[1] for n in files]
    assert names == ["01 Bartender.flac", "02 Church.flac", "03 Buy U a Drank.flac"]  # audio only, full paths
    assert all(n["filename"].startswith("Music\\T-Pain\\Epiphany (2007)\\") for n in files)
    sk.choose_files(job, i, ["01 Bartender.flac", "03 Buy U a Drank.flac"])
    assert job.candidates[i]["tracks"] == 2 and job.candidates[i]["size"] == 61_000
    sk.start(job, i)
    assert [t["filename"].rsplit("\\", 1)[1] for t in fake.downloads["flacfan"]] == ["01 Bartender.flac", "03 Buy U a Drank.flac"]
    with pytest.raises(SlskdError):
        sk.choose_files(job, i, ["not there.flac"])
