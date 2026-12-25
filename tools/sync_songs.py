#!/usr/bin/env python3
"""Auto-sync approved Sur Shoroni songs to the public website.

Fetches only approved (public) songs with the public anon key already used
by the website/app, regenerates /songs/, creates /song/<slug>/ pages for new
songs, removes pages for songs no longer approved, and rebuilds sitemap.xml.
Existing song pages and slugs are preserved. Draft/held/blocked songs are
never fetched (status=eq.approved filter) and never published.
"""
import html
import json
import os
import re
import shutil
import sys
import urllib.request
from datetime import datetime, timezone, timedelta

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SITE = "https://surshoroni.github.io"
APP = SITE + "/download/Sur-Shoroni.apk"
STUDIO_APP = SITE + "/download/Sur-Shoroni-Studio.apk"
SUPABASE = "https://yrxyylgmocryszxdvsmq.supabase.co"
ANON_KEY = "sb_publishable_Y7GFD8dQ9TL3guPFccaaYw_bjZPS-GX"  # public anon key, same as website/app
SLUG_FILE = os.path.join(ROOT, "tools", "song-slugs.json")

CSS = ("*{box-sizing:border-box}body{margin:0;font-family:system-ui,-apple-system,'Segoe UI',Roboto,Arial,sans-serif;"
"background:#070f24;color:#eef2ff;line-height:1.55}a{color:#7db4ff;text-decoration:none}a:hover{text-decoration:underline}"
".wrap{max-width:860px;margin:0 auto;padding:16px}header.site{border-bottom:1px solid #1c2c57;background:#0a1633}"
".brand{font-size:22px;font-weight:800;letter-spacing:3px;color:#fff}.brand small{display:block;font-size:11px;"
"letter-spacing:2px;color:#a9b6d9;font-weight:600}nav.main{display:flex;gap:14px;flex-wrap:wrap;margin-top:10px}"
"nav.main a{color:#dbe6ff;font-weight:600;font-size:15px}.card{background:#101f42;border:1px solid #1c2c57;"
"border-radius:14px;padding:18px;margin:16px 0}h1{font-size:26px;line-height:1.3;margin:8px 0}h2{font-size:19px;"
"margin:0 0 10px}.muted{color:#a9b6d9}.small{font-size:13px}.cover{width:180px;height:180px;object-fit:cover;"
"border-radius:12px;border:1px solid #1c2c57}.btn{display:inline-block;padding:12px 20px;border-radius:999px;"
"font-weight:700;margin:6px 8px 6px 0}.btn-primary{background:#2563eb;color:#fff}.btn-ghost{border:1px solid #3b5aa8;"
"color:#dbe6ff}.chip{display:inline-block;background:#16295a;border:1px solid #2a4486;color:#dbe6ff;border-radius:999px;"
"padding:2px 10px;font-size:13px;margin:2px 4px 2px 0}.desc{white-space:pre-wrap}ul.songs{list-style:none;padding:0;"
"margin:0}ul.songs li{padding:10px 0;border-bottom:1px solid #1c2c57}ul.songs li:last-child{border-bottom:none}"
".song-title{font-weight:700;font-size:17px}footer.site{border-top:1px solid #1c2c57;margin-top:24px;padding:16px 0;"
"color:#a9b6d9;font-size:14px}footer.site nav{display:flex;gap:14px;flex-wrap:wrap;margin-bottom:8px}"
".crumbs{font-size:13px;color:#a9b6d9}audio{width:100%;margin:10px 0}")

HEADER = ('<header class="site"><div class="wrap"><a class="brand" href="/">Sur Shoroni'
'<small>ORIGINAL SONGS</small></a><nav class="main" aria-label="Main"><a href="/">Home</a>'
'<a href="/songs/">Songs</a><a href="' + APP + '">Download App</a>'
'<a href="/creator/">Studio</a></nav></div></header>')

