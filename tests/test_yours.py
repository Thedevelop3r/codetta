"""Your music: favourites, most and recently played, and playlists, from the page. The same stars,
plays and playlists music apps see (listening.sqlite3); your files are never touched."""

import shutil
import time

import pytest
from fastapi.testclient import TestClient

from codetta.core.engine import MetadataEngine
from codetta.web.app import Settings, create_app
from tests.conftest import FIXTURES_DIR
from tests.test_musicbrainz import PASSWORD

A = "Artist/Album"


@pytest.fixture
def client(tmp_path):
    d = tmp_path / "music" / A
    d.mkdir(parents=True)
    engine = MetadataEngine()
    for n in (1, 2, 3):
        shutil.copy2(FIXTURES_DIR / "sample.flac", d / f"0{n}.flac")
        engine.update_tags(d / f"0{n}.flac", {"title": f"Song {n}", "artist": "Artist", "album": "Album", "tracknumber": str(n)})
    app = create_app(Settings(music_dir=tmp_path / "music", config_dir=tmp_path / "config"))
    with TestClient(app) as c:
        c.post("/api/auth/setup", json={"username": "owner", "password": PASSWORD})
        c.music = tmp_path / "music"
        yield c


def names(d):
    return [t["path"].rsplit("/", 1)[1] for t in d["tracks"]]


def test_taking_a_song_out_never_takes_another_when_a_music_app_changed_the_playlist(client, monkeypatch):
    from codetta.core.listening import Listening
    pid = client.post("/api/playlists", json={"name": "Mix", "paths": [f"{A}/01.flac", f"{A}/03.flac"]}).json()["id"]
    real = Listening.update_playlist

    def meanwhile(self, pid, **kw):  # a music app puts a song at the top just before this change lands
        self.replace_playlist(pid, [f"{A}/02.flac"] + self.playlist(pid).paths)
        return real(self, pid, **kw)

    monkeypatch.setattr(Listening, "update_playlist", meanwhile)
    client.put(f"/api/playlists/{pid}", json={"remove": [f"{A}/03.flac"]})
    d = client.get("/api/yours", params={"view": "playlist", "id": pid}).json()
    assert names(d) == ["02.flac", "01.flac"]  # took out 01.flac, and kept the song asked to go


def test_favourites_and_plays(client):
    d = client.get("/api/yours").json()
    assert (d["starred"], d["played"], d["playlists"]) == (0, 0, [])
    assert client.post("/api/yours/star", json={"paths": [f"{A}/02.flac", f"{A}/03.flac"]}).json()["starred"] == 2
    assert sorted(names(client.get("/api/yours", params={"view": "starred"}).json())) == ["02.flac", "03.flac"]
    assert client.get("/api/yours/starred", params={"paths": [f"{A}/01.flac", f"{A}/02.flac"]}).json() == {"starred": [f"{A}/02.flac"]}
    client.post("/api/yours/star", json={"paths": [f"{A}/03.flac"], "on": False})
    assert names(client.get("/api/yours", params={"view": "starred"}).json()) == ["02.flac"]
    for p in ("01", "01", "03"):
        client.post("/api/played", json={"path": f"{A}/{p}.flac"})
    most = client.get("/api/yours", params={"view": "most"}).json()
    assert names(most) == ["01.flac", "03.flac"] and most["plays"][f"{A}/01.flac"] == 2
    assert names(client.get("/api/yours", params={"view": "recent"}).json())[0] == "03.flac"
    assert client.post("/api/yours/star", json={"paths": ["../../etc/passwd"]}).status_code == 400


def test_playlists(client):
    pid = client.post("/api/playlists", json={"name": "Road trip", "paths": [f"{A}/03.flac", f"{A}/01.flac"]}).json()["id"]
    d = client.get("/api/yours", params={"view": "playlist", "id": pid}).json()
    assert d["name"] == "Road trip" and names(d) == ["03.flac", "01.flac"]
    client.put(f"/api/playlists/{pid}", json={"name": "Drive", "add": [f"{A}/02.flac"], "remove": [f"{A}/03.flac"]})
    d = client.get("/api/yours", params={"view": "playlist", "id": pid}).json()
    assert d["name"] == "Drive" and names(d) == ["01.flac", "02.flac"]
    (client.music / A / "01.flac").unlink()  # a song deleted outside Codetta is just left out
    assert names(client.get("/api/yours", params={"view": "playlist", "id": pid}).json()) == ["02.flac"]
    assert client.get("/api/yours").json()["playlists"][0]["name"] == "Drive"
    assert client.delete(f"/api/playlists/{pid}").json()["playlists"] == []
    assert client.get("/api/yours", params={"view": "playlist", "id": pid}).status_code == 404


