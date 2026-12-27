"""Regional storefront feeds. One failed request invalidates its feed, never other feeds."""
from __future__ import annotations

import json
import re
import threading
import time
import unicodedata
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from urllib.error import HTTPError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen

UTC = timezone.utc
BR = timezone(timedelta(hours=-3))
STEAM = "https://store.steampowered.com"
CATARSE = "https://www.catarse.com.br"
EPIC_FREE = "https://store-site-backend-static.ak.epicgames.com/freeGamesPromotions"
PC_GAME_PASS = "fdd9e2a7-0fee-49f6-ad69-4354098401ff"
_steam_lock = threading.Lock()
_steam_ready = 0.0


def _steam_request(request, html):
    """All Steam feeds in a refresh share the same rate limit and cooldown."""
    global _steam_ready
    with _steam_lock:
        wait = _steam_ready - time.monotonic()
        if wait > 90:
            raise ValueError("A Steam solicitou uma pausa maior que 90 segundos")
        if wait > 0:
            time.sleep(wait)
        try:
            return _request(request, html, steam=True)
        finally:
            _steam_ready = max(_steam_ready, time.monotonic() + 3.5)


def _steam_delay(header):
    if not header:
        return 90
    if header.strip().isdecimal():
        return max(3.5, int(header))
    when = parsedate_to_datetime(header)
    return max(3.5, (when - _now()).total_seconds())


def _get(url, params=None, *, body=None, html=False):
    headers = {"User-Agent": "GamePromoRanker/2.0", "Accept-Language": "pt-BR, en;q=0.7"}
    if params:
        url += "?" + urlencode(params)
    data = None
    if body is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(body).encode()
    request = Request(url, data, headers)
    if url.startswith((STEAM + "/search/results/", STEAM + "/api/appdetails?")):
        return _steam_request(request, html)
    return _request(request, html)


def _request(request, html, steam=False):
    global _steam_ready
    for attempt in range(2):
        try:
            with urlopen(request, timeout=18) as response:
                if response.status != 200 or urlsplit(response.url).scheme != "https":
                    raise ValueError("Resposta HTTP inesperada")
                raw = response.read(16_777_217)
                if len(raw) > 16_777_216:
                    raise ValueError("Resposta maior que 16 MiB")
                return raw.decode("utf-8") if html else json.loads(raw)
        except HTTPError as exc:
            retry = exc.headers.get("Retry-After")
            exc.close()
            if steam and exc.code == 429:
                delay = _steam_delay(retry)
                if attempt or delay > 90:
                    _steam_ready = time.monotonic() + delay
                    raise
                time.sleep(delay)
                continue
            retry = retry or "2"
            if (attempt or exc.code not in (429, 502, 503, 504)
                    or not retry.isdecimal() or int(retry) > 8):
                raise
            time.sleep(max(3.5, int(retry)) if steam else int(retry))


def _now():
    return datetime.now(UTC)


def _timestamp(raw):
    value = datetime.fromisoformat(raw)
    if value.tzinfo is None:
        raise ValueError("Data sem fuso horário")
    return value.astimezone(UTC)


def _iso(value):
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _money(value):
    return type(value) is int and value >= 0


def _brl(raw):
    """Displayed prices only. Never interpret a bare dollar sign as BRL."""
    compact = "".join(raw.split()) if isinstance(raw, str) else ""
    match = re.fullmatch(r"(?:R\$|BRL)(\d{1,3}(?:[.,]\d{3})*|\d+)([.,])(\d{2})", compact)
    if not match or match[2] in match[1]:
        return None
    return int(re.sub(r"\D", "", match[1]) + match[3])


def _image(src):
    if isinstance(src, str):
        if src.startswith("//"):
            src = "https:" + src
        if re.match(r"^https://[a-z0-9.-]+/", src, re.I):
            return src
    return ""


def _row(key, title, store, url, kind, price=None, regular=None, **details):
    if not isinstance(title, str) or not title.strip():
        raise ValueError(f"{store} sem título para {key}")
    src = _image(details.pop("image", None))
    if src:
        details["image"] = src
    details.setdefault("platform", "PC")
    return dict(id=key, title=title.strip(), store=store, url=url, kind=kind,
                price=price, regular=regular, **details)


def _unique(rows):
    return list({row["id"]: row for row in rows}.values())


