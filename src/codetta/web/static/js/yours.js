// Your music: favourites, most and recently played, your albums, songs and genres (only the properly
// tagged ones), and playlists, shown like folders so playing, selecting and editing work as everywhere else. The same stars, plays and playlists your music apps
// see (kept by the server in listening.sqlite3); nothing here changes your files.
// Part of Codetta's page; app.js is the entry point (see the note at its top).

import { $, ask, drawInBatches, fitCover, h, icon, setKids } from "./dom.js";
import { api } from "./api.js";
import { els, first, fmtDuration, plural, state, toast } from "./state.js";
import { SEARCH, YOURS, fold, folderCache, hashFor, loadFolder, navigate, visibleTracks } from "./browse.js";
import { openToolsMenu, popMenu, renderFolderHead, renderFolders, renderTracks } from "./tools.js";
import { togglePlay } from "./player.js";
import { currentLanguage, t as tr } from "./i18n.js";
import { markSongs } from "./hearts.js";
import { artistAvatar } from "./artists.js";

export const yoursKey = (view = "", id = "") => YOURS + (view === "playlist" || view === "genre" ? `${view}:${id}` : view);
const parse = (key) => {
  const at = key.indexOf(":"); // a genre's name may have ":" in it: only the first one separates
  const view = at < 0 ? key.slice(1) : key.slice(1, at);
  const rest = at < 0 ? "" : key.slice(at + 1);
  return { view, id: Number(rest) || 0, genre: rest };
};
const crumbs = () => [{ name: "Library", path: "" }, { name: "Your music", path: YOURS }]; // a function: YOURS isn't there yet while modules load

/** The folder-shaped answer browse.js shows for a Your music "path". */
export async function fetchYours(path) {
  const { view, id, genre } = parse(path);
  if (!view) {
    const d = await api("GET", "/api/yours");
    yours.summary = d;
    return { path, name: "Your music", breadcrumbs: crumbs(), folders: [], tracks: [], skipped: 0, yours: { view: "", ...d } };
  }
  const extra = view === "playlist" ? `&id=${id}` : view === "genre" ? `&genre=${encodeURIComponent(genre)}` : "";
  const d = await api("GET", `/api/yours?view=${encodeURIComponent(view)}${extra}`);
  if (view === "albums") {
    return { path, name: d.name, breadcrumbs: [...crumbs(), { name: d.name, path }], folders: [], tracks: [], skipped: 0,
      yours: { view, albums: d.albums } };
  }
  if (view === "genres") {
    return { path, name: d.name, breadcrumbs: [...crumbs(), { name: d.name, path }], folders: [], tracks: [], skipped: 0,
      yours: { view, genres: d.genres } };
  }
  if (view === "genre") {
    const all = yoursKey("genres");
    return { path, name: d.name, breadcrumbs: [...crumbs(), { name: "Genres", path: all }, { name: d.name, path }], folders: [],
      tracks: d.tracks, skipped: 0, yours: { view, genre: d.name, albums: d.albums, plays: d.plays, starred: d.starred, total: d.total } };
  }
  return { path, name: d.name, breadcrumbs: [...crumbs(), { name: d.name, path }], folders: [], tracks: d.tracks, skipped: 0,
    yours: { view, id, plays: d.plays, starred: d.starred, total: d.total, albums: d.albums || [], artists: d.artists || [] } };
}

export const yours = { summary: null };

async function summary() {
  if (!yours.summary) {
    try { yours.summary = await api("GET", "/api/yours"); } catch { yours.summary = { starred: 0, played: 0, playlists: [] }; }
  }
  return yours.summary;
}

/** A heart was tapped somewhere (hearts.js): Your music's counts and lists are out of date. */
export function favouritesChanged(d) {
  changed(d);
}

/** Something changed: forget what's cached, and redraw if Your music is on screen. */
function changed(d, { reload = true } = {}) {
  if (d && d.playlists) yours.summary = d;
  for (const key of [...folderCache.keys()]) if (key.startsWith(YOURS)) folderCache.delete(key);
  if (reload && state.path.startsWith(YOURS)) loadFolder(state.path, { keepScroll: true });
}

// ---- The head and the overview ---------------------------------------------------------------------