FOOTER = ('<footer class="site"><div class="wrap"><nav aria-label="Footer"><a href="/">Home</a>'
'<a href="/songs/">All Songs</a><a href="/creator/">Sur Shoroni Studio</a>'
'<a href="' + APP + '">Download the App</a><a href="' + STUDIO_APP + '">Download Studio App</a>'
'<a href="/privacy.html">Privacy</a><a href="/delete-account.html">Delete Account</a>'
'<a href="https://www.facebook.com/surshoroni">Facebook</a>'
'<a href="https://www.youtube.com/@surshoroni">YouTube</a></nav>'
'<p>Sur Shoroni — original songs by Sur Shoroni and its creators. '
'Download the free Sur Shoroni app to listen anywhere.</p></div></footer>')

# Instant list: on page load the browser fetches approved songs straight
# from the same backend, so a song published in the app appears here on
# refresh immediately. The static list above stays for Google crawling
# and as fallback if the fetch fails. Only status=approved is fetched.
DYNAMIC_JS = """<script>
(function(){
var SB="https://yrxyylgmocryszxdvsmq.supabase.co";
var KEY="sb_publishable_Y7GFD8dQ9TL3guPFccaaYw_bjZPS-GX";
var list=document.getElementById("song-list");
var count=document.getElementById("song-count");
if(!list)return;
var known={};
list.querySelectorAll("a.song-title").forEach(function(a){known[a.textContent.trim()]=a.getAttribute("href");});
fetch(SB+"/rest/v1/posts?select=id,title,singer,category,audio_url,created_at,status&status=eq.approved&order=created_at.desc&limit=1000",
{headers:{apikey:KEY,Authorization:"Bearer "+KEY},cache:"no-store"})
.then(function(r){return r.ok?r.json():Promise.reject(r.status);})
.then(function(rows){
rows=(rows||[]).filter(function(x){return x.status==="approved"&&x.audio_url;});
if(!rows.length)return;
list.textContent="";
rows.forEach(function(x){
var li=document.createElement("li");
var title=(x.title||"Sur Shoroni Song").trim();
var href=known[title];
if(href){var a=document.createElement("a");a.className="song-title";a.href=href;a.textContent=title;li.appendChild(a);}
else{var sp=document.createElement("span");sp.className="song-title";sp.textContent=title;li.appendChild(sp);
var chip=document.createElement("span");chip.className="chip";chip.textContent="New";li.appendChild(document.createTextNode(" "));li.appendChild(chip);}
var meta=document.createElement("div");meta.className="muted small";
var d=x.created_at?new Date(x.created_at):null;
meta.textContent=(x.singer||"Sur Shoroni")+" \u00b7 "+(x.category||"Music")+(d&&!isNaN(d)?" \u00b7 "+d.toLocaleDateString("en-GB",{day:"numeric",month:"long",year:"numeric"}):"");
li.appendChild(meta);
var au=document.createElement("audio");au.controls=true;au.preload="none";au.src=x.audio_url;li.appendChild(au);
list.appendChild(li);});
if(count)count.textContent="Songs ("+rows.length+")";
}).catch(function(){/* static list stays */});
})();
</script>
"""

def esc(s):
    return html.escape(str(s or ""), quote=True)


def fetch(path):
    req = urllib.request.Request(
        SUPABASE + "/rest/v1/" + path,
        headers={"apikey": ANON_KEY, "Authorization": "Bearer " + ANON_KEY})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.load(r)


def short_title(title):
    return (title or "Sur Shoroni Song").split("|")[0].strip() or "Sur Shoroni Song"


def slugify(title, song_id, taken):
    # Prefer an English/romanised segment of the title for a readable slug.
    best = ""
    for seg in (title or "").split("|"):
        words = re.findall(r"[A-Za-z0-9]+", seg)
        cand = "-".join(w.lower() for w in words)
        cand = re.sub(r"-(sur-shoroni|new-bangla|bangla|song|2026|relaxing|lo-fi|sad|emotional)+$", "", cand)
        if len(cand) > len(best) and not cand.startswith(("relaxing", "new-bangla", "sad-emotional")):
            best = cand
    slug = best[:70].strip("-") or ("song-" + song_id[:8])
    base, n = slug, 2
    while slug in taken:
        slug = "%s-%d" % (base, n)
        n += 1
    return slug