# Steam supplies markup inside a JSON envelope. Ignore bundles and subscriptions.
class _SteamRows(HTMLParser):
    fields = {"title", "search_released", "discount_original_price", "discount_final_price"}

    def __init__(self):
        super().__init__()
        self.rows = []
        self.row = None
        self.field = None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        classes = set((attrs.get("class") or "").split())
        if tag == "a" and "search_result_row" in classes:
            self.row = attrs
            self.field = None
        if self.row is None:
            return
        if fields := self.fields & classes:
            self.field = tag, fields.pop()
        if "search_review_summary" in classes:
            self.row["tooltip"] = attrs.get("data-tooltip-html", "")
        if tag == "img" and "image" not in self.row:
            self.row["image"] = attrs.get("src")

    def handle_data(self, data):
        if self.row is not None and self.field:
            key = self.field[1]
            self.row[key] = self.row.get(key, "") + data

    def handle_endtag(self, tag):
        if self.field and self.field[0] == tag:
            self.field = None
        if tag == "a" and self.row is not None:
            self.rows.append(self.row)
            self.row = None


# Only established Steam tag IDs. A missing translation should never break prices.
_TAGS = {19: "Ação", 21: "Aventura", 9: "Estratégia", 122: "RPG", 492: "Indie",
         599: "Simulação", 597: "Casual", 699: "Corrida", 701: "Esportes",
         1685: "Cooperativo", 3859: "Multijogador", 4182: "Um jogador",
         1667: "Terror", 1695: "Mundo aberto", 1774: "Tiro", 1662: "Sobrevivência"}
_MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()


def _steam_day(raw):
    # The search page gives a day, not a launch time. Keep the Brazilian day.
    parts = raw.replace(",", "").split()
    if len(parts) != 3:
        return None
    if parts[0] in _MONTHS:
        parts[0], parts[1] = parts[1], parts[0]
    try:
        return datetime(int(parts[2]), _MONTHS.index(parts[1]) + 1, int(parts[0]), tzinfo=BR)
    except ValueError:
        return None


