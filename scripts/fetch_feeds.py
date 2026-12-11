#!/usr/bin/env python3
"""Haalt de sport-RSS-feeds uit sources.json op en schrijft site/data/articles.json.

Gebruik:
  SITE_PASSWORD=geheim python scripts/fetch_feeds.py [--previous vorige.enc.json] [--sources sources.json] [--note "tekst"]

De koppen worden versleuteld (AES-256-GCM, sleutel via PBKDF2-SHA256) naar
site/data/articles.enc.json. Zonder het wachtwoord is er niets uit te lezen.
Wie het wachtwoord verandert, sluit iedereen buiten die het oude kende.

--previous: de vorige articles.json. Faalt een feed, dan blijven de koppen van
die bron uit de vorige run staan, zodat een kolom nooit ineens leeg is.
"""
import argparse
import base64
import os
import calendar
import hashlib
import html
import json
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import feedparser
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "site" / "data" / "articles.enc.json"
# Vast, sitegebonden zout: zo blijft "onthoud mij" werken tussen updates door,
# en vervalt het zodra het wachtwoord verandert.
SALT = b"Het Nederlands Sportoverzicht/v1"
ITERATIONS = 600_000
# De naam van de site staat in de versleutelde data: wie het wachtwoord niet heeft, ziet hem niet.
SITE_TITLE = os.environ.get("SITE_TITLE") or "Het NRC Sportoverzicht"
UA = "Sportoverzicht/1.0 (+https://github.com/; koppen-aggregator)"
MAX_PER_SOURCE = 15  # 5 zichtbaar, plus 10 achter "Lees meer"
MAX_AGE_HOURS = 72

# Volgorde telt: de eerste sport die past, wint.
SPORTS = [
    ("schaatsen", r"schaats|speed skating|thialf|shorttrack|ijsbaan|allround|sprinttoernooi|elfstedentocht"),
    ("formule1", r"formule ?1|\bf1\b|verstappen|grand prix|red bull racing|mercedes|ferrari|mclaren|hamilton|alpine|pole position"),
    ("wielrennen", r"wielren|cycling|cyclist|\btour de|giro|vuelta|peloton|etappe|klassieker|veldrit|cyclocross|van der poel|vingegaard|pogacar|tijdrit"),
    ("tennis", r"tennis|wimbledon|roland garros|us open|australian open|atp|wta|davis cup|griekspoor"),
    ("hockey", r"hockey|oranjedames|hoofdklasse hockey|pro league"),
    ("darts", r"darts|van gerwen|\bpdc\b|ally pally|littler"),
    ("wintersport", r"wereldbeker skiën|skiing|\bski|alpine skiën|snowboard|biatlon|hirscher|schansspring|langlauf|bobslee"),
    ("handbal", r"handbal|handball"),
    ("rugby", r"rugby|six nations|premiership rugby"),
    ("cricket", r"cricket|ashes|test match|\bipl\b|wicket"),
    ("golf", r"\bgolf|ryder cup|\bpga\b|masters at augusta|open championship"),
    ("vssport", r"\bnfl\b|\bnba\b|\bmlb\b|\bnhl\b|super bowl|quarterback|touchdown"),
    ("voetbal", r"voetbal|football|soccer|premier league|fa cup|carabao|la liga|serie a|bundesliga|world cup|striker|goalkeeper|manager|arsenal|chelsea|liverpool|manchester|tottenham|newcastle|everton|aston villa|celtic|rangers|eredivisie|keuken kampioen|ajax|psv|feyenoord|az\b|fc twente|fc utrecht|excelsior|cambuur|heerenveen|go ahead|nec|sparta|oranje(vrouwen)?|koeman|champions league|europa league|conference league|knvb|uefa|fifa|\bwk\b|\bek\b|premier league|wintertitel|doelpunt|trainer|transfer|penalty|elftal"),
]
SPORT_RE = [(s, re.compile(p, re.I)) for s, p in SPORTS]


def classify(text):
    for sport, rx in SPORT_RE:
        if rx.search(text):
            return sport
    return "overig"


def clean(text):
    text = re.sub(r"<[^>]+>", " ", text or "")
    return re.sub(r"\s+", " ", html.unescape(text)).strip()


def entry_time(e):
    for key in ("published_parsed", "updated_parsed", "created_parsed"):
        t = e.get(key)
        if t:
            return datetime.fromtimestamp(calendar.timegm(t), tz=timezone.utc)
    return None