export function yoursHead(f) {
  const y = f.yours;
  if (!y.view) {
    return h("div", { class: "yours-head" },
      h("h1", {}, "Your music"),
      h("p", {}, "Favourites, plays, your albums, songs and genres, and playlists, shared with your music apps."));
  }
  if (y.view === "genres") {
    const n = y.genres.length;
    return h("div", { class: "yours-head" },
      h("div", { class: "yours-title-row" }, h("h1", {}, f.name), n ? genreSortControls() : null),
      h("p", {}, n ? `${plural(n, "genre")} · ${genreOrderLine()}` : NO_GENRES));
  }
  if (y.view === "genre") {
    const n = f.tracks.length;
    const songs = y.total > n ? `The first ${n.toLocaleString()} of ${y.total.toLocaleString()} songs` : plural(n, "song");
    return h("div", { class: "yours-head" }, h("h1", { dir: "auto", translate: "no" }, f.name),
      h("p", {}, y.albums.length ? `${songs} · ${plural(y.albums.length, "album")}` : songs),
      h("div", { class: "yours-tools" },
        h("button", { class: "btn", type: "button", title: "Rename this genre on every song, or merge it into another",
          onclick: (e) => renameGenre(f.name, e.currentTarget) }, icon("rename"), "Rename")),
      genreBio(f.name));
  }
  if (y.view === "albums" || y.view === "songs") {
    const n = y.view === "albums" ? y.albums.length : f.tracks.length;
    const line = y.view === "albums"
      ? (n ? plural(n, "album") : NO_ALBUMS)
      : !n ? NO_SONGS
      : y.total > n ? `The first ${n.toLocaleString()} of ${y.total.toLocaleString()} songs. Search to find the others.` : plural(n, "song");
    return h("div", { class: "yours-head" },
      h("div", { class: "yours-title-row" }, h("h1", {}, f.name), n ? viewToggle(y.view) : null),
      h("p", {}, line));
  }
  if (y.view === "starred") {
    const parts = [[y.artists.length, "artist"], [y.albums.length, "album"], [f.tracks.length, "song"]].filter(([k]) => k).map(([k, w]) => plural(k, w));
    return h("div", { class: "yours-head" }, h("h1", {}, f.name),
      h("p", {}, parts.length ? parts.join(" · ") : "No favourites yet. Tap the ♥ on an album's page or next to a song."));
  }
  const n = f.tracks.length;
  const tools = [];
  if (y.view === "playlist") {
    if (ro.id !== y.id) ro.on = false; // another playlist: reordering starts off
    const filtered = !!state.filter || state.tagFilters.length > 0;
    tools.push(h("button", { class: `btn${ro.on ? " primary" : ""}`, type: "button", disabled: n < 2 || (filtered && !ro.on),
      title: filtered ? "Clear the search box and tag filter to reorder" : "Drag songs into a new order",
      onclick: () => { ro.on = !ro.on; ro.id = y.id; renderFolderHead(); renderTracks(); } }, icon("grip"), ro.on ? "Done" : "Reorder"));
    tools.push(h("button", { class: "btn", type: "button", onclick: () => renamePlaylist(y.id, f.name) }, icon("rename"), "Rename"),
      h("button", { class: "btn danger", type: "button", onclick: () => deletePlaylist(y.id, f.name) }, icon("trash"), "Delete"));
  }
  return h("div", { class: "yours-head" },
    h("h1", { dir: "auto" }, f.name),
    h("p", {}, n ? plural(n, "song") : y.view === "playlist" ? "This playlist is empty. Select songs anywhere and use Add to…" : "Nothing played yet."),
    tools.length ? h("div", { class: "yours-tools" }, tools) : null);
}

// ---- A genre's bio, from Wikipedia (the Wikipedia connection) ------------------------------------------

const bioCache = new Map(); // genre + language -> the /api/genres/info answer (or a Promise of it)

/** Forget a genre's answers in every language (your own text is the same in all of them). */
function forgetGenre(name) {
  const prefix = `${name.toLowerCase()}\u001f`;
  for (const k of [...bioCache.keys()]) if (k.startsWith(prefix)) bioCache.delete(k);
}

function genreInfo(name) {
  const key = `${name.toLowerCase()}\u001f${currentLanguage()}`;
  if (!bioCache.has(key)) {
    const p = api("GET", `/api/genres/info?name=${encodeURIComponent(name)}&lang=${encodeURIComponent(currentLanguage())}`)
      .then((d) => { bioCache.set(key, d); return d; })
      .catch(() => { bioCache.delete(key); return null; });
    bioCache.set(key, p);
    if (bioCache.size > 200) bioCache.delete(bioCache.keys().next().value);
  }
  return bioCache.get(key);
}

/** The bio under a genre's title, filled in when it arrives (the same look as an artist's): your own text
 * when you've written one (kept on this server), else Wikipedia's. A link below writes or edits yours. */
let draft = null; // { name, text, d }: a text being written survives the head being drawn again