def fmt_date(iso):
    try:
        d = datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone(timezone(timedelta(hours=5, minutes=30)))
        return d.strftime("%-d %B %Y"), d.date().isoformat()
    except Exception:
        return "", (iso or "")[:10]


def head(title, desc, url, og_type="website", image=None):
    image = image or (SITE + "/icons/icon-512.png")
    return ("<!DOCTYPE html>\n<html lang=\"en\">\n<head>\n<meta charset=\"utf-8\">\n"
    "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">\n"
    "<title>%s</title>\n<meta name=\"description\" content=\"%s\">\n"
    "<link rel=\"canonical\" href=\"%s\">\n<meta name=\"robots\" content=\"index, follow\">\n"
    "<meta property=\"og:type\" content=\"%s\">\n<meta property=\"og:site_name\" content=\"Sur Shoroni\">\n"
    "<meta property=\"og:title\" content=\"%s\">\n<meta property=\"og:description\" content=\"%s\">\n"
    "<meta property=\"og:url\" content=\"%s\">\n<meta property=\"og:image\" content=\"%s\">\n"
    "<meta name=\"twitter:card\" content=\"summary_large_image\">\n"
    "<meta name=\"twitter:title\" content=\"%s\">\n<meta name=\"twitter:description\" content=\"%s\">\n"
    "<meta name=\"twitter:image\" content=\"%s\">\n"
    "<link rel=\"icon\" type=\"image/png\" href=\"/icons/icon-192.png\">\n"
    % (esc(title), esc(desc), esc(url), og_type, esc(title), esc(desc), esc(url),
       esc(image), esc(title), esc(desc), esc(image)))


def song_page(p, songs):
    short = short_title(p["title"])
    singer = p.get("singer") or "Sur Shoroni"
    cat = p.get("category") or "Music"
    url = "%s/song/%s/" % (SITE, p["slug"])
    desc = ("Listen to %s by %s on Sur Shoroni — %s. %s. Download the free Sur Shoroni app."
            % (short, singer, cat, p["title"]))[:300]
    cover = p.get("cover_url") or ""
    cover_img = cover if cover.startswith(("http", "data:image")) else ""
    date_str, date_iso = fmt_date(p.get("created_at") or "")
    ld = {"@context": "https://schema.org", "@type": "MusicRecording", "name": p["title"],
          "url": url, "byArtist": {"@type": "MusicGroup", "name": singer},
          "genre": cat, "datePublished": date_iso,
          "audio": {"@type": "AudioObject", "contentUrl": p["audio_url"]}}
    more = [s for s in songs if s["id"] != p["id"]][:4]
    more_html = "".join(
        '<li><a class="song-title" href="/song/%s/">%s</a>'
        '<div class="muted small">%s · %s</div></li>'
        % (s["slug"], esc(s["title"]), esc(s.get("singer") or "Sur Shoroni"),
           esc(s.get("category") or "Music")) for s in more)
    body = ['<p class="crumbs"><a href="/">Home</a> › <a href="/songs/">Songs</a> › %s</p>'
            '<div class="card">' % esc(short)]
    if cover_img:
        body.append('<img class="cover" src="%s" alt="%s cover" width="180" height="180">'
                    % (esc(cover_img), esc(short)))
    body.append("<h1>%s</h1>" % esc(short))
    body.append('<p class="muted">%s</p><p>by %s</p><p><span class="chip">%s</span></p>'
                % (esc(p["title"]), esc(singer), esc(cat)))
    if date_str:
        body.append('<p class="muted">Released %s on Sur Shoroni.</p>' % esc(date_str))
    body.append('<audio controls preload="none" src="%s"></audio>' % esc(p["audio_url"]))
    body.append('<p><a class="btn btn-primary" href="%s">Download the Free Sur Shoroni App</a>'
                '<a class="btn btn-ghost" href="/songs/">All Songs</a></p>' % APP)
    body.append('<p class="small muted">Listen in the free Sur Shoroni app anywhere. '
                'The app installs over the existing app, so your login and data stay.</p>')
    if p.get("description"):
        body.append('<h2>About this song</h2><p class="desc">%s</p>' % esc(p["description"]))
    body.append('</div><div class="card"><h2>More songs on Sur Shoroni</h2>'
                '<ul class="songs">%s</ul></div>' % more_html)
    body.append('<div class="card"><h2>Get the free Sur Shoroni app</h2>'
                '<p>Listen anywhere with the free Sur Shoroni app. '
                'Creators can publish with the Studio app.</p>'
                '<p><a class="btn btn-primary" href="%s">Download Sur Shoroni App</a>'
                '<a class="btn btn-ghost" href="%s">Download Studio App</a></p></div>'
                % (APP, STUDIO_APP))
    return (head(short + " — Sur Shoroni", desc, url, "music.song", cover_img or None)
            + '<script type="application/ld+json">%s</script>\n<style>%s</style>\n</head>\n<body>\n%s\n'
              '<main class="wrap">\n%s</main>\n%s\n</body>\n</html>\n'
            % (json.dumps(ld, ensure_ascii=False), CSS, HEADER, "".join(body), FOOTER))


