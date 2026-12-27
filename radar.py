"""Ranking personalizado sem persistir preferências dos visitantes no servidor."""
from collections import defaultdict
from datetime import timedelta
import json
import unicodedata

from decision import evaluate, plan
from storage import connect, instant, status


def identity(item):
    def normalize(s):
        return " ".join(unicodedata.normalize("NFC", s).casefold().split())
    parts = [normalize(item.get(key) or "") for key in ("title", "platform", "edition")]
    return json.dumps(parts, ensure_ascii=False) if item["kind"] != "campaign" else item["id"]


def read(path, now):
    listings, series, floors = {}, defaultdict(list), defaultdict(dict)
    with connect(path) as db:
        db.execute("BEGIN")
        feeds = status(db, now)
        for row in db.execute("SELECT * FROM listings"):
            slug, sku = row["slug"], row["sku"]
            source = feeds[slug]
            item = json.loads(row["payload"])
            item.setdefault("platform", "PC")
            item.update(source=slug, checked_at=source["success"], stale=source["stale"])
            previous = listings.get(sku)
            if previous:
                if previous.get("coming_soon") or item.get("coming_soon"):
                    if not (previous["stale"] or item["stale"]):
                        item["coming_soon"] = previous["coming_soon"] = True
                def priority(x):
                    return (not x["stale"], x["source"] not in {"steam_releases"},
                            x["checked_at"], x["source"] in {"steam_tracked", "epic_free"})
                if priority(previous) > priority(item):
                    item, previous = previous, item
                for key in ("image", "positive", "reviews", "tags"):
                    if item.get(key) is None and previous.get(key) is not None:
                        item[key] = previous[key]
                release_date = previous.get("release_at") or (
                    previous.get("starts_at") if previous["kind"] == "release" else None)
                if release_date and not previous["stale"]:
                    item["release_at"] = release_date
                    if instant(release_date) > now:
                        item["starts_at"] = release_date
            listings[sku] = item
        cutoff = (now-timedelta(days=366)).date().isoformat()
        for row in db.execute("""
            SELECT sku, at, price FROM history WHERE sku IN (SELECT sku FROM listings) AND at>=?
            UNION ALL
            SELECT sku, day || 'T00:00:00+00:00', price FROM daily
            WHERE sku IN (SELECT sku FROM listings) AND day>=?
        """, (cutoff, cutoff)):
            series[row["sku"]].append({"at": row["at"], "price": row["price"]})
        for row in db.execute("SELECT * FROM floors WHERE sku IN (SELECT sku FROM listings)"):
            floors[row["sku"]][row["source"]] = dict(row)
    return listings, series, floors, feeds


def radar(path, prefs, now):
    catalog, history, floors, feeds = read(path, now)
    groups = defaultdict(list)
    for sku, item in catalog.items():
        item["group"] = identity(item)
        groups[item["group"]].append(item)
        for name in ("observed", "external"):
            floor = floors[sku].get(name)
            item[name+"_low"] = floor["price"] if floor else None
            item[name+"_at"] = floor["at"] if floor else None
    saved, owned, hidden = (set(prefs.get(k, [])) for k in ("saved", "owned", "hidden"))
    targets = dict(prefs.get("targets", {}))
    aliases = {}
    for old in saved | hidden | owned | set(targets):
        if old.startswith("epic:") and old.endswith(":upcoming") and old not in catalog:
            new = old.removesuffix(":upcoming")
            if catalog.get(new, {}).get("kind") == "free":
                aliases[old] = new
                for ids in (saved, owned, hidden):
                    if old in ids:
                        ids.remove(old)
                        ids.add(new)
                if old in targets:
                    targets.setdefault(new, targets.pop(old))
    alerts = []
    for group in groups.values():
        def active(x):
            return (not x["stale"] and not x.get("coming_soon") and (not x.get("starts_at") or instant(x["starts_at"]) <= now)
                    and (not x.get("ends_at") or now < instant(x["ends_at"])))
        alternatives = [x for x in group if active(x) and x["kind"] in {"sale","regular","free","release"}
                        and x["price"] is not None and x["id"] not in hidden
                        and (x["price"] > 0 or x["kind"] == "free")]
        cheapest = min(alternatives, key=lambda x: x["price"], default=None)
        included = prefs.get("gamepass", False) and any(
            x["kind"] == "subscription" and active(x) for x in group)
        giveaway = min((z for z in group if z["kind"] == "upcoming" and z["store"] == "Epic Games"
                        and not z["stale"] and z["id"] not in hidden and z.get("starts_at")
                        and z.get("ends_at") and now < instant(z["starts_at"]) <= now+timedelta(days=14)
                        and instant(z["ends_at"]) > instant(z["starts_at"])),
                       key=lambda z: instant(z["starts_at"]), default=None)
        have = any(x["id"] in owned for x in group)
        for x in group:
            sku = x["id"]
            target = targets.get(sku)
            x.update(saved=sku in saved or target is not None, owned=have, hidden=sku in hidden,
                     subscribed=included, target=target,
                     alternatives=[z["id"] for z in group if z != x])
            if giveaway and x["kind"] in {"sale", "regular", "release"}:
                x["free_soon"] = giveaway["starts_at"]
            x.update(evaluate(x, history[sku], target=target, alternative=cheapest,
                              subscribed=included, now=now))
            if x["stale"] or x["verdict"] in ("expired", "unknown") or not active(x):
                x.update(near_low=False, target_met=False)
            if (not have and not x["hidden"] and (not included or x["kind"] == "free") and active(x)
                    and (x["target_met"] or (x["saved"] and x["verdict"] == "claim"))
                    and x["kind"] in {"sale", "regular", "release", "free"}):
                alerts.append(sku)
    ranked = sorted(catalog.values(), key=lambda x: (-x["score"], x["title"].casefold(), x["id"]))
    for index, item in enumerate(ranked, 1):
        item["rank"] = index
    return dict(items=ranked, aliases=aliases, feeds=feeds, alerts=alerts, as_of=now.isoformat(), currency="BRL",
                missing=sorted((saved | set(targets)) - catalog.keys()),
                basket=plan([x for x in ranked if x["saved"]], prefs.get("budget", 10000)))