function genreBio(name) {
  const slot = h("div", { class: "artist-extra genre-bio" });
  const key = `${name.toLowerCase()}\u001f${currentLanguage()}`;
  let editing = false;
  const fill = (d) => {
    if (editing) return;
    slot.classList.remove("bio-open");
    const own = d?.own || "";
    const wiki = d?.bio || null;
    const showOwn = !!own && !(d?.wiki && wiki); // yours, unless you switched back to Wikipedia's (and there is one)
    const bio = showOwn ? null : wiki;
    const text = showOwn ? own : (wiki?.text || "");
    const link = (label, run) => h("button", { class: "link-btn", type: "button", onclick: run }, label);
    const links = !own ? [link("Write your own text for this genre", () => edit(d))]
      : showOwn ? [link("Edit your text", () => edit(d)), wiki ? link("Switch back to Wikipedia", () => use(d, true)) : null]
      : [link("Switch to your own text", () => use(d, false)), link("Edit your text", () => edit(d))];
    setKids(slot,
      text ? h("div", { class: "artist-bio" },
        h("p", { class: `artist-bio-text${showOwn ? " own" : ""}`, dir: "auto", lang: bio ? bio.lang : null }, text),
        h("p", { class: "artist-bio-foot" },
          h("button", { class: "link-btn artist-bio-more", type: "button", onclick: (e) => {
            const open = slot.classList.toggle("bio-open");
            e.currentTarget.textContent = open ? "Less" : "More";
          } }, "More"),
          " · ", bio ? h("a", { href: bio.url, target: "_blank", rel: "noopener noreferrer" }, "From Wikipedia")
            : h("span", {}, "Your own text"))) : null,
      h("p", { class: "genre-own-link" }, links.filter(Boolean).flatMap((b, i) => (i ? [" · ", b] : [b]))));
    // "More" only when the text is cut off (a short text of your own fits whole).
    requestAnimationFrame(() => {
      const p = slot.querySelector(".artist-bio-text");
      if (p && !slot.classList.contains("bio-open") && p.scrollHeight <= p.clientHeight + 1) {
        const more = slot.querySelector(".artist-bio-more");
        if (more) { more.nextSibling?.remove(); more.remove(); } // and its " · "
        slot.classList.add("bio-open"); // shown whole, with your line breaks
      }
    });
  };
  /** Show Wikipedia's text (true) or yours (false); yours is kept either way. */
  const use = async (d, wiki) => {
    try {
      const r = await api("PUT", "/api/genres/info", { name, wiki });
      const next = { ...d, own: r.own, wiki: r.wiki };
      forgetGenre(name);
      bioCache.set(key, next);
      fill(next);
    } catch (err) { toast(err.message, "error"); }
  };
  const edit = (d, text = null) => {
    editing = true;
    const own = d?.own || "";
    const box = h("textarea", { class: "genre-own-input", rows: "6", maxlength: "5000", dir: "auto",
      "aria-label": `Your text for ${name}`, placeholder: "What this genre means to you, its history, artists to start with…" });
    box.value = text ?? (own || d?.bio?.text || "");
    draft = { name, text: box.value, d };
    box.addEventListener("input", () => { if (draft?.name === name) draft.text = box.value; });
    const done = () => { editing = false; draft = null; forgetGenre(name); genreInfo(name).then(fill); };
    const save = async (text, btn) => {
      btn.disabled = true;
      try {
        await api("PUT", "/api/genres/info", { name, text });
        toast(text.trim() ? "Saved your text" : "Removed your text", "success");
        done();
      } catch (err) { toast(err.message, "error"); btn.disabled = false; }
    };
    setKids(slot, h("div", { class: "genre-own-edit" }, box,
      h("p", { class: "hint" }, "Only you see this: it's kept on your Codetta server, never sent anywhere."),
      h("div", { class: "inbox-settings-actions" },
        own ? h("button", { class: "btn", type: "button", onclick: (e) => save("", e.currentTarget) }, "Remove your text") : null,
        h("button", { class: "btn", type: "button", onclick: () => { editing = false; draft = null; fill(d); } }, "Cancel"),
        h("button", { class: "btn primary", type: "button", onclick: (e) => save(box.value, e.currentTarget) }, "Save"))));
    if (text == null) box.focus();
  };
  if (draft?.name === name) { edit(draft.d, draft.text); return slot; }
  draft = null; // another genre: a text left unsaved is dropped
  const known = bioCache.get(key);
  if (known && !(known instanceof Promise)) fill(known);
  else { fill(null); genreInfo(name).then(fill); }
  return slot;
}

// ---- Albums and songs: grid (a streaming app's shelf) or list (easier to scan and search) -------------

const NO_ALBUMS = "Albums show up here once their songs have an album title and an album artist. Find in MusicBrainz fills those in.";
const NO_SONGS = "Songs show up here once they have a title and an artist.";
const NO_GENRES = "Genres show up here once your songs have a genre tag. Find in MusicBrainz can fill it in.";
const VIEW_KEYS = { albums: "codetta-yours-albums", songs: "codetta-yours-songs" };

/** "grid" or "list" for Albums or Songs (this browser remembers it). Albums start as a grid, songs as a list. */
export function yoursView(section) {
  try {
    const v = localStorage.getItem(VIEW_KEYS[section]);
    if (v === "grid" || v === "list") return v;
  } catch { /* private mode */ }
  return section === "albums" ? "grid" : "list";
}

function setYoursView(section, v) {
  try { localStorage.setItem(VIEW_KEYS[section], v); } catch { /* private mode */ }
  renderFolderHead(); renderFolders(); renderTracks();
}

const LABELS = { albums: { grid: "Show albums as a grid", list: "Show albums as a list" },
  songs: { grid: "Show songs as a grid", list: "Show songs as a list" } };

/** Two icons side by side, the chosen one lit in Codetta's colour. */
function viewToggle(section) {
  return h("div", { class: "view-toggle", role: "group", "aria-label": section === "albums" ? "Show albums as" : "Show songs as" },
    ["grid", "list"].map((v) => h("button", {
      type: "button", class: "icon-btn", title: v === "grid" ? "Grid" : "List",
      "aria-label": LABELS[section][v],
      "aria-pressed": String(yoursView(section) === v), onclick: () => setYoursView(section, v),
    }, icon(v === "grid" ? "grid" : "rows"))));
}

const artImg = (path, hash) => fitCover(h("img", { src: `/api/art?path=${encodeURIComponent(path)}${hash ? `&v=${hash}` : ""}`,
  alt: "", loading: "lazy", decoding: "async", onerror: (e) => e.currentTarget.replaceWith(icon("note")) }));
const albumArt = (a) => (a.cover ? artImg(a.cover.path, a.cover.hash) : icon("note"));
const songArt = (t) => (t.art ? artImg(t.path, t.art.hash) : icon("note"));
const albumMeta = (a) => [a.artist, a.year].filter(Boolean).join(" · ");
const songTitle = (t) => first(t, "title") || t.name;
const songMeta = (t) => [first(t, "artist"), first(t, "album")].filter(Boolean).join(" · ");

const albumCard = (a) => h("a", { class: "folder yours-card", href: hashFor(a.folder), "data-path": a.folder, title: a.name },
  h("span", { class: "folder-cover" }, albumArt(a)),
  h("span", { class: "folder-text" }, h("span", { class: "folder-name", dir: "auto", translate: "no" }, a.name),
    h("span", { class: "folder-meta", dir: "auto", translate: "no" }, albumMeta(a))));

