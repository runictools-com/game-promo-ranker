"""Snapshot por fonte e histórico de preço por SKU. Somente o coletor escreve."""
import json
import sqlite3
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from urllib.parse import urlsplit

UTC = timezone.utc
STORES = {"store.steampowered.com", "store.epicgames.com", "www.gog.com",
          "www.microsoft.com", "www.catarse.com.br", "www.xbox.com"}


def instant(value):
    dt = datetime.fromisoformat(value)
    if dt.tzinfo is None:
        raise ValueError("Data sem fuso")
    return dt.astimezone(UTC)


def money(n):
    return type(n) is int and 0 <= n <= 10**10


def init(path):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with connect(path) as db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS feed(
          slug TEXT PRIMARY KEY, success TEXT, attempt TEXT, error TEXT, size INTEGER);
        CREATE TABLE IF NOT EXISTS listings(
          slug TEXT, sku TEXT, payload TEXT, PRIMARY KEY(slug,sku));
        CREATE TABLE IF NOT EXISTS history(
          sku TEXT, at TEXT, price INTEGER NOT NULL, PRIMARY KEY(sku,at));
        CREATE TABLE IF NOT EXISTS daily(
          sku TEXT NOT NULL, day TEXT NOT NULL, price INTEGER NOT NULL, PRIMARY KEY(sku,day));
        CREATE TABLE IF NOT EXISTS floors(
          sku TEXT, source TEXT, price INTEGER, at TEXT, checked TEXT, PRIMARY KEY(sku,source));
        """)


@contextmanager
def connect(path):
    db = sqlite3.connect(path, timeout=15)
    db.row_factory = sqlite3.Row
    try:
        with db:
            yield db
    finally:
        db.close()


def validate(item):
    if not all(isinstance(item.get(k), str) and item[k].strip()
               for k in ("id", "title", "store", "kind", "url")):
        raise ValueError("Oferta sem identificação")
    u = urlsplit(item["url"])
    if u.scheme != "https" or u.netloc not in STORES or "\\" in item["url"]:
        raise ValueError("Loja não reconhecida")
    if any(item.get(k) is not None and not money(item[k]) for k in ("price", "regular")):
        raise ValueError("Preço BRL inválido")
    for k in ("starts_at", "ends_at"):
        if item.get(k) is not None:
            instant(item[k])


def observe(db, sku, stamp, price):
    db.execute("INSERT OR IGNORE INTO history VALUES(?,?,?)", (sku, stamp, price))
    floor(db, sku, "observed", price, stamp, stamp)


def floor(db, sku, source, price, at, checked):
    db.execute("""INSERT INTO floors VALUES(?,?,?,?,?) ON CONFLICT(sku,source) DO UPDATE SET
                 price=excluded.price,at=excluded.at,checked=excluded.checked
                 WHERE excluded.price < floors.price""", (sku, source, price, at, checked))


def publish(path, slug, items, now):
    if not items and slug not in {"epic_free", "catarse", "steam_releases"}:
        raise ValueError("Catálogo vazio")
    stamp = now.astimezone(UTC).isoformat()
    with connect(path) as db:
        db.execute("DELETE FROM listings WHERE slug=?", (slug,))
        for item in items:
            validate(item)
            db.execute("INSERT INTO listings VALUES(?,?,?)",
                       (slug, item["id"], json.dumps(item, ensure_ascii=False)))
            if (item["kind"] in ("sale", "regular", "release") and item.get("price") is not None
                    and not item.get("coming_soon")):
                if item.get("ends_at") and instant(item["ends_at"]) <= now:
                    continue
                if item.get("starts_at") and instant(item["starts_at"]) > now:
                    continue
                observe(db, item["id"], stamp, item["price"])
        db.execute("INSERT OR REPLACE INTO feed VALUES(?,?,?,NULL,?)", (slug, stamp, stamp, len(items)))


def failed(path, slug, now, reason):
    with connect(path) as db:
        db.execute("""INSERT INTO feed VALUES(?,NULL,?,?,0) ON CONFLICT(slug)
                   DO UPDATE SET attempt=excluded.attempt,error=excluded.error""",
                   (slug, now.isoformat(), reason))


def status(db, now):
    feeds = {}
    for row in db.execute("SELECT * FROM feed ORDER BY slug"):
        data = dict(row)
        time = instant(data["success"]) if data["success"] else None
        data["stale"] = not time or not timedelta(0) <= now - time <= timedelta(hours=36)
        feeds[data["slug"]] = data
    return feeds


def import_v1(path, file):
    """Somente os pontos comprovados. Nunca interpolar datas de observação."""
    original = json.loads(Path(file).read_text(encoding="utf-8-sig"))
    if (original.get("schema_version") != 1 or not isinstance(original.get("games"), dict)
            or not isinstance(original.get("historical", {}), dict)):
        raise ValueError("Formato da v1 inválido")
    with connect(path) as db:
        for section in ("games", "historical"):
            for appid, row in original.get(section, {}).items():
                if (not appid.isascii() or not appid.isdigit() or int(appid) <= 0
                        or row.get("country") != "BR" or row.get("currency") != "BRL"
                        or not money(row.get("low_cents"))):
                    raise ValueError("Identidade, região ou preço inválido")
                sku, low = "steam:"+appid, row["low_cents"]
                at = instant(row["low_at"]).isoformat() if row.get("low_at") else None
                if section == "historical":
                    if row.get("shop_id") != 61 or not at:
                        raise ValueError("Histórico externo sem confirmação da Steam")
                    floor(db, sku, "external", low, at, instant(row["checked_at"]).isoformat())
                else:
                    checked = instant(row["last_checked"]).isoformat()
                    if not money(row["last_price_cents"]) or low > row["last_price_cents"]:
                        raise ValueError("Último preço inválido")
                    floor(db, sku, "observed", low, at, checked)
                    if at:
                        observe(db, sku, at, low)
                    observe(db, sku, checked, row["last_price_cents"])
    return len(original["games"]), len(original.get("historical", {}))


def _unique_fields(pairs):
    # O decodificador JSON comum apagaria silenciosamente uma chave repetida.
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Chave duplicada na série diária")
    return result


def import_series(path, file):
    """Importa price_series_br_app_v2.json por dia UTC, sem inventar horários."""
    try:
        with Path(file).open(encoding="utf-8-sig") as stream:
            series = json.load(stream, parse_float=Decimal, parse_int=Decimal,
                               object_pairs_hook=_unique_fields)
    except InvalidOperation as exc:
        raise ValueError("Número inválido na série diária") from exc
    if not isinstance(series, dict) or not series:
        raise ValueError("Formato de série diária inválido")
    today = datetime.now(UTC).date()
    count = 0
    with connect(path) as db:
        # Consultas de piso e detecção de conflitos pertencem à mesma transação.
        db.execute("BEGIN IMMEDIATE")
        floors = dict(db.execute("SELECT sku, price FROM floors WHERE source='observed'"))
        for appid, points in series.items():
            sku = "steam:" + appid
            if (not appid.isascii() or not appid.isdigit() or appid.startswith("0")
                    or not money(floors.get(sku))):
                raise ValueError("AppID sem piso observado da Steam Brasil")
            if not isinstance(points, list) or not points:
                raise ValueError(f"Série diária inválida para {sku}")
            existing = dict(db.execute("SELECT day, price FROM daily WHERE sku=?", (sku,)))
            pending = []
            seen = set()
            for point in points:
                if not isinstance(point, dict) or point.keys() != {"d", "p"}:
                    raise ValueError(f"Ponto diário inválido para {sku}")
                day, amount = point["d"], point["p"]
                if not isinstance(day, str):
                    raise ValueError(f"Data inválida para {sku}")
                parsed = date.fromisoformat(day)
                if parsed.isoformat() != day or parsed > today or day in seen:
                    raise ValueError(f"Data inválida ou repetida para {sku}: {day}")
                seen.add(day)
                if (not isinstance(amount, Decimal) or not 0 < amount <= 100_000_000
                        or amount.as_tuple().exponent < -2):
                    raise ValueError(f"Preço diário inválido para {sku} em {day}")
                cents = int(amount * 100)
                if cents < floors[sku]:
                    raise ValueError(f"Preço abaixo do piso observado para {sku} em {day}")
                if day not in existing:
                    pending.append((sku, day, cents))
                elif existing[day] != cents:
                    raise ValueError(f"Conflito na série diária de {sku} em {day}")
            db.executemany("INSERT INTO daily(sku,day,price) VALUES(?,?,?)", pending)
            count += len(points)
    return count
