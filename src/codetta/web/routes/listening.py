"""Listening: stars, ratings, play counts and playlists (kept for music apps and Codetta's own
player), ListenBrainz scrobbling, and plays reported by Codetta's player."""

from __future__ import annotations

from collections import Counter

from fastapi import HTTPException, Query

from codetta.core.library import LibraryPathError
from codetta.core.listenbrainz import ListenBrainzError, Scrobbler
from codetta.core.listening import Listening, moves_in
from codetta.web.common import VERSION, FavouriteIn, GenreRenameIn, HeartsIn, ListenBrainzIn, PlayedIn, PlaylistChangeIn, PlaylistIn, StarIn

LIST_SIZE = 100  # most played / recently played
SONGS_MAX = 10_000  # Your music → Songs lists this many at most (search finds the rest)
PREVIEW = 12  # albums and songs on the Your music overview


def _first(tags: dict, key: str) -> str:
    v = tags.get(key)
    return str((v[0] if isinstance(v, list) and v else v) or "").strip()


def tagged_library(cat) -> dict:
    """Your music's Albums and Songs, from the music apps' catalogue: only what's properly tagged.
    An album needs an album title and an album artist (so leftover tracks and untagged folders
    stay out); a song needs a title and an artist."""
    from posixpath import commonpath, dirname

    from codetta.core.subsonic import sfold

    albums = []
    for a in cat.albums.values():
        if not (_first(a.tags, "album") and _first(a.tags, "albumartist")):
            continue
        paths = [cat.songs[s].path for s in a.songs]
        # Where it opens: the album's folder (its disc folders' parent), or, when copies sit in unrelated
        # folders, the one holding most of it.
        counts = Counter(dirname(p) for p in paths)
        try:
            folder = commonpath(list(counts)) if len(counts) > 1 else next(iter(counts))
        except ValueError:
            folder = ""
        if not folder or folder.count("/") < min(d.count("/") for d in counts) - 1:
            folder = counts.most_common(1)[0][0]
        cover = cat.songs[next((s for s in a.songs if cat.songs[s].path == a.cover), a.songs[0])].track if a.cover else None
        albums.append({"id": a.id, "name": a.name, "artist": a.artist, "year": a.year, "folder": folder, "songs": len(a.songs),
                       "added": int(a.created), "cover": {"path": a.cover, "hash": (cover.get("art") or {}).get("hash")} if a.cover else None,
                       "_sort": (sfold(_first(a.tags, "albumartistsort") or a.artist), a.year or 0, sfold(a.name))})
    albums.sort(key=lambda x: x.pop("_sort"))
    songs = []
    for a in sorted(cat.albums.values(), key=lambda a: (sfold(a.artist), a.year or 0, sfold(a.name))):
        for sid in a.songs:
            s = cat.songs[sid]
            t = s.track.get("tags") or {}
            if _first(t, "title") and _first(t, "artist"):
                songs.append(s)
    return {"albums": albums, "songs": songs, **_genres(albums, songs)}


def _genres(albums: list[dict], songs: list) -> dict:
    """Your music's Genres, from the properly tagged songs: each genre with its songs and the albums
    they're on. "Hip Hop" and "hip hop" are one genre, named the way most songs spell it."""
    from codetta.core.subsonic import _split, sfold

    by_id = {a["id"]: a for a in albums}
    groups: dict[str, dict] = {}
    for s in songs:
        tags = s.track.get("tags") or {}
        values = tags.get("genre") or []
        for g in _split(values if isinstance(values, list) else [values]):
            key = g.casefold()
            grp = groups.setdefault(key, {"spellings": Counter(), "songs": [], "albums": Counter()})
            grp["spellings"][g] += 1
            grp["songs"].append(s)
            if s.album_id in by_id:
                grp["albums"][s.album_id] += 1
    genres, songs_of, albums_of = [], {}, {}
    for key, grp in groups.items():
        name = grp["spellings"].most_common(1)[0][0]
        on = [by_id[aid] for aid, _ in grp["albums"].most_common()]
        covers = [a["cover"] for a in on if a["cover"]][:4]
        genres.append({"name": name, "key": key, "songs": len(grp["songs"]), "albums": len(on), "covers": covers})
        songs_of[key] = grp["songs"]
        albums_of[key] = sorted(on, key=lambda a: (sfold(a["artist"]), a["year"] or 0, sfold(a["name"])))
    genres.sort(key=lambda g: (-g["songs"], sfold(g["name"])))
    for i, g in enumerate(genres):
        g["tone"] = i % 10  # the page's colour for it: neighbours always differ
    return {"genres": genres, "genre_songs": songs_of, "genre_albums": albums_of}