const albumRow = (a) => h("a", { class: "yours-row", href: hashFor(a.folder), "data-path": a.folder },
  h("span", { class: "yours-thumb" }, albumArt(a)),
  h("span", { class: "yours-row-text" }, h("span", { class: "yours-row-name", dir: "auto", translate: "no" }, a.name),
    h("span", { class: "yours-row-meta", dir: "auto", translate: "no" }, a.artist)),
  h("span", { class: "yours-row-end" }, [a.year, plural(a.songs, "song")].filter(Boolean).join(" · ")));

const songCard = (t, list) => h("button", { class: "folder yours-card yours-song", type: "button", "data-path": t.path,
  title: songTitle(t), onclick: () => togglePlay(t, list) },
  h("span", { class: "folder-cover" }, songArt(t), h("span", { class: "yours-play" }, icon("play"))),
  h("span", { class: "folder-text" }, h("span", { class: "folder-name", dir: "auto", translate: "no" }, songTitle(t)),
    h("span", { class: "folder-meta", dir: "auto", translate: "no" }, first(t, "artist"))));

const songRow = (t, list) => h("button", { class: "yours-row yours-song", type: "button", "data-path": t.path, onclick: () => togglePlay(t, list) },
  h("span", { class: "yours-thumb" }, songArt(t), h("span", { class: "yours-play" }, icon("play"))),
  h("span", { class: "yours-row-text" }, h("span", { class: "yours-row-name", dir: "auto", translate: "no" }, songTitle(t)),
    h("span", { class: "yours-row-meta", dir: "auto", translate: "no" }, songMeta(t))),
  h("span", { class: "yours-row-end" }, t.duration ? fmtDuration(t.duration) : ""));

/** A genre: a coloured tile with its name, and one of its albums' covers tipped into the corner, so
 * genres don't look like albums. The server picks the colour (neighbours in the list always differ). */
const genreCard = (g) => {
  const cover = (g.covers || [])[0];
  return h("a", { class: "folder yours-card yours-genre", href: hashFor(yoursKey("genre", g.name)),
    "data-path": yoursKey("genre", g.name), title: g.name },
    h("span", { class: "folder-cover genre-tile", "data-tone": String(g.tone ?? 0) },
      h("span", { class: "genre-name", dir: "auto", translate: "no" }, g.name),
      cover ? h("img", { class: "genre-art", src: `/api/art?path=${encodeURIComponent(cover.path)}${cover.hash ? `&v=${cover.hash}` : ""}`,
        alt: "", loading: "lazy", decoding: "async", onerror: (e) => e.currentTarget.remove() }) : null),
    h("span", { class: "folder-text" },
      h("span", { class: "folder-meta" }, g.albums ? `${plural(g.songs, "song")} · ${plural(g.albums, "album")}` : plural(g.songs, "song"))));
};

// ---- Renaming a genre (or merging it into another) ---------------------------------------------------

/** Rename a genre on every song that has it. Typing shows how many songs change, and whether the new
 * name is a genre that already exists (then the two become one). Undoable from Activity. */
async function renameGenre(name, button) {
  const input = h("input", { type: "text", value: name, maxlength: "200", autocomplete: "off", spellcheck: "false", dir: "auto" });
  const note = h("p", { class: "hint rename-genre-note", "aria-live": "polite" });
  let timer = null, last = null;
  const preview = async () => {
    const want = input.value.trim();
    const ok = $("#confirm-ok");
    if (!want || want === name) { note.textContent = ""; ok.disabled = !want || want === name; return; }
    try {
      const d = await api("POST", "/api/genres/rename", { name, new_name: want });
      if (input.value.trim() !== want) return; // typed on meanwhile
      last = d;
      note.replaceChildren(...[h("strong", {}, `${plural(d.songs, "song")}: “${name}” → “${d.name}”`),
        d.merging ? h("span", {}, ` ${tr("“{x}” already has {n}: they'll become one genre.", { x: d.name, n: plural(d.merging, "song") })}`) : null]
        .filter(Boolean));
      ok.disabled = !d.songs;
      ok.textContent = tr(d.merging ? "Merge" : "Rename");
    } catch (err) { note.textContent = err.message; ok.disabled = true; }
  };
  input.addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(preview, 250); });
  setTimeout(() => { input.focus(); input.select(); }, 80);
  const confirmed = await ask({ title: "Rename genre",
    message: "Every song with this genre gets the new name. Their other genres stay as they are, and Activity can undo it.",
    details: h("div", {}, h("label", { class: "field" }, h("span", { class: "field-label" }, "New name"), input), note),
    confirmLabel: "Rename" });
  clearTimeout(timer);
  $("#confirm-ok").disabled = false;
  const want = input.value.trim();
  if (!confirmed || !want || want === name) return;
  button.disabled = true;
  button.textContent = tr("Renaming…");
  try {
    const d = await api("POST", "/api/genres/rename", { name, new_name: want, dry_run: false });
    toast(d.failed ? `${plural(d.changed, "song")} renamed, ${d.failed} couldn't be changed`
      : (last?.merging ? `Merged into “${d.name}”: ${plural(d.changed, "song")}` : `Renamed “${name}” to “${d.name}”: ${plural(d.changed, "song")}`),
    d.failed ? "error" : "success");
    // Your music reads the files again in a moment: wait until it lists the new name and not the old one.
    const caughtUp = (list) => list.some((g) => g.name.toLowerCase() === d.name.toLowerCase())
      && (name.toLowerCase() === d.name.toLowerCase() || !list.some((g) => g.name.toLowerCase() === name.toLowerCase()));
    for (let i = 0; i < 30; i++) {
      try { if (caughtUp((await api("GET", "/api/yours?view=genres")).genres)) break; } catch { /* try again */ }
      await new Promise((r) => setTimeout(r, 500));
    }
    changed(null, { reload: false });
    navigate(yoursKey("genre", d.name));
  } catch (err) {
    toast(err.message, "error");
  } finally {
    button.disabled = false;
    setKids(button, icon("rename"), tr("Rename"));
  }
}