def test_reorder_a_playlist(client):
    songs = [f"{A}/01.flac", f"{A}/02.flac", f"{A}/03.flac", f"{A}/01.flac"]  # a song can be in twice
    pid = client.post("/api/playlists", json={"name": "Mix", "paths": songs}).json()["id"]
    new = [f"{A}/03.flac", f"{A}/01.flac", f"{A}/01.flac", f"{A}/02.flac"]
    assert client.put(f"/api/playlists/{pid}", json={"order": new}).status_code == 200
    assert names(client.get("/api/yours", params={"view": "playlist", "id": pid}).json()) == ["03.flac", "01.flac", "01.flac", "02.flac"]
    # Changed somewhere else meanwhile (a song added in a music app): the page's order is refused, nothing is lost.
    client.put(f"/api/playlists/{pid}", json={"add": [f"{A}/02.flac"]})
    res = client.put(f"/api/playlists/{pid}", json={"order": new})
    assert res.status_code == 409
    assert len(client.get("/api/yours", params={"view": "playlist", "id": pid}).json()["tracks"]) == 5


def test_reorder_keeps_songs_whose_file_is_gone(client):
    pid = client.post("/api/playlists", json={"name": "Mix", "paths": [f"{A}/01.flac", f"{A}/02.flac", f"{A}/03.flac"]}).json()["id"]
    (client.music / A / "02.flac").unlink()
    assert client.put(f"/api/playlists/{pid}", json={"order": [f"{A}/03.flac", f"{A}/01.flac"]}).status_code == 200
    assert names(client.get("/api/yours", params={"view": "playlist", "id": pid}).json()) == ["03.flac", "01.flac"]


def wait_for_index(c, n):
    for _ in range(200):  # the index scans in the background; the catalogue follows it
        if c.get("/api/yours").json()["songs"] >= n:
            return
        time.sleep(0.05)
    raise AssertionError("the library index never caught up")