def fetch_source(src):
    items, errors, raw, sample = [], [], 0, None
    # "filter": houd alleen items waarvan de link, de rubriek (category) of de
    # rubriek in het adres dit woord bevat, bv. "sport" voor een algemene feed.
    flt = (src.get("filter") or src.get("link_filter") or "").strip("/").lower()
    for url in src["feeds"]:
        try:
            feed = feedparser.parse(url, agent=UA, request_headers={"Accept": "application/rss+xml, application/xml;q=0.9, */*;q=0.5"})
            status = getattr(feed, "status", 200)
            if status >= 400:
                raise RuntimeError(f"HTTP {status}")
            if feed.bozo and not feed.entries:
                raise RuntimeError(str(feed.bozo_exception)[:120])
            raw += len(feed.entries)
            for e in feed.entries:
                title, link = clean(e.get("title")), (e.get("link") or "").strip()
                if not title or not link.startswith(("http://", "https://")):
                    continue
                if flt:
                    cats = " ".join(t.get("term", "") + " " + (t.get("label") or "") for t in e.get("tags", []))
                    cats += " " + str(e.get("category", ""))
                    if sample is None:
                        sample = f"voorbeeld: {link[:80]} | rubrieken: {cats.strip()[:60] or 'geen'}"
                    if flt not in link.lower() and flt not in cats.lower():
                        continue
                when = entry_time(e)
                items.append({
                    "id": hashlib.sha1(link.encode()).hexdigest()[:12],
                    "source": src["id"],
                    "title": title,
                    "link": link,
                    "published": when.isoformat() if when else None,
                    "sport": classify(title + " " + clean(e.get("summary"))[:300]),
                })
        except Exception as exc:  # één kapotte feed mag de rest niet tegenhouden
            errors.append(f"{url}: {exc}")
    return items, errors, raw, sample


def derive_key(password):
    kdf = PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=SALT, iterations=ITERATIONS)
    return kdf.derive(password.encode("utf-8"))


def encrypt(obj, key):
    iv = os.urandom(12)
    ct = AESGCM(key).encrypt(iv, json.dumps(obj, ensure_ascii=False).encode("utf-8"), None)
    b64 = lambda b: base64.b64encode(b).decode()
    return {"v": 1, "kdf": "PBKDF2-SHA256", "iter": ITERATIONS, "salt": b64(SALT), "iv": b64(iv), "ct": b64(ct)}


def decrypt(env, key):
    raw = AESGCM(key).decrypt(base64.b64decode(env["iv"]), base64.b64decode(env["ct"]), None)
    return json.loads(raw)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--previous")
    ap.add_argument("--sources", default=str(ROOT / "sources.json"))
    ap.add_argument("--out", default=str(OUT))
    ap.add_argument("--note")
    args = ap.parse_args()

    password = os.environ.get("SITE_PASSWORD", "")
    if len(password) < 8:
        sys.exit("Zet SITE_PASSWORD (minimaal 8 tekens): de koppen worden altijd versleuteld.")
    key = derive_key(password)

    sources = json.loads(Path(args.sources).read_text(encoding="utf-8"))
    previous = {}
    if args.previous and Path(args.previous).is_file():
        try:
            prev = json.loads(Path(args.previous).read_text(encoding="utf-8"))
            if "ct" in prev:
                prev = decrypt(prev, key)  # faalt na een wachtwoordwissel: dan geen vangnet
            for a in prev.get("articles", []):
                previous.setdefault(a["source"], []).append(a)
        except Exception:
            pass

    now = datetime.now(timezone.utc)
    cutoff = now.timestamp() - MAX_AGE_HOURS * 3600
    all_items, meta = [], []
    for src in sources:
        items, errors, raw, sample = fetch_source(src)
        fetched = len(items)
        newest = max((a["published"] for a in items if a["published"]), default=None)
        def recent(lst):
            seen, out = set(), []
            for a in lst:
                if a["link"] in seen:
                    continue
                seen.add(a["link"])
                ts = datetime.fromisoformat(a["published"]).timestamp() if a["published"] else now.timestamp()
                if ts >= cutoff:
                    out.append(a)
            out.sort(key=lambda a: a["published"] or "", reverse=True)
            return out[:MAX_PER_SOURCE]

        kept = recent(items)
        ok = bool(kept)
        if not ok:  # feed kapot of niets recents: houd de koppen van de vorige run
            kept = recent(previous.get(src["id"], []))
        all_items += kept
        meta.append({"id": src["id"], "name": src["name"], "site": src["site"], "region": src.get("region", "nl"),
                     "ok": ok, "count": len(kept), "error": "; ".join(errors)[:300] if not ok else None})
        if ok:
            why = ""
        elif errors:
            why = errors[0][:110]
        elif fetched:
            why = f"feed werkt, maar niets van de laatste {MAX_AGE_HOURS} uur (nieuwste: {newest[:10] if newest else 'geen datum'})"
        elif raw:
            why = f"{raw} items in de feed, maar geen enkele past bij het filter; {sample or 'geen geldige links'}"
        else:
            why = "het adres geeft geen RSS-feed terug (waarschijnlijk een gewone webpagina)"
        print(f"{'OK ' if ok else 'ERR'} {src['name']:<24} {len(kept):>3} koppen" + (f"  ({why})" if why else ""), file=sys.stderr)

    all_items.sort(key=lambda a: a["published"] or "", reverse=True)
    out = {"generated": now.isoformat(timespec="seconds"), "title": SITE_TITLE, "sources": meta, "articles": all_items}
    if args.note:
        out["note"] = args.note
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(encrypt(out, key)), encoding="utf-8")
    if not any(m["ok"] for m in meta) and not all_items:
        sys.exit("Geen enkele feed opgehaald.")


if __name__ == "__main__":
    main()