// ---- Sorting genres: Most songs (the default), A to Z or Most played, and the other way round ----------

const GENRE_SORT_KEY = "codetta-genre-sort";
const GENRE_SORTS = {
  songs: { label: "Most songs", order: "Most songs first", reversed: "Fewest songs first" },
  az: { label: "A to Z", order: "A to Z", reversed: "Z to A" },
  played: { label: "Most played", order: "Most played first", reversed: "Least played first" },
};

/** How genres are sorted in this browser: { by, reversed, chosen } (chosen: picked from the menu at least once). */
function genreSort() {
  try {
    const v = JSON.parse(localStorage.getItem(GENRE_SORT_KEY) || "null");
    if (v && GENRE_SORTS[v.by]) return { by: v.by, reversed: !!v.reversed, chosen: true };
  } catch { /* private mode, or nothing saved */ }
  return { by: "songs", reversed: false, chosen: false };
}

function setGenreSort(by, reversed) {
  try { localStorage.setItem(GENRE_SORT_KEY, JSON.stringify({ by, reversed })); } catch { /* private mode */ }
  renderFolderHead(); renderFolders();
}

/** ``genres`` in the chosen order. */
function sortGenres(genres) {
  const { by, reversed } = genreSort();
  const bySongs = (a, b) => b.songs - a.songs || fold(a.name).localeCompare(fold(b.name));
  const cmp = by === "az" ? (a, b) => fold(a.name).localeCompare(fold(b.name))
    : by === "played" ? (a, b) => (b.plays || 0) - (a.plays || 0) || bySongs(a, b)
    : bySongs;
  const out = [...genres].sort(cmp);
  return reversed ? out.reverse() : out;
}

/** Each sort's own mark: # for Most songs, "A–Z", and a list with a play button for Most played. */
const sortMark = (by) => (by === "az" ? h("span", { class: "sort-az", "aria-hidden": "true" }, "A–Z") : icon(by === "songs" ? "hash" : "plays"));

/** "Sort by" (the menu: … until a sort is picked, then that sort's mark) and the button that reverses it. */
function genreSortControls() {
  const s = genreSort();
  const now = GENRE_SORTS[s.by];
  const pick = (e) => {
    const menu = h("div", { class: "tools-menu sort-menu", role: "menu" },
      h("div", { class: "tools-head", role: "presentation" }, "Sort genres by"),
      Object.entries(GENRE_SORTS).map(([by, o]) => h("button", {
        class: `tools-item${s.by === by ? " on" : ""}`, type: "button", role: "menuitemradio", "aria-checked": String(s.by === by),
        onclick: () => { menu.remove(); setGenreSort(by, by === s.by ? s.reversed : false); },
      }, sortMark(by), h("span", { class: "sort-label" }, o.label), s.by === by ? icon("check") : null)));
    popMenu(e.currentTarget, menu);
  };
  return h("div", { class: "sort-controls", role: "group", "aria-label": "Sort genres" },
    h("button", { class: "btn small sort-by", type: "button", "aria-haspopup": "menu", title: tr(s.reversed ? now.reversed : now.order),
      onclick: pick }, s.chosen ? sortMark(s.by) : icon("more"), "Sort by"),
    h("button", { class: "icon-btn sort-flip", type: "button", "aria-pressed": String(s.reversed), "aria-label": "Reverse the order",
      title: tr(s.reversed ? now.order : now.reversed), onclick: () => setGenreSort(s.by, !s.reversed) }, icon("swap")));
}

const genreOrderLine = () => { const s = genreSort(); return GENRE_SORTS[s.by][s.reversed ? "reversed" : "order"]; };

/** The overview's Genres: the first few in the chosen order (the biggest first unless you pick another), See all for every one. */
function genreSection(count, items) {
  return h("section", { class: "yours-sec" },
    h("div", { class: "yours-sec-head" },
      h("h2", {}, "Genres"),
      count ? h("span", { class: "yours-sec-count" }, plural(count, "genre")) : null,
      h("span", { class: "spacer" }),
      count ? h("a", { class: "yours-all", href: hashFor(yoursKey("genres")) }, "See all") : null),
    count ? h("div", { class: "yours-sec-subrow" }, h("p", { class: "yours-sec-sub" }, genreOrderLine()), genreSortControls()) : null,
    count ? h("div", { class: "yours-shelf" }, sortGenres(items).slice(0, 12).map(genreCard)) : h("p", { class: "hint yours-empty" }, NO_GENRES));
}

/** One genre's page: its albums on a shelf (the songs are ordinary rows below). */
export function renderYoursGenre(f) {
  const q = fold(state.filter);
  const albums = q ? f.yours.albums.filter((a) => fold(`${a.name} ${a.artist} ${a.year || ""}`).includes(q)) : f.yours.albums;
  setKids(els.folders, albums.length ? h("section", { class: "yours-sec" },
    h("div", { class: "yours-sec-head" }, h("h2", {}, "Albums"), h("span", { class: "yours-sec-count" }, plural(albums.length, "album"))),
    h("div", { class: "yours-shelf yours-genre-albums" }, albums.map(albumCard))) : null);
}