def songs_page(songs, profiles):
    title = "All Songs — Sur Shoroni App | Bangla Sad Songs, Baul & Folk"
    desc = ("All songs on Sur Shoroni: Bangla sad songs, Baul and folk, romantic and "
            "emotional songs. Listen free and download the free Sur Shoroni app.")
    ld = {"@context": "https://schema.org", "@graph": [
        {"@type": "CollectionPage", "@id": SITE + "/songs/#collection", "url": SITE + "/songs/",
         "name": "All Songs — Sur Shoroni",
         "description": "Every song on Sur Shoroni. Listen free and download the free Sur Shoroni app.",
         "isPartOf": {"@id": SITE + "/#website"}},
        {"@type": "ItemList", "name": "Sur Shoroni songs", "numberOfItems": len(songs),
         "itemListElement": [
             {"@type": "ListItem", "position": i + 1,
              "url": "%s/song/%s/" % (SITE, s["slug"]), "name": s["title"]}
             for i, s in enumerate(songs)]}]}
    items = []
    for s in songs:
        date_str, _ = fmt_date(s.get("created_at") or "")
        items.append('<li><a class="song-title" href="/song/%s/">%s</a>'
                     '<div class="muted small">%s · %s · %s</div></li>'
                     % (s["slug"], esc(s["title"]), esc(s.get("singer") or "Sur Shoroni"),
                        esc(s.get("category") or "Music"), esc(date_str)))
    counts = {}
    for s in songs:
        counts[s.get("singer") or ""] = counts.get(s.get("singer") or "", 0) + 1
    creators = "".join(
        '<li><span class="song-title">%s</span><div class="muted small">@%s · %s · %d songs</div></li>'
        % (esc(pr.get("name")), esc(pr.get("handle") or ""), esc(pr.get("category") or "Music"),
           counts.get(pr.get("name") or "", 0)) for pr in profiles)
    body = ('<p class="crumbs"><a href="/">Home</a> › Songs</p><div class="card">'
            '<h1>All Songs on Sur Shoroni</h1><p>Original Bangla sad songs, Baul and folk songs '
            'by Sur Shoroni and its creators. Open any song to listen free, or download the '
            'free Sur Shoroni app.</p><p><a class="btn btn-primary" href="%s">Download the Free App</a>'
            '<a class="btn btn-ghost" href="/creator/">Sur Shoroni Studio for Creators</a></p>'
            '<h2 id="song-count">Songs (%d)</h2><ul class="songs" id="song-list">%s</ul></div>'
            '<div class="card"><h2>Creators</h2><ul class="songs">%s</ul></div>'
            '<div class="card"><h2>Publish your own songs</h2><p>Creators upload and publish '
            'with Sur Shoroni Studio — free, with the Sur Shoroni AI Copyright Guard checking '
            'every song.</p><p><a class="btn btn-primary" href="/creator/">Open Sur Shoroni Studio</a>'
            '</p></div>' % (APP, len(songs), "".join(items), creators))
    return (head(title, desc, SITE + "/songs/")
            + '<script type="application/ld+json">%s</script>\n<style>%s</style>\n</head>\n<body>\n%s\n'
              '<main class="wrap">\n%s</main>\n%s\n%s</body>\n</html>\n'
            % (json.dumps(ld, ensure_ascii=False), CSS, HEADER, body, FOOTER, DYNAMIC_JS))


