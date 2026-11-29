// Hearts: favourite an artist, an album or a song with one tap wherever it's shown (the Library's
// artists, an artist's or album's page, the player). A tap pops the heart and says "Favourited!" for a
// moment. The same favourites (stars) as Your music → Favourites and your music apps.
// Part of Codetta's page; app.js is the entry point (see the note at its top).

import { h, icon } from "./dom.js";
import { api } from "./api.js";
import { toast } from "./state.js";
import { favouritesChanged } from "./yours.js";

// What the server said: kind -> key -> true/false. An album's key is its folder, and only folders that
// are albums (tagged with an album title and album artist) are in there, so others get no heart.
const known = { artist: new Map(), album: new Map(), song: new Map() };
const wanted = { artist: new Set(), album: new Set(), song: new Set() };
let asking = null;

const SAY_MS = 1600;
const buttons = (kind, key) => [...document.querySelectorAll(`.heart-btn[data-kind="${kind}"]`)].filter((b) => b.dataset.key === key);

function show(btn, on) {
  btn.setAttribute("aria-pressed", String(on));
  const what = btn.dataset.label;
  btn.setAttribute("aria-label", on ? `Remove ${what} from favourites` : `Add ${what} to favourites`);
  btn.title = on ? "In your favourites (tap to remove)" : "Add to favourites";
  if (btn.dataset.kind === "album") btn.hidden = !known.album.has(btn.dataset.key);
}

function set(kind, key, on) {
  known[kind].set(key, on);
  for (const b of buttons(kind, key)) show(b, on);
}

/** Ask the server about every heart drawn since the last time, in one go. */
function ask(kind, key) {
  if (known[kind].has(key)) return;
  wanted[kind].add(key);
  if (!asking) asking = Promise.resolve().then(flush);
}

async function flush() {
  while (wanted.artist.size || wanted.album.size || wanted.song.size) {
    const artists = [...wanted.artist].slice(0, 2000), folders = [...wanted.album].slice(0, 200), songs = [...wanted.song].slice(0, 200);
    for (const a of artists) wanted.artist.delete(a);
    for (const f of folders) wanted.album.delete(f);
    for (const p of songs) wanted.song.delete(p);
    try {
      if (artists.length || folders.length) {
        const d = await api("POST", "/api/yours/hearts", { artists, folders });
        const on = new Set(d.artists);
        for (const a of artists) set("artist", a, on.has(a));
        for (const [f, v] of Object.entries(d.albums)) set("album", f, v);
      }
      if (songs.length) {
        const on = new Set((await api("GET", `/api/yours/starred?${songs.map((p) => `paths=${encodeURIComponent(p)}`).join("&")}`)).starred);
        for (const p of songs) set("song", p, on.has(p));
      }
    } catch { break; } // hearts stay empty; a tap still works
  }
  asking = null;
}

/** Songs favourited another way (Add to… → Favourites): hearts on screen follow. */
export function markSongs(paths, on) {
  for (const p of paths) set("song", p, on);
}

async function toggle(btn) {
  const { kind, key } = btn.dataset;
  const on = btn.getAttribute("aria-pressed") !== "true";
  set(kind, key, on);
  celebrate(btn, on);
  try {
    const d = kind === "song" ? await api("POST", "/api/yours/star", { paths: [key], on })
      : await api("POST", "/api/yours/favourite", kind === "artist" ? { kind, name: key, on } : { kind, folder: key, on });
    favouritesChanged(d);
  } catch (err) {
    set(kind, key, !on);
    btn.classList.remove("say");
    toast(err.message, "error");
  }
}

/** The pop, and "Favourited!" sliding out of the heart for a moment. */
function celebrate(btn, on) {
  clearTimeout(btn._say);
  btn.classList.remove("pop", "say");
  void btn.offsetWidth; // restart the animation
  btn.classList.add("pop");
  if (!on) return;
  btn.classList.add("say");
  btn._say = setTimeout(() => btn.classList.remove("say"), SAY_MS);
}

/** A heart for an artist (``key``: their name), an album (its folder) or a song (its path).
 * ``label`` names it for screen readers ("Frank Ocean"). An album's heart only shows once the server
 * says the folder is an album. */
export function heartButton(kind, key, label = key, { cls = "" } = {}) {
  const btn = h("button", { class: `heart-btn${cls ? ` ${cls}` : ""}`, type: "button", dataset: { kind, key, label },
    onclick: (e) => { e.preventDefault(); e.stopPropagation(); toggle(e.currentTarget); } },
  icon("heart"), h("span", { class: "heart-say", "aria-hidden": "true" }, "Favourited!"));
  if (kind === "album") btn.hidden = true;
  show(btn, known[kind].get(key) === true);
  ask(kind, key);
  return btn;
}