/** A favourite artist (starred in a music app): their picture and name. */
const artistCard = (a) => {
  const href = a.folder ? hashFor(a.folder) : hashFor(SEARCH_KEY(a.name));
  return h("a", { class: "folder yours-card yours-artist", href, "data-path": a.folder || "", title: a.name },
    h("span", { class: "folder-cover yours-artist-pic" }, artistAvatar({ name: a.name, folder: a.folder }, 160)),
    h("span", { class: "folder-text" }, h("span", { class: "folder-name", dir: "auto", translate: "no" }, a.name)));
};
const SEARCH_KEY = (name) => SEARCH + `artist: ${name.replace(/[,;]/g, " ").replace(/\s+/g, " ").trim()}`; // as an artist link does


/** Favourites: artists and albums on shelves of their own (the songs are ordinary rows below). */
export function renderYoursFavourites(f) {
  const q = fold(state.filter);
  const artists = q ? f.yours.artists.filter((a) => fold(a.name).includes(q)) : f.yours.artists;
  const albums = q ? f.yours.albums.filter((a) => fold(`${a.name} ${a.artist} ${a.year || ""}`).includes(q)) : f.yours.albums;
  const shelf = (title, n, word, items, card, cls) => h("section", { class: "yours-sec" },
    h("div", { class: "yours-sec-head" }, h("h2", {}, title), h("span", { class: "yours-sec-count" }, plural(n, word))),
    h("div", { class: ["yours-shelf", cls].join(" ") }, items.map(card)));
  setKids(els.folders,
    artists.length ? shelf("Artists", artists.length, "artist", artists, artistCard, "yours-fav-artists") : null,
    albums.length ? shelf("Albums", albums.length, "album", albums, albumCard, "yours-genre-albums") : null);
}

/** One part of the overview: a title, how many, See all and the toggle on one line, then a few of the newest. */
function section(kind, title, count, items, empty) {
  const grid = yoursView(kind) === "grid";
  const build = kind === "albums" ? (grid ? albumCard : albumRow) : (t) => (grid ? songCard : songRow)(t, items);
  return h("section", { class: "yours-sec" },
    h("div", { class: "yours-sec-head" },
      h("h2", {}, title),
      count ? h("span", { class: "yours-sec-count" }, plural(count, kind === "albums" ? "album" : "song")) : null,
      h("span", { class: "spacer" }),
      count ? h("a", { class: "yours-all", href: hashFor(yoursKey(kind)) }, "See all") : null,
      count ? viewToggle(kind) : null),
    count ? h("p", { class: "yours-sec-sub" }, "Recently added") : null,
    count ? h("div", { class: grid ? "yours-shelf" : "yours-rows" }, items.slice(0, grid ? 12 : 6).map(build))
      : h("p", { class: "hint yours-empty" }, empty));
}

/** Albums, or songs as cards: the "See all" pages (songs as a list are ordinary track rows). */
export function renderYoursLibrary(f) {
  const y = f.yours;
  if (y.view === "genres") {
    const q = fold(state.filter);
    const genres = sortGenres(q ? y.genres.filter((g) => fold(g.name).includes(q)) : y.genres);
    els.folders.classList.add("yours-grid");
    els.folders.classList.remove("yours-list");
    drawInBatches(els.folders, genres, genreCard);
    return;
  }
  if (y.view === "albums") {
    const q = fold(state.filter);
    const albums = q ? y.albums.filter((a) => fold(`${a.name} ${a.artist} ${a.year || ""}`).includes(q)) : y.albums;
    const grid = yoursView("albums") === "grid";
    els.folders.classList.toggle("yours-grid", grid);
    els.folders.classList.toggle("yours-list", !grid);
    drawInBatches(els.folders, albums, grid ? albumCard : albumRow);
    return;
  }
  const songs = visibleTracks();
  els.folders.classList.add("yours-grid");
  els.folders.classList.remove("yours-list");
  drawInBatches(els.folders, songs, (t) => songCard(t, songs));
}

/** The overview: three lists, your albums and songs, then every playlist with the cover of its first song. */
export function renderYoursBody(f) {
  const y = f.yours;
  const tile = (view, label, ico, sub) => h("a", { class: "yours-tile", href: hashFor(yoursKey(view)), "data-path": yoursKey(view) },
    h("span", { class: "yours-ico", "data-kind": view }, icon(ico)), h("span", { class: "folder-text" },
      h("span", { class: "folder-name" }, label), h("span", { class: "folder-meta" }, sub)));
  setKids(els.folders,
    h("div", { class: "yours-tiles" },
      tile("starred", "Favourites", "heart", [[y.starred_artists, "artist"], [y.starred_albums, "album"], [y.starred, "song"]]
        .filter(([n]) => n).map(([n, w]) => plural(n, w)).join(" · ") || "Nothing yet"),
      tile("most", "Most played", "pulse", y.played ? "Your top 100" : "Nothing yet"),
      tile("recent", "Recently played", "undo", y.played ? "The last 100" : "Nothing yet")),
    section("albums", "Albums", y.albums || 0, y.recent_albums || [], NO_ALBUMS),
    section("songs", "Songs", y.songs || 0, y.recent_songs || [], NO_SONGS),
    genreSection(y.genres || 0, y.top_genres || []),
    h("div", { class: "yours-pl-head" }, h("h2", {}, "Playlists"),
      h("button", { class: "btn small", type: "button", onclick: () => newPlaylist([]) }, icon("plus"), "New playlist")),
    y.playlists.length ? h("div", { class: "yours-playlists" }, y.playlists.map((p) => h("a", {
      class: "folder yours-pl", href: hashFor(yoursKey("playlist", p.id)), "data-path": yoursKey("playlist", p.id) },
    h("span", { class: "folder-cover" }, p.first
      ? h("img", { src: `/api/art?path=${encodeURIComponent(p.first)}`, alt: "", loading: "lazy", decoding: "async",
        onerror: (e) => e.currentTarget.replaceWith(icon("note")) }) : icon("note")),
    h("span", { class: "folder-text" }, h("span", { class: "folder-name", dir: "auto" }, p.name),
      h("span", { class: "folder-meta" }, plural(p.tracks, "song"))))))
      : h("p", { class: "hint yours-empty" }, "No playlists yet. Make one here, or in any music app connected to Codetta."));
}