def sitemap(songs):
    today = datetime.now(timezone.utc).date().isoformat()
    rows = [(SITE + "/", today, "daily", "1.0"), (SITE + "/songs/", today, "daily", "0.9"),
            (SITE + "/creator/", "2026-12-14", "weekly", "0.9")]
    for s in songs:
        _, date_iso = fmt_date(s.get("created_at") or "")
        rows.append(("%s/song/%s/" % (SITE, s["slug"]), date_iso or today, "weekly", "0.8"))
    # Keep any other existing static pages that were in the old sitemap.
    old = os.path.join(ROOT, "sitemap.xml")
    known = {r[0] for r in rows}
    if os.path.exists(old):
        for loc, lastmod in re.findall(r"<loc>([^<]+)</loc><lastmod>([^<]+)</lastmod>",
                                       open(old, encoding="utf-8").read()):
            if loc not in known and "/song/" not in loc:
                rows.append((loc, lastmod, "weekly", "0.7"))
                known.add(loc)
    out = ['<?xml version="1.0" encoding="UTF-8"?>',
           '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
    for loc, lastmod, freq, pri in rows:
        out.append("  <url><loc>%s</loc><lastmod>%s</lastmod><changefreq>%s</changefreq>"
                   "<priority>%s</priority></url>" % (esc(loc), lastmod, freq, pri))
    out.append("</urlset>")
    return "\n".join(out) + "\n"


def write_if_changed(path, content):
    if os.path.exists(path) and open(path, encoding="utf-8").read() == content:
        return False
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(content)
    return True


def main():
    songs = fetch("posts?select=id,title,singer,category,status,audio_url,created_at,"
                  "description,cover_url&status=eq.approved&order=created_at.desc&limit=1000")
    songs = [s for s in songs if s.get("status") == "approved" and s.get("audio_url")]
    if not songs:
        print("No approved songs returned; refusing to wipe the website.")
        return 1
    try:
        profiles = fetch("profiles_public?select=id,name,handle,category,verified,"
                         "created_at&order=created_at.asc&limit=1000")
    except Exception:
        profiles = []
    slugs = {}
    if os.path.exists(SLUG_FILE):
        slugs = json.load(open(SLUG_FILE, encoding="utf-8"))
    taken = set(slugs.values())
    changed = []
    for s in songs:
        if s["id"] not in slugs:
            slugs[s["id"]] = slugify(s["title"], s["id"], taken)
            taken.add(slugs[s["id"]])
        s["slug"] = slugs[s["id"]]
    live_slugs = {s["slug"] for s in songs}
    # Create pages for new songs only; existing pages stay untouched.
    for s in songs:
        path = os.path.join(ROOT, "song", s["slug"], "index.html")
        if not os.path.exists(path):
            write_if_changed(path, song_page(s, songs))
            changed.append("new song page: " + s["slug"])
    # Remove pages for songs no longer approved/public.
    song_dir = os.path.join(ROOT, "song")
    if os.path.isdir(song_dir):
        for name in sorted(os.listdir(song_dir)):
            if name not in live_slugs and os.path.isdir(os.path.join(song_dir, name)):
                shutil.rmtree(os.path.join(song_dir, name))
                changed.append("removed song page: " + name)
    if write_if_changed(os.path.join(ROOT, "songs", "index.html"), songs_page(songs, profiles)):
        changed.append("songs list updated (%d songs)" % len(songs))
    if write_if_changed(os.path.join(ROOT, "sitemap.xml"), sitemap(songs)):
        changed.append("sitemap updated")
    if write_if_changed(SLUG_FILE, json.dumps(slugs, ensure_ascii=False, indent=1,
                                               sort_keys=True) + "\n"):
        changed.append("slug map updated")
    print("Approved songs: %d" % len(songs))
    print("\n".join(changed) if changed else "No changes.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