def test_albums_and_songs_are_only_the_tagged_ones(tmp_path):
    music = tmp_path / "music"
    engine = MetadataEngine()
    files = {  # path: tags
        "Radiohead/In Rainbows/01.flac": {"title": "15 Step", "artist": "Radiohead", "album": "In Rainbows",
                                          "albumartist": "Radiohead", "date": "2007", "tracknumber": "1"},
        "Radiohead/In Rainbows/CD2/01.flac": {"title": "MK 1", "artist": "Radiohead", "album": "In Rainbows",
                                              "albumartist": "Radiohead", "date": "2007", "tracknumber": "1", "discnumber": "2"},
        "Björk/Vespertine/01.flac": {"title": "Hidden Place", "artist": "Björk", "album": "Vespertine", "albumartist": "Björk"},
        "Leftovers/no-album-artist.flac": {"title": "Loose", "artist": "Someone", "album": "Some Album", "albumartist": None},  # a song, not an album
        "Leftovers/untagged.flac": {"title": None, "artist": None, "album": None, "albumartist": None},  # neither
    }
    for rel, tags in files.items():
        (music / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(FIXTURES_DIR / "sample.flac", music / rel)
        engine.update_tags(music / rel, tags)
    with TestClient(create_app(Settings(music_dir=music, config_dir=tmp_path / "config", auth=False))) as c:
        wait_for_index(c, 4)
        d = c.get("/api/yours").json()
        assert (d["albums"], d["songs"]) == (2, 4)
        assert len(d["recent_albums"]) == 2 and len(d["recent_songs"]) == 4
        albums = c.get("/api/yours", params={"view": "albums"}).json()["albums"]
        # A to Z by album artist; an album with a disc folder opens at the album's own folder.
        assert [(a["artist"], a["name"], a["folder"], a["songs"]) for a in albums] == [
            ("Björk", "Vespertine", "Björk/Vespertine", 1), ("Radiohead", "In Rainbows", "Radiohead/In Rainbows", 2)]
        assert albums[1]["year"] == 2007
        songs = c.get("/api/yours", params={"view": "songs"}).json()
        assert songs["total"] == 4 and {t["tags"]["title"][0] for t in songs["tracks"]} == {"15 Step", "MK 1", "Hidden Place", "Loose"}
        assert all("Leftovers/untagged.flac" != t["path"] for t in songs["tracks"])


def test_genres(tmp_path):
    """Genres come from tagged songs: spelled differently is still one genre, a song can be in several,
    and each genre lists its songs and the albums they're on."""
    music = tmp_path / "music"
    engine = MetadataEngine()
    files = {
        "Radiohead/In Rainbows/01.flac": {"title": "15 Step", "artist": "Radiohead", "album": "In Rainbows",
                                          "albumartist": "Radiohead", "genre": "Alternative Rock"},
        "Radiohead/In Rainbows/02.flac": {"title": "Bodysnatchers", "artist": "Radiohead", "album": "In Rainbows",
                                          "albumartist": "Radiohead", "genre": "Alternative Rock; Electronic"},
        "Björk/Vespertine/01.flac": {"title": "Hidden Place", "artist": "Björk", "album": "Vespertine",
                                     "albumartist": "Björk", "genre": "electronic"},
        "Loose/song.flac": {"title": "Loose", "artist": "Someone", "album": None, "albumartist": None, "genre": "Electronic"},  # a song with no album
        "Loose/untagged.flac": {"title": None, "artist": None, "album": None, "albumartist": None, "genre": "Electronic"},  # not a tagged song: left out
    }
    for rel, tags in files.items():
        (music / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(FIXTURES_DIR / "sample.flac", music / rel)
        engine.update_tags(music / rel, tags)
    with TestClient(create_app(Settings(music_dir=music, config_dir=tmp_path / "config", auth=False))) as c:
        wait_for_index(c, 4)
        d = c.get("/api/yours").json()
        assert d["genres"] == 2 and [g["name"] for g in d["top_genres"]] == ["Electronic", "Alternative Rock"]
        genres = c.get("/api/yours", params={"view": "genres"}).json()["genres"]
        assert [(g["name"], g["songs"], g["albums"]) for g in genres] == [("Electronic", 3, 2), ("Alternative Rock", 2, 1)]
        one = c.get("/api/yours", params={"view": "genre", "genre": "ELECTRONIC"}).json()
        assert one["name"] == "Electronic" and one["total"] == 3
        assert {t["tags"]["title"][0] for t in one["tracks"]} == {"Bodysnatchers", "Hidden Place", "Loose"}
        assert [a["name"] for a in one["albums"]] == ["Vespertine", "In Rainbows"]
        assert c.get("/api/yours", params={"view": "genre", "genre": "Polka"}).status_code == 404
        # How often each genre's songs were played, for sorting by Most played.
        for _ in range(3):
            c.post("/api/played", json={"path": "Radiohead/In Rainbows/01.flac"})
        c.post("/api/played", json={"path": "Björk/Vespertine/01.flac"})
        plays = {g["name"]: g["plays"] for g in c.get("/api/yours", params={"view": "genres"}).json()["genres"]}
        assert plays == {"Alternative Rock": 3, "Electronic": 1}
        assert {g["name"]: g["plays"] for g in c.get("/api/yours").json()["top_genres"]} == plays


@pytest.fixture
def tagged(tmp_path):
    """Two properly tagged albums by one artist (Your music lists only those), in folders of their own."""
    engine = MetadataEngine()
    for album in ("First", "Second"):
        d = tmp_path / "music" / "Björk" / album
        d.mkdir(parents=True)
        for n in (1, 2):
            shutil.copy2(FIXTURES_DIR / "sample.flac", d / f"0{n}.flac")
            engine.update_tags(d / f"0{n}.flac", {"title": f"{album} {n}", "artist": "Björk", "albumartist": "Björk",
                                                  "album": album, "tracknumber": str(n)})
    app = create_app(Settings(music_dir=tmp_path / "music", config_dir=tmp_path / "config"))
    with TestClient(app) as c:
        c.post("/api/auth/setup", json={"username": "owner", "password": PASSWORD})
        for _ in range(100):  # the catalogue comes from the search index, which reads the files in the background
            if len(c.get("/api/yours", params={"view": "albums"}).json()["albums"]) == 2:
                break
            time.sleep(0.05)
        yield c


def test_favourite_artists_and_albums(tagged):
    c = tagged
    fav = lambda **kw: c.post("/api/yours/favourite", json=kw)  # noqa: E731
    d = fav(kind="album", folder="Björk/Second").json()
    assert (d["on"], d["starred_albums"], d["starred_artists"], d["starred"]) == (True, 1, 0, 0)
    # An artist by any spelling of their name: the folder says "Björk", a credit may say "bjork".
    assert fav(kind="artist", name="bjork").json()["starred_artists"] == 1
    hearts = c.post("/api/yours/hearts", json={"artists": ["Björk", "Someone Else", " "],
                                               "folders": ["Björk/First", "Björk/Second", "Björk", "Nope"]}).json()
    assert hearts == {"artists": ["Björk"], "albums": {"Björk/First": False, "Björk/Second": True}, "songs": []}  # "Björk" isn't an album
    c.post("/api/yours/star", json={"paths": ["Björk/First/02.flac"]})
    assert c.post("/api/yours/hearts", json={"songs": ["Björk/First/01.flac", "Björk/First/02.flac"]}).json()["songs"] == ["Björk/First/02.flac"]
    c.post("/api/yours/star", json={"paths": ["Björk/First/02.flac"], "on": False})
    view = c.get("/api/yours", params={"view": "starred"}).json()
    assert [a["name"] for a in view["albums"]] == ["Second"] and view["tracks"] == []  # an album's songs aren't favourite songs
    assert view["artists"] == [{"id": view["artists"][0]["id"], "name": "Björk", "folder": "Björk"}]
    fav(kind="album", folder="Björk/Second", on=False)
    fav(kind="artist", name="Björk", on=False)
    view = c.get("/api/yours", params={"view": "starred"}).json()
    assert (view["albums"], view["artists"]) == ([], [])
    # A folder that isn't a tagged album, or an empty name, says so.
    assert fav(kind="album", folder="Björk").status_code == 404
    assert fav(kind="artist", name="  ").status_code == 422
    assert fav(kind="playlist", name="x").status_code == 422


def test_rename_a_genre(tmp_path):
    """Rename or merge a genre on every song that has it; only that genre changes; undo puts it back."""
    music = tmp_path / "music"
    engine = MetadataEngine()
    files = {
        "A/One/01.flac": {"title": "One", "artist": "A", "album": "One", "albumartist": "A", "genre": "Hip-Hop"},
        "A/One/02.flac": {"title": "Two", "artist": "A", "album": "One", "albumartist": "A", "genre": ["Trap; hip-hop"]},
        "B/Two/01.flac": {"title": "Three", "artist": "B", "album": "Two", "albumartist": "B", "genre": ["Hip Hop", "Hip-Hop"]},
        "B/Two/02.flac": {"title": "Four", "artist": "B", "album": "Two", "albumartist": "B", "genre": "Experimental Hip-Hop"},
        "C/Three/01.flac": {"title": "Five", "artist": "C", "album": "Three", "albumartist": "C", "genre": "Hip Hop"},
    }
    for rel, tags in files.items():
        (music / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(FIXTURES_DIR / "sample.flac", music / rel)
        engine.update_tags(music / rel, tags)
    genre = lambda rel: engine.load_metadata(music / rel).tags.get("genre")  # noqa: E731
    with TestClient(create_app(Settings(music_dir=music, config_dir=tmp_path / "config", auth=False))) as c:
        wait_for_index(c, 5)
        preview = c.post("/api/genres/rename", json={"name": "Hip-Hop", "new_name": "  Hip   Hop "}).json()
        assert (preview["name"], preview["songs"], preview["merging"]) == ("Hip Hop", 3, 2)  # 3 change; 2 already had Hip Hop
        assert genre("A/One/01.flac") == ["Hip-Hop"]  # a preview writes nothing
        done = c.post("/api/genres/rename", json={"name": "Hip-Hop", "new_name": "Hip Hop", "dry_run": False}).json()
        assert done["changed"] == 3 and done["failed"] == 0
        assert genre("A/One/01.flac") == ["Hip Hop"]
        assert genre("A/One/02.flac") == ["Trap; Hip Hop"]
        assert genre("B/Two/01.flac") == ["Hip Hop"]  # had both: now one
        assert genre("B/Two/02.flac") == ["Experimental Hip-Hop"]  # a different genre
        entry = c.get("/api/activity", params={"limit": 1}).json()[0]
        assert "Merged genre “Hip-Hop” into “Hip Hop”" in entry["message"] and entry["can_undo"]
        assert c.post(f"/api/activity/{entry['id']}/undo").status_code == 200
        assert genre("B/Two/01.flac") == ["Hip Hop", "Hip-Hop"] and genre("A/One/02.flac") == ["Trap; hip-hop"]
        assert c.post("/api/genres/rename", json={"name": "Polka", "new_name": "Folk"}).status_code == 404
        assert c.post("/api/genres/rename", json={"name": "Hip-Hop", "new_name": "Rap; Trap"}).status_code == 422