// ---- Adding to favourites and playlists ------------------------------------------------------------

async function newPlaylist(paths) {
  const input = h("input", { type: "text", maxlength: "200", value: "", placeholder: "Road trip", autocomplete: "off" });
  setTimeout(() => input.focus(), 80);
  if (!await ask({ title: "New playlist", details: h("label", { class: "field" }, h("span", { class: "field-label" }, "Name"), input),
    confirmLabel: paths.length ? `Make it with ${plural(paths.length, "song")}` : "Make it" })) return;
  try {
    const d = await api("POST", "/api/playlists", { name: input.value.trim() || "New playlist", paths });
    toast(`Made “${input.value.trim() || "New playlist"}”`, "success");
    changed(d);
    if (!paths.length) navigate(yoursKey("playlist", d.id));
  } catch (err) { toast(err.message, "error"); }
}

async function renamePlaylist(id, name) {
  const input = h("input", { type: "text", maxlength: "200", value: name, autocomplete: "off" });
  setTimeout(() => { input.focus(); input.select(); }, 80);
  if (!await ask({ title: "Rename playlist", details: h("label", { class: "field" }, h("span", { class: "field-label" }, "Name"), input),
    confirmLabel: "Rename" }) || !input.value.trim()) return;
  try { changed(await api("PUT", `/api/playlists/${id}`, { name: input.value.trim() })); } catch (err) { toast(err.message, "error"); }
}

async function deletePlaylist(id, name) {
  if (!await ask({ title: `Delete “${name}”?`, message: "The playlist goes, in Codetta and your music apps. The songs stay in your library.",
    confirmLabel: "Delete playlist", danger: true })) return;
  try {
    changed(await api("DELETE", `/api/playlists/${id}`), { reload: false }); // it's gone: go to Your music, not back to it
    toast(`Deleted “${name}”`);
    navigate(YOURS);
  } catch (err) { toast(err.message, "error"); }
}

/** The selection bar's "Add to…": favourites, a playlist, a new one; in a list, take songs out of it. */
export async function openAddTo(anchor) {
  // In the order they're listed (not the order they were ticked), as a music app does.
  const order = new Map((state.folder?.tracks || []).map((t, i) => [t.path, i]));
  const paths = [...state.selected].sort((a, b) => (order.get(a) ?? 1e9) - (order.get(b) ?? 1e9));
  if (!paths.length) return;
  const s = await summary();
  const y = state.folder?.yours;
  const allStarred = y && (y.starred || []).length && paths.every((p) => y.starred.includes(p));
  const run = async (fn, done) => {
    try { const d = await fn(); toast(done, "success"); changed(d); } catch (err) { toast(err.message, "error"); }
  };
  openToolsMenu(anchor, [
    allStarred || y?.view === "starred"
      ? { icon: "heart", label: "Remove from favourites", run: () => run(() => api("POST", "/api/yours/star", { paths, on: false }).then((d) => { markSongs(paths, false); return d; }), `Took ${plural(paths.length, "song")} out of favourites`) }
      : { icon: "heart", label: "Favourites", run: () => run(() => api("POST", "/api/yours/star", { paths, on: true }).then((d) => { markSongs(paths, true); return d; }), `Added ${plural(paths.length, "song")} to favourites`) },
    y?.view === "playlist" ? { icon: "close", label: "Remove from this playlist", group: "This playlist",
      run: () => run(() => api("PUT", `/api/playlists/${y.id}`, { remove: paths }), `Took ${plural(paths.length, "song")} out`) } : null,
    ...s.playlists.filter((p) => !(y?.view === "playlist" && p.id === y.id)).map((p) => ({ icon: "note", label: p.name, group: "Playlists",
      run: () => run(() => api("PUT", `/api/playlists/${p.id}`, { add: paths }), `Added ${plural(paths.length, "song")} to “${p.name}”`) })),
    { icon: "plus", label: "New playlist…", group: "Playlists", run: () => newPlaylist(paths) },
  ].filter(Boolean));
}

// ---- The pill at the bottom of a phone's screen ------------------------------------------------------

export function syncTabbar() {
  const bar = $("#tabbar");
  if (!bar) return;
  const at = state.path.startsWith(YOURS) ? "yours" : "library";
  for (const b of bar.querySelectorAll("[data-tab]")) {
    b.classList.toggle("active", b.dataset.tab === at);
    b.setAttribute("aria-current", b.dataset.tab === at ? "page" : "false");
  }
  $("#yours-btn")?.setAttribute("aria-pressed", String(at === "yours")); // the top bar's heart shows where you are too
  const count = $("#inbox-count");
  const mirror = $("#tab-inbox-count");
  if (count && mirror) { mirror.hidden = count.hidden; mirror.textContent = count.textContent; }
}