def song_out(s) -> dict:
    return {**s.track, "path": s.path}


def song_meta(tags: dict, duration: float | None) -> dict:
    """What ListenBrainz wants to know about a song, from its tags."""
    def first(key: str) -> str:
        v = tags.get(key)
        return str((v[0] if isinstance(v, list) and v else v) or "").strip()

    return {"artist": first("artist") or first("albumartist"), "title": first("title"), "album": first("album"),
            "recording_mbid": first("musicbrainz_trackid"), "release_mbid": first("musicbrainz_albumid"),
            "artist_mbids": [x for x in (tags.get("musicbrainz_artistid") or []) if x][:10],
            "tracknumber": first("tracknumber").split("/")[0], "duration": duration or 0}


def register(app, shared) -> None:
    settings = shared.settings
    connections = shared.connections
    library = shared.library
    listening = Listening(settings.config_dir / "listening.sqlite3")
    scrobbler = Scrobbler(settings.config_dir, lambda: connections.enabled("listenbrainz"),
                          env_token=settings.listenbrainz_token, version=VERSION,
                          **({"post": shared.listenbrainz_post} if shared.listenbrainz_post else {}))

    def follow_moves(entry: dict) -> None:
        pairs = moves_in(entry.get("undo"))
        if pairs:
            listening.move(pairs)

    shared.activity.listeners.append(follow_moves)
    shared.share(listening=listening, scrobbler=scrobbler, song_meta=song_meta)

    def lb_out() -> dict:
        return {"enabled": connections.enabled("listenbrainz"), "has_token": bool(scrobbler.token),
                "locked": scrobbler.locked, "user_name": scrobbler.user_name, "error": scrobbler.last_error,
                "pending": scrobbler.pending(), "sent": scrobbler.sent}

    @app.get("/api/listenbrainz")
    def get_listenbrainz() -> dict:
        """ListenBrainz scrobbling: is it set up (never the token itself)."""
        return lb_out()

    @app.put("/api/listenbrainz")
    def put_listenbrainz(body: ListenBrainzIn) -> dict:
        token = body.token.strip()
        if token and (len(token) < 20 or any(c.isspace() for c in token) or not token.isprintable()):
            raise HTTPException(422, "That doesn't look like a ListenBrainz user token (listenbrainz.org → Settings).")
        try:
            scrobbler.set_token(token)
        except OSError as exc:
            raise HTTPException(500, f"Could not save to the config folder: {exc}") from exc
        if token and connections.enabled("listenbrainz"):  # off, or offline: nothing leaves the server
            try:
                scrobbler.validate()
                scrobbler.last_error = None
            except ListenBrainzError as exc:
                scrobbler.last_error = str(exc)
        return lb_out()

    @app.post("/api/listenbrainz/test")
    def test_listenbrainz() -> dict:
        shared.require_connection("listenbrainz")
        try:
            scrobbler.validate()
            scrobbler.last_error = None
        except ListenBrainzError as exc:
            scrobbler.last_error = str(exc)
        return lb_out()

    @app.post("/api/played")
    def played(body: PlayedIn) -> dict:
        """Codetta's own player finished (most of) a song: count it, and scrobble it when set up."""
        try:
            target = library.resolve(body.path)
        except (LibraryPathError, ValueError):
            raise HTTPException(400, "That file isn't in your music folder") from None
        if not target.is_file():
            raise HTTPException(404, "No such file")
        known = shared.lib_index.stored([body.path]).get(body.path)
        track = known[2] if known else {}
        tags = track.get("tags") or {}
        if not tags:
            try:
                tags = shared.engine.load_metadata(target).tags
            except Exception:  # noqa: BLE001 - count it anyway
                tags = {}
        from codetta.core.subsonic import artist_id, fingerprint, make_id
        album_key = (f"mb\x1f{tags['musicbrainz_albumid'][0].lower()}" if tags.get("musicbrainz_albumid") else None)
        also = [("r", artist_id((tags.get("albumartist") or tags.get("artist") or ["Unknown artist"])[0]))]
        if album_key:
            also.append(("a", make_id("a", album_key)))
        listening.played(body.path, fp=fingerprint(tags, track.get("duration") or 0), also=also)
        scrobbler.listened(song_meta(tags, track.get("duration")), player="Codetta")
        return {"ok": True}

    # --- Your music: favourites, most and recently played, playlists (the same ones music apps see) ----

    def existing(paths: list[str]) -> list[str]:
        out = []
        for p in paths:
            try:
                if library.resolve(p).is_file():
                    out.append(p)
            except (LibraryPathError, ValueError):
                continue
        return out

    def checked(paths: list[str]) -> list[str]:
        good = existing(list(dict.fromkeys(paths)))
        if len(good) != len(set(paths)):
            raise HTTPException(400, "Some of those files aren't in your music folder")
        return paths

    memo: dict = {}

    def library_now() -> dict:
        """Albums and songs as the catalogue has them now (worked out once per catalogue)."""
        try:
            cat = shared.music_catalog.get()
        except Exception:  # noqa: BLE001 - Your music still shows lists and playlists
            return {"albums": [], "songs": [], "genres": [], "genre_songs": {}, "genre_albums": {}}
        if memo.get("cat") is not cat:
            memo["cat"], memo["lib"] = cat, tagged_library(cat)
        return memo["lib"]

    def albums_by_folder() -> dict[str, list[str]]:
        """Each tagged album's folder -> its album IDs (a folder can hold more than one album)."""
        lib = library_now()
        if memo.get("folders_of") is not lib:
            by: dict[str, list[str]] = {}
            for a in lib["albums"]:
                by.setdefault(a["folder"], []).append(a["id"])
            memo["folders_of"], memo["by_folder"] = lib, by
        return memo["by_folder"]

    def starred_ids(kind: str) -> list[str]:
        """Favourite albums ("a") or artists ("r"), the newest first."""
        marks = listening.marks().get(kind, {})
        return [k for k, m in sorted(marks.items(), key=lambda kv: -(kv[1].starred or 0)) if m.starred]

    def favourite_albums() -> list[dict]:
        by_id = {a["id"]: a for a in library_now()["albums"]}
        return [by_id[i] for i in starred_ids("a") if i in by_id]

    def favourite_artists() -> list[dict]:
        """Favourite artists with their name as the library spells it, and their folder when they have one."""
        from codetta.core.artists import top_folders
        from codetta.core.subsonic import read_id

        try:
            known = shared.music_catalog.get().artists
        except Exception:  # noqa: BLE001 - names from folders (or the ID itself) still work
            known = {}
        folders = top_folders(settings.music_dir)
        out = []
        for aid in starred_ids("r"):
            try:
                folded = read_id(aid)[1]  # an artist's ID holds their name's search form ("frank ocean")
            except Exception:  # noqa: BLE001 - not an ID this server made
                continue
            folder = folders.get(folded)
            name = known[aid].name if aid in known else folder or folded
            out.append({"id": aid, "name": name, "folder": folder})
        return out

    def summary() -> dict:
        songs = listening.marks().get("s", {})
        lists = [{"id": pl.id, "name": pl.name, "tracks": len(pl.paths), "changed": pl.changed, "first": pl.paths[0] if pl.paths else None}
                 for pl in listening.playlists()]
        return {"starred": sum(1 for m in songs.values() if m.starred), "played": sum(1 for m in songs.values() if m.plays),
                "starred_albums": len(favourite_albums()), "starred_artists": len(starred_ids("r")), "playlists": lists}

    @app.get("/api/yours")
    def yours(view: str = Query("", max_length=20), id: int = Query(0, ge=0),
              genre: str = Query("", max_length=300)) -> dict:
        """Your music: the overview (counts and playlists), or one list as tracks: "starred",
        "most" (played), "recent" (played), "playlist" (``id``), "genres", or one "genre" (``genre``)."""
        shared.require_library()
        songs = listening.marks().get("s", {})

        def genres_with_plays(lib: dict, covers: int = 4) -> list[dict]:
            """Every genre with how often its songs were played (for sorting by Most played)."""
            return [{**g, "covers": g["covers"][:covers],
                     "plays": sum(songs[s.path].plays for s in lib["genre_songs"][g["key"]] if s.path in songs)}
                    for g in lib["genres"]]

        if view in ("", "albums", "songs", "genres", "genre"):
            lib = library_now()
            if view == "":
                newest = sorted(lib["songs"], key=lambda s: -s.mtime)[:PREVIEW]
                return {**summary(), "albums": len(lib["albums"]), "songs": len(lib["songs"]),
                        "recent_albums": sorted(lib["albums"], key=lambda a: -a["added"])[:PREVIEW],
                        "recent_songs": [song_out(s) for s in newest],
                        # every genre (one cover each), so the page can sort them any way and show the first few
                        "genres": len(lib["genres"]), "top_genres": genres_with_plays(lib, covers=1)}
            if view == "albums":
                return {"name": "Albums", "albums": lib["albums"], "tracks": []}
            if view == "genres":
                return {"name": "Genres", "genres": genres_with_plays(lib), "tracks": []}
            if view == "genre":
                key = genre.strip().casefold()
                match = next((g for g in lib["genres"] if g["key"] == key), None)
                if match is None:
                    raise HTTPException(404, "No songs have that genre any more")
                found = lib["genre_songs"][key]
                shown = found[:SONGS_MAX]
                return {"name": match["name"], "albums": lib["genre_albums"][key], "tracks": [song_out(s) for s in shown],
                        "total": len(found), "plays": {s.path: songs[s.path].plays for s in shown if s.path in songs},
                        "starred": [s.path for s in shown if s.path in songs and songs[s.path].starred]}
            shown = lib["songs"][:SONGS_MAX]
            return {"name": "Songs", "tracks": [song_out(s) for s in shown], "total": len(lib["songs"]),
                    "plays": {s.path: songs[s.path].plays for s in shown if s.path in songs},
                    "starred": [s.path for s in shown if s.path in songs and songs[s.path].starred]}
        extra = {}
        if view == "starred":
            paths = [p for p, m in sorted(songs.items(), key=lambda kv: -(kv[1].starred or 0)) if m.starred]
            name = "Favourites"
            extra = {"albums": favourite_albums(), "artists": favourite_artists()}
        elif view == "most":
            paths = [p for p, m in sorted(songs.items(), key=lambda kv: (-kv[1].plays, -(kv[1].last_played or 0))) if m.plays][:LIST_SIZE]
            name = "Most played"
        elif view == "recent":
            paths = [p for p, m in sorted(songs.items(), key=lambda kv: -(kv[1].last_played or 0)) if m.last_played][:LIST_SIZE]
            name = "Recently played"
        elif view == "playlist":
            pl = listening.playlist(id)
            if pl is None:
                raise HTTPException(404, "That playlist is gone")
            paths, name = pl.paths, pl.name
        else:
            raise HTTPException(404, "Nothing here")
        paths = existing(paths)
        plays = {p: songs[p].plays for p in paths if p in songs}
        starred = [p for p in paths if p in songs and songs[p].starred]
        return {"name": name, "tracks": [t.model_dump() for t in shared.tracks_out(paths)], "plays": plays, "starred": starred, **extra}

    @app.get("/api/yours/starred")
    def starred_paths(paths: list[str] = Query(default=[], max_length=2000)) -> dict:
        """Which of these songs are favourites (for the heart on a folder's rows)."""
        songs = listening.marks().get("s", {})
        return {"starred": [p for p in paths if p in songs and songs[p].starred]}

    @app.post("/api/yours/star")
    def star(body: StarIn) -> dict:
        """Add songs to (or take them out of) your favourites: the same stars music apps show."""
        listening.star("s", checked(body.paths), body.on)
        return summary()

    @app.post("/api/yours/favourite")
    def favourite(body: FavouriteIn) -> dict:
        """Favourite an artist (by name) or an album (by its folder), or stop: the same stars music apps
        show for artists and albums."""
        from codetta.core.subsonic import artist_id

        if body.kind == "artist":
            name = body.name.strip()
            if not name:
                raise HTTPException(422, "Which artist?")
            listening.star("r", [artist_id(name)], body.on)
        else:
            ids = albums_by_folder().get(body.folder)
            if not ids:
                raise HTTPException(404, "This folder isn't an album Codetta knows yet: its songs need an album title and an album artist")
            listening.star("a", ids, body.on)
        return {"on": body.on, **summary()}

    @app.post("/api/yours/hearts")
    def hearts(body: HeartsIn) -> dict:
        """Which of these artists and songs are favourites, and for each folder that's an album, whether it is."""
        from codetta.core.subsonic import artist_id

        marks = listening.marks()
        artists, albums, songs = marks.get("r", {}), marks.get("a", {}), marks.get("s", {})
        on = lambda m: bool(m and m.starred)  # noqa: E731
        by_folder = albums_by_folder() if body.folders else {}
        return {"artists": [n for n in body.artists if n.strip() and on(artists.get(artist_id(n.strip())))],
                "albums": {f: any(on(albums.get(i)) for i in by_folder[f]) for f in body.folders if f in by_folder},
                "songs": [p for p in body.songs if on(songs.get(p))]}

    apply_per_file = shared.later("apply_per_file")  # routes/activity.py

    @app.post("/api/genres/rename")
    def rename_genre(body: GenreRenameIn) -> dict:
        """Rename a genre on every song in the library that has it, or merge it into a genre that
        already exists. Only that genre changes in each song's tag. ``dry_run`` (the default) counts
        the songs; otherwise it writes, as one undoable Activity entry."""
        from codetta.core.genres import check_name, rename_in
        from codetta.core.subsonic import _split

        shared.require_library()
        try:
            new = check_name(body.new_name)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        old = body.name.strip()
        if not shared.lib_index.status().ready:
            raise HTTPException(409, "Codetta is still reading your library. Try again in a moment.")
        plan, examples = {}, []
        for path, track in shared.lib_index.iter_tracks():
            values = (track.get("tags") or {}).get("genre") or []
            values = values if isinstance(values, list) else [values]
            renamed = rename_in(values, old, new)
            if renamed is not None and renamed != values:
                plan[path] = {"genre": renamed or None}
                if len(examples) < 5:
                    examples.append({"path": path, "old": "; ".join(values), "new": "; ".join(renamed)})
        if not plan and old.casefold() != new.casefold():
            raise HTTPException(404, "No songs have that genre any more.")
        others = 0  # songs that already have the new name: they join up with the renamed ones
        if old.casefold() != new.casefold():
            others = sum(1 for _, track in shared.lib_index.iter_tracks()
                         if new.casefold() in {g.casefold() for g in _split(list((track.get("tags") or {}).get("genre") or []))})
        out = {"name": new, "songs": len(plan), "merging": others, "examples": examples}
        if body.dry_run or not plan:
            return out
        # The index counted; the files themselves decide (one may have changed outside Codetta since).
        from codetta.core.engine import MetadataError
        from codetta.core.library import LibraryPathError as _PathError
        for path in list(plan):
            try:
                values = shared.engine.load_metadata(library.resolve(path)).tags.get("genre") or []
            except (MetadataError, _PathError, OSError):
                continue  # apply_per_file reports it
            renamed = rename_in(values, old, new)
            if renamed is None or renamed == values:
                del plan[path]
            else:
                plan[path] = {"genre": renamed or None}
        if not plan:
            return {**out, "songs": 0, "changed": 0, "failed": 0, "errors": []}
        what = f"Merged genre “{old}” into “{new}”" if others else f"Renamed genre “{old}” to “{new}”"
        done, failed = apply_per_file(plan, f"{what}: {len(plan)} song{'s' if len(plan) != 1 else ''}")
        return {**out, "changed": len(done), "failed": len(failed), "errors": failed[:20]}

    @app.post("/api/playlists")
    def new_playlist(body: PlaylistIn) -> dict:
        pid = listening.create_playlist(body.name.strip() or "New playlist", checked(body.paths))
        return {"id": pid, **summary()}

    @app.put("/api/playlists/{pid}")
    def change_playlist(pid: int, body: PlaylistChangeIn) -> dict:
        """Rename, add songs to the end, or take songs out (every copy of them)."""
        pl = listening.playlist(pid)
        if pl is None:
            raise HTTPException(404, "That playlist is gone")
        if body.order is not None:
            shown = existing(pl.paths)  # the page never sees songs whose file is gone: they keep their place at the end
            if Counter(body.order) != Counter(shown):
                raise HTTPException(409, "This playlist changed somewhere else (a music app?). Here it is as it is now: try again.")
            missing = Counter(pl.paths) - Counter(shown)
            listening.replace_playlist(pid, body.order + list(missing.elements()), name=body.name)
            return summary()
        gone = set(body.remove)
        drop = [i for i, p in enumerate(pl.paths) if p in gone]
        listening.update_playlist(pid, name=body.name, add=checked(body.add), remove=drop)
        return summary()

    @app.delete("/api/playlists/{pid}")
    def delete_playlist(pid: int) -> dict:
        if not listening.delete_playlist(pid):
            raise HTTPException(404, "That playlist is gone")
        return summary()