def _steam_row(raw, feed):
    app = raw.get("data-ds-appid", "")
    href = urlsplit(raw.get("href", ""))
    if (not re.fullmatch(r"[1-9][0-9]*", app) or href.hostname != "store.steampowered.com"
            or not href.path.startswith(f"/app/{app}/")
            or raw.get("data-ds-itemkey", "App_" + app) != "App_" + app):
        return
    tags = [int(v) for v in json.loads(raw.get("data-ds-tagids") or "[]")]
    descriptors = json.loads(raw.get("data-ds-descids") or raw.get("data-ds-content-descriptors") or "[]")
    if 9130 in tags or "3" in map(str, descriptors):
        return
    info = {"tags": [_TAGS[t] for t in tags if t in _TAGS], "image": raw.get("image")}
    summary = raw.get("tooltip", "")
    match = re.search(r"(\d{1,3})%\s+of\s+(?:the\s+)?([\d,]+)\s+user reviews?", summary, re.I)
    if match and int(match[1]) <= 100:
        total = int(match[2].replace(",", ""))
        # Steam rounds the percentage in search. This count is an estimate.
        info.update(reviews=total, positive=(total * int(match[1]) + 50) // 100)
    price = _brl(raw.get("discount_final_price"))
    regular = _brl(raw.get("discount_original_price"))
    if feed == "specials":
        if not (price and regular and price < regular):
            return
        kind = "sale"
    else:
        day = _steam_day(raw.get("search_released", ""))
        today = _now().astimezone(BR).date()
        if not day or (feed == "newreleases" and day.date() > today):
            return
        if feed == "comingsoon" and day.date() < today:
            return
        info.update(starts_at=_iso(day))
        kind = "release"
        if not price:
            regular = price = None
        elif not regular:
            regular = price
    return _row("steam:" + app, raw["title"], "Steam", f"{STEAM}/app/{app}/?cc=br",
                kind, price, regular, **info)


def _steam_search(feed, pages):
    filters = {
        "specials": dict(specials=1, sort_by="Reviews_DESC"),
        "comingsoon": dict(filter="comingsoon", sort_by="Released_ASC"),
        "newreleases": dict(filter="newreleases", sort_by="Released_DESC"),
    }
    rows = []
    seen = set()
    size = 100
    for page in range(pages or 1200):
        start = page * size
        response = _get(STEAM + "/search/results/", dict(
            category1=998, cc="br", l="english", infinite=1, count=size, start=start,
            excluded_tags="9130", excluded_content_descriptors="3", **filters[feed]))
        total = int(response["total_count"])
        if int(response.get("start", start)) != start or not response.get("success", True):
            raise ValueError(f"Steam não confirmou a página {page + 1}")
        if not pages and total > 1200 * size:
            raise ValueError("Coleta Steam excede o limite de 1200 páginas")
        html = response.get("results_html") or response.get("items_html")
        if not html and isinstance(response.get("items"), list):
            html = "".join(response["items"])
        parser = _SteamRows()
        parser.feed(html or "")
        parser.close()
        if not parser.rows and total > start:
            raise ValueError("Steam retornou uma página sem os jogos anunciados")
        if not pages and len(parser.rows) < min(total - start, size):
            raise ValueError("Steam interrompeu uma página da coleta completa")
        ids = {urlsplit(raw.get("href", "")).path for raw in parser.rows}
        if ids and ids <= seen:
            raise ValueError("Steam repetiu uma página inteira")
        seen.update(ids)
        rows.extend(item for raw in parser.rows if (item := _steam_row(raw, feed)))
        if start + size >= total:
            break
    else:
        if not pages:
            raise ValueError("Coleta Steam truncada no limite de 1200 páginas")
    if not rows:
        raise ValueError(f"Steam sem registros verificáveis em {feed}")
    return _unique(rows)


def _releases(pages):
    return _unique(_steam_search("comingsoon", pages) + _steam_search("newreleases", pages))


def _tracked(appids):
    rows = []
    for app in appids:
        if not re.fullmatch(r"[1-9][0-9]{0,9}", app) or int(app) > 4_294_967_295:
            raise ValueError("AppID inválido")
        response = _get(STEAM + "/api/appdetails", dict(appids=app, cc="br", l="english"))
        entry = response[app]
        url = f"{STEAM}/app/{app}/?cc=br"
        if entry.get("success") is False:
            # Explicit per-app unavailability must supersede yesterday's sale.
            # A broken envelope or request, however, invalidates the whole feed.
            rows.append(_row("steam:" + app, f"Steam App {app} (indisponível)",
                             "Steam", url, "regular"))
            continue
        if entry.get("success") is not True:
            raise ValueError(f"Steam não confirmou o app {app}")
        game = entry["data"]
        if str(game["steam_appid"]) != app:
            raise ValueError(f"Steam retornou outro produto para {app}")
        pricing = game.get("price_overview") or {}
        regular, price = pricing.get("initial"), pricing.get("final")
        if pricing and (pricing.get("currency") != "BRL" or not _money(regular)
                        or not _money(price) or price > regular):
            raise ValueError(f"Steam sem preço BRL verificável para {app}")
        if not price or game["type"] != "game" or game.get("is_free"):
            # No price and no evidence of a keepable license. Do not recommend
            # buying, claim a giveaway or insert a zero into the paid history.
            regular = price = None
        kind = "sale" if price and price < regular else "regular"
        rows.append(_row("steam:" + app, game["name"], "Steam", url, kind, price, regular,
                         image=game.get("header_image"),
                         coming_soon=bool((game.get("release_date") or {}).get("coming_soon"))))
    return rows


_EPIC_QUERY = """
query Deals($start: Int!, $country: String!) {
  Catalog {
    searchStore(country: $country, locale: "pt-BR", category: "games/edition/base",
                onSale: true, count: 40, start: $start, sortBy: "currentPrice", sortDir: "ASC") {
      paging { total }
      elements {
        id title productSlug offerMappings { pageSlug } catalogNs { mappings { pageSlug } }
        keyImages { type url }
        price(country: $country) { totalPrice { currencyCode originalPrice discountPrice } }
      }
    }
  }
}
"""


def _epic_page(response):
    if response.get("errors"):
        raise ValueError("A Epic recusou a consulta ao catálogo")
    page = response["data"]["Catalog"]["searchStore"]
    if not isinstance(page["elements"], list):
        raise ValueError("Catálogo Epic inválido")
    return page


def _epic_window(promotions, price, now):
    for section, active in (("promotionalOffers", True), ("upcomingPromotionalOffers", False)):
        for group in promotions.get(section) or []:
            for event in group["promotionalOffers"]:
                rule = event.get("discountSetting") or {}
                if (not _money(rule.get("discountPercentage")) or rule["discountPercentage"] != 0
                        or rule.get("discountType", "PERCENTAGE") != "PERCENTAGE"):
                    continue
                start = _timestamp(event["startDate"])
                end = _timestamp(event["endDate"])
                if end <= start:
                    raise ValueError("Epic retornou uma janela de resgate inválida")
                if (active and start <= now < end and price == 0) or (not active and now < start):
                    return "free" if active else "upcoming", _iso(start), _iso(end)


def _epic_offer(el, *, free=False):
    cost = (el.get("price") or {}).get("totalPrice") or {}
    regular, price = cost.get("originalPrice"), cost.get("discountPrice")
    if cost.get("currencyCode") != "BRL" or not _money(regular) or not _money(price):
        return
    # Holiday Vault wrappers report zero list price. Only an official, timed
    # Vault promotion can qualify without a positive list price.
    vault = (free and el.get("status") == "ACTIVE" and
             any(x.get("path") == "freegames/vaulted" for x in el.get("categories") or []))
    if not regular and not vault:
        return
    key = "epic:" + el["id"]
    info = {}
    kind = "sale"
    if free:
        window = _epic_window(el.get("promotions") or {}, price, _now())
        if not window:
            return
        kind, info["starts_at"], info["ends_at"] = window
        if kind == "upcoming":
            key += ":upcoming"
            price = None
    elif not 0 < price < regular:
        return
    paths = [x.get("pageSlug") for x in el.get("offerMappings") or []]
    paths.append(el.get("productSlug"))
    paths.extend(x.get("pageSlug") for x in (el.get("catalogNs") or {}).get("mappings") or [])
    path = next((s.removesuffix("/home") for s in paths if s
                 and re.fullmatch(r"[\w-]+(?:/[\w-]+)?", s)
                 and s not in ("[]", "null", "undefined")), None)
    if path:
        url = f"https://store.epicgames.com/pt-BR/p/{path}"
        title = el["title"]
    elif vault and kind == "upcoming" and el.get("productSlug") == "[]":
        title = "Jogo misterioso da Epic"
        url = "https://store.epicgames.com/pt-BR/free-games"
    else:
        return
    images = {x["type"]: x.get("url") for x in el.get("keyImages") or []}
    info["image"] = next((images[k] for k in ("OfferImageWide", "DieselStoreFrontWide",
                          "Thumbnail", "OfferImageTall") if images.get(k)), None)
    return _row(key, title, "Epic Games", url, kind, price, regular or None, **info)


def _epic_sales(pages):
    rows = []
    seen = set()
    for page in range(pages):
        start = page * 40
        data = _epic_page(_get("https://store.epicgames.com/graphql", body={
            "query": _EPIC_QUERY, "variables": {"start": start, "country": "BR"}}))
        total = int(data["paging"]["total"])
        keys = {el["id"] for el in data["elements"]}
        if start < total and keys <= seen:
            raise ValueError("Página da Epic vazia ou repetida")
        seen.update(keys)
        rows.extend(item for el in data["elements"] if (item := _epic_offer(el)))
        if start + 40 >= total:
            break
    if not rows:
        raise ValueError("Epic sem descontos em BRL verificáveis")
    return _unique(rows)


def _epic_free():
    data = _epic_page(_get(EPIC_FREE, dict(locale="pt-BR", country="BR", allowCountries="BR")))
    elements = data["elements"]
    if not elements or not any("promotions" in el for el in elements):
        raise ValueError("Epic não informou as janelas de resgate")
    if not any((((x.get("price") or {}).get("totalPrice") or {}).get("currencyCode") == "BRL")
               for x in elements):
        raise ValueError("Epic não confirmou a região BRL")
    return _unique(item for el in elements if (item := _epic_offer(el, free=True)))


def _gamepass():
    index = _get("https://catalog.gamepass.com/sigls/v2",
                 dict(id=PC_GAME_PASS, language="pt-br", market="BR"))
    if not isinstance(index, list):
        raise ValueError("Resposta inesperada do Game Pass")
    ids = list(dict.fromkeys(x["id"].upper() for x in index if x.get("id")))
    if not ids or not all(re.fullmatch("[A-Z0-9]{12}", pid) for pid in ids):
        raise ValueError("Catálogo PC Game Pass vazio ou inválido")
    rows = []
    for offset in range(0, len(ids), 20):
        batch = ids[offset:offset + 20]
        details = _get("https://displaycatalog.mp.microsoft.com/v7.0/products",
                       dict(market="BR", languages="pt-BR", bigIds=",".join(batch)))
        products = {p["ProductId"].upper(): p for p in details["Products"]}
        if not set(batch) <= products.keys():
            raise ValueError("A Microsoft não confirmou o lote completo do PC Game Pass")
        for pid in batch:
            local = products[pid]["LocalizedProperties"][0]
            imgs = {x.get("ImagePurpose"): x.get("Uri") for x in local.get("Images") or []}
            image = next((imgs[k] for k in ("TitledHeroArt", "SuperHeroArt", "BoxArt", "Poster")
                          if imgs.get(k)), None)
            rows.append(_row("gamepass:" + pid, local["ProductTitle"], "Xbox Game Pass",
                             f"https://www.microsoft.com/pt-br/store/productId/{pid}",
                             "subscription", image=image))
    return rows


def _gog(pages):
    rows = []
    seen = set()
    for page in range(1, pages + 1):
        data = _get("https://catalog.gog.com/v1/catalog", dict(
            limit=48, page=page, countryCode="BR", currencyCode="BRL", locale="en-US",
            productType="in:game", discounted="eq:true", order="desc:bestselling"))
        products = data["products"]
        if not isinstance(products, list) or (not products and int(data.get("productCount", 0))):
            raise ValueError("A GOG não retornou uma página válida")
        keys = {str(p["id"]) for p in products}
        if keys and keys <= seen:
            raise ValueError("A GOG repetiu uma página inteira")
        seen.update(keys)
        for product in products:
            cost = product.get("price") or {}
            original, price = _brl(cost.get("base")), _brl(cost.get("final"))
            if cost.get("currency", "BRL") != "BRL" or not price or not original or price >= original:
                continue
            link = urlsplit(product.get("storeLink") or "")
            if link.hostname not in ("gog.com", "www.gog.com"):
                continue
            if not re.fullmatch(r"/(?:[a-z]{2}/)?game/[\w-]+/?", link.path):
                continue
            rows.append(_row(f"gog:{product['id']}", product["title"], "GOG",
                             "https://www.gog.com" + link.path, "sale", price, original,
                             image=product.get("coverHorizontal")))
        if page >= int(data.get("pages", pages)) or len(products) < 48:
            break
    if not rows:
        raise ValueError("GOG sem preços em reais verificáveis")
    return _unique(rows)


# The public Catarse page embeds UTF-8 Next Flight records. Read only data,
# including byte-length-prefixed story text. Do not execute scripts.
def _flight(page):
    fragments = []
    for raw in re.findall(r"<script\b[^>]*>\s*self\.__next_f\.push\((.*?)\);?\s*</script>", page, re.S):
        packet = json.loads(raw)
        if len(packet) == 2 and packet[0] == 1 and isinstance(packet[1], str):
            fragments.append(packet[1])
    data = "".join(fragments).encode()
    cursor, records = 0, {}
    prefix = re.compile(rb"\s*([0-9a-f]+):(?:T([0-9a-f]+),)?")
    while cursor < len(data):
        head = prefix.match(data, cursor)
        if not head:
            if data[cursor:].strip():
                raise ValueError("Formato do Catarse não reconhecido")
            break
        key = head[1].decode()
        pos = head.end()
        if head[2]:
            cursor = pos + int(head[2], 16)
            if cursor > len(data):
                raise ValueError("Descrição da campanha truncada")
            records[key] = data[pos:cursor].decode()
        else:
            stop = data.find(b"\n", pos)
            cursor = stop + 1 if stop >= 0 else len(data)
            if data[pos:pos+1] in (b"[", b"{", b'"'):
                records[key] = json.loads(data[pos:cursor])
    if not records:
        raise ValueError("Catarse sem dados de campanhas")
    return records


def _catarse_data(page):
    # Each current island stores primitive values in an indexed table local to
    # that script. Resolve campaign fields only, without traversing components.
    islands = re.findall(r'<script\b[^>]*type="application/x-island"[^>]*>(.*?)</script>', page, re.S)
    if not islands:
        return _flight(page)
    records = {}
    fields = {"slug", "categoryId", "status", "isAdultContent", "goalAmount", "fundsCollected",
              "contributorsCount", "title", "summary", "story", "thumbnail", "startDate", "endDate"}
    for raw in islands:
        if '"goalAmount"' not in raw:
            continue
        table = json.loads(raw)
        if not isinstance(table, list):
            raise ValueError("Catarse retornou uma tabela de campanhas inválida")
        for row in table:
            if not isinstance(row, dict) or not {"goalAmount", "slug"} <= row.keys():
                continue
            item = {}
            for key in fields.intersection(row):
                index = row[key]
                if type(index) is not int or index < 0:
                    continue
                if index >= len(table):
                    raise ValueError("Catarse retornou uma referência incompleta")
                if not isinstance(table[index], (dict, list)):
                    item[key] = table[index]
            records[len(records)] = item
    return records


def _projects(records):
    stack = list(records.values())
    while stack:
        obj = stack.pop()
        if isinstance(obj, dict):
            if "goalAmount" in obj and re.fullmatch(r"[A-Za-z0-9_-]+", obj.get("slug") or ""):
                yield obj
            stack.extend(obj.values())
        elif isinstance(obj, list):
            stack.extend(obj)


def _fold(text):
    return "".join(c for c in unicodedata.normalize("NFD", text.lower()) if not unicodedata.combining(c))


def _campaign_candidate(project):
    goal, raised = project.get("goalAmount"), project.get("fundsCollected")
    return (project.get("status") == "Launch" and not project.get("isAdultContent")
            and _money(goal) and _money(raised) and 0 < goal <= raised
            and not re.search(r"\brpg\b|late\s*pledge|pre[- ]?venda|\b(?:sleeves?|inserts?|playmats?|tarot?)\b",
                              _fold(project.get("title") or "")))


def _boardgame(project, details):
    story = project.get("story") or ""
    if isinstance(story, str) and story.startswith("$"):
        story = details.get(story[1:], "")
    if not isinstance(story, str):
        story = ""
    intro = _fold((project.get("title") or "") + " " + (project.get("summary") or ""))
    if re.search(r"jogo (?:digital|eletronico|(?:para|de) pc)|videogame|beat.?em.?up", intro):
        return False
    evidence = intro + " " + _fold(re.sub("<[^>]*>", " ", story))
    return bool(re.search(r"\b(?:board\s*games?|jogos? de (?:tabuleiro|cartas)|card\s*games?)\b", evidence)
                or re.search(r"href=[\"']https://(?:www\.)?(?:ludopedia\.com\.br/jogo|boardgamegeek\.com/boardgame)/", story))


def _catarse():
    listing = _catarse_data(_get(CATARSE + "/category/Jogos", html=True))
    projects = {x["slug"]: x for x in _projects(listing) if x.get("categoryId") == 2}
    if not projects:
        raise ValueError("Catarse não retornou a categoria Jogos")
    rows = []
    for slug, entry in projects.items():
        if not _campaign_candidate(entry):
            continue
        url = CATARSE + "/" + slug
        details = _catarse_data(_get(url, html=True))
        project = {}
        for item in _projects(details):
            if item["slug"] == slug:
                project.update(item)
        if not project:
            raise ValueError("Catarse não confirmou o projeto " + slug)
        supporters = project.get("contributorsCount")
        if (not _campaign_candidate(project) or not _money(supporters) or supporters < 100
                or not _boardgame(project, details)):
            continue
        start, end = _timestamp(project["startDate"]), _timestamp(project["endDate"])
        if start <= _now() < end:
            image = project.get("thumbnail") or ""
            if image.startswith("/_ugc/"):
                image = CATARSE + image
            rows.append(_row("catarse:" + slug, project["title"], "Catarse", url, "campaign",
                             platform="Tabuleiro", tags=["Jogo de tabuleiro", f"{supporters} apoiadores"],
                             image=image, starts_at=_iso(start), ends_at=_iso(end)))
    return rows


def collectors(pages=5, appids=()):
    """Return independent zero-argument feeds. Zero requests full Steam deals only."""
    if type(pages) is not int or not 0 <= pages <= 400:
        raise ValueError("Informe de 0 a 400 páginas")
    tracked = tuple(dict.fromkeys(str(x) for x in appids))
    limit = pages or 5
    feeds = {
        "steam": lambda: _steam_search("specials", pages),
        "steam_releases": lambda: _releases(min(limit, 5)),
        "epic": lambda: _epic_sales(limit),
        "epic_free": _epic_free,
        "gog": lambda: _gog(limit),
        "gamepass": _gamepass,
        "catarse": _catarse,
    }
    if tracked:
        feeds["steam_tracked"] = lambda: _tracked(tracked)
    return feeds