export function setupYours() {
  $("#tab-library").addEventListener("click", () => navigate(""));
  $("#tab-yours").addEventListener("click", () => navigate(YOURS));
  $("#yours-btn").addEventListener("click", () => navigate(YOURS));
  $("#tab-inbox").addEventListener("click", () => $("#inbox-btn").click());
  $("#sel-add").addEventListener("click", (e) => openAddTo(e.currentTarget));
  // The inbox count lives on the top bar's button; the pill shows the same number.
  const count = $("#inbox-count");
  if (count) new MutationObserver(syncTabbar).observe(count, { attributes: true, childList: true, characterData: true, subtree: true });
  syncTabbar();
}

// ---- Reordering a playlist: drag a song by its grip (mouse or finger), or use the arrow keys -----------

const ro = { on: false, id: 0 };

export const reordering = () => ro.on && state.folder?.yours?.view === "playlist" && state.folder.yours.id === ro.id
  && !state.filter && !state.tagFilters.length;

const songRows = () => [...els.tracks.querySelectorAll(".track-row:not(.head)")];

/** The grip that takes the play button's place while reordering (null otherwise). */
export function reorderGrip(t) {
  if (!reordering()) return null;
  const grip = h("button", { class: "reorder-grip", type: "button", "aria-label": `Move “${t.tags?.title?.[0] || t.name}”`,
    title: "Drag to move it (or use the arrow keys)" }, icon("grip"));
  grip.addEventListener("pointerdown", (e) => startDrag(e, grip));
  grip.addEventListener("click", (e) => e.stopPropagation());
  grip.addEventListener("keydown", (e) => {
    if (e.key !== "ArrowUp" && e.key !== "ArrowDown") return;
    e.preventDefault(); e.stopPropagation();
    const from = songRows().indexOf(grip.closest(".track-row"));
    const to = from + (e.key === "ArrowUp" ? -1 : 1);
    if (from < 0 || to < 0 || to >= state.folder.tracks.length) return;
    commit(from, to, true);
  });
  return grip;
}

function startDrag(e, grip) {
  if (e.button !== 0) return;
  e.preventDefault();
  const row = grip.closest(".track-row");
  const rows = songRows();
  const from = rows.indexOf(row);
  if (from < 0) return;
  const rects = rows.map((r) => r.getBoundingClientRect()); // where everything was when the drag began
  const mids = rects.map((r) => r.top + r.height / 2);
  const step = rows.length > 1 ? rects[1].top - rects[0].top : rects[from].height; // rows are all one height
  const scroller = els.browser;
  const scroll0 = scroller.scrollTop;
  const y0 = e.clientY;
  let y = y0, to = from, frame = 0;
  row.classList.add("dragging");
  els.tracks.classList.add("drag-active");
  grip.setPointerCapture(e.pointerId);
  const update = () => {
    const dy = y - y0 + (scroller.scrollTop - scroll0);
    row.style.setProperty("transform", `translateY(${dy}px)`);
    const mid = mids[from] + dy;
    to = from;
    for (let i = 0; i < rows.length; i++) {
      if (i < from && mid < mids[i]) to = Math.min(to, i);
      if (i > from && mid > mids[i]) to = Math.max(to, i);
    }
    rows.forEach((r, i) => {
      if (i === from) return;
      const shift = from < to && i > from && i <= to ? -step : from > to && i >= to && i < from ? step : 0;
      r.style.setProperty("transform", shift ? `translateY(${shift}px)` : "");
    });
  };
  // Near the top or bottom of the list: scroll, faster the closer the finger gets to the edge.
  const edge = () => {
    const box = scroller.getBoundingClientRect();
    const zone = 80;
    const top = Math.max(box.top, 0) + zone, bottom = Math.min(box.bottom, window.innerHeight) - zone - 60;
    const v = y < top ? -(top - y) / 5 : y > bottom ? (y - bottom) / 5 : 0;
    if (v) { scroller.scrollTop += v; update(); }
    frame = requestAnimationFrame(edge);
  };
  frame = requestAnimationFrame(edge);
  const move = (ev) => { y = ev.clientY; update(); };
  const end = () => {
    cancelAnimationFrame(frame);
    grip.removeEventListener("pointermove", move);
    grip.removeEventListener("pointerup", end);
    grip.removeEventListener("pointercancel", end);
    for (const r of rows) r.style.removeProperty("transform");
    row.classList.remove("dragging");
    els.tracks.classList.remove("drag-active");
    if (to !== from) commit(from, to, false);
  };
  grip.addEventListener("pointermove", move);
  grip.addEventListener("pointerup", end);
  grip.addEventListener("pointercancel", end);
}

/** Move song ``from`` to place ``to``: on screen at once, then saved (the same order music apps see). */
async function commit(from, to, keyboard) {
  const f = state.folder;
  const tracks = f.tracks;
  const [moved] = tracks.splice(from, 1);
  tracks.splice(to, 0, moved);
  f.positions = null; // the numbers follow
  renderTracks();
  if (keyboard) songRows()[to]?.querySelector(".reorder-grip")?.focus();
  try {
    const d = await api("PUT", `/api/playlists/${f.yours.id}`, { order: tracks.map((t) => t.path) });
    yours.summary = d;
    for (const key of [...folderCache.keys()]) if (key.startsWith(YOURS) && key !== state.path) folderCache.delete(key);
  } catch (err) {
    toast(err.message, "error");
    changed(); // show the playlist as it really is now
  }
}
