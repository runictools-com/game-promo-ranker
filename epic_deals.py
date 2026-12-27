#!/usr/bin/env python3
"""
Epic Games Store — Promoções
============================
Lista jogos EM DESCONTO na Epic (GraphQL público da loja, locale/preço BR) e
gera um JSON consumido pela aba "Promoções Epic" do frontend.

Mesmo espírito da aba Steam, MAS a Epic não expõe % de reviews — então não há
score Wilson nem blocos de sentimento. Ordenamos por desconto e, principalmente,
marcamos os jogos que estão **mais baratos que na Steam** (cruzando os títulos
com o data/games.json gerado pelo steam_sale_ranker).

  python epic_deals.py --json data/epic_games.json
"""
import argparse
import json
import os
import re
import sys
import tempfile
import unicodedata
from datetime import datetime, timezone

import requests

from catalog_snapshot import select_catalog
from price_history_store import brl_cents

EPIC_GQL   = "https://store.epicgames.com/graphql"
STORE_BASE = "https://store.epicgames.com/pt-BR/p/"
HEADERS    = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Firefox/124.0",
    "Content-Type": "application/json",
}

# Corta shovelware (asset flips de R$ ~20 com "desconto" perpétuo de 95%).
MIN_ORIG_BRL = 25.0
MIN_DISCOUNT = 20

SEARCH_QUERY = """
query searchStoreQuery($category:String,$count:Int,$country:String!,$locale:String,$onSale:Boolean,$sortBy:String,$sortDir:String,$start:Int){
  Catalog{
    searchStore(category:$category,count:$count,country:$country,locale:$locale,onSale:$onSale,sortBy:$sortBy,sortDir:$sortDir,start:$start){
      paging{count total}
      elements{
        id title
        seller{name}
        keyImages{type url}
        productSlug
        catalogNs{mappings{pageSlug}}
        offerMappings{pageSlug}
        price(country:$country){ totalPrice{discountPrice originalPrice currencyCode} }
      }
    }
  }
}
"""


def _img(el: dict) -> str:
    imgs = {k.get("type"): k.get("url")
            for k in (el.get("keyImages") or []) if k.get("url")}
    for t in ("OfferImageWide", "DieselStoreFrontWide", "featuredMedia",
              "Thumbnail", "OfferImageTall", "ProductLogo"):
        if imgs.get(t):
            return imgs[t]
    return next(iter(imgs.values()), "")


def _slug(el: dict) -> str:
    # A URL da oferta identifica a edição. O catálogo pode apontar para o jogo base.
    paths = [m.get("pageSlug") for m in el.get("offerMappings") or []]
    paths.append(el.get("productSlug"))
    paths.extend(m.get("pageSlug") for m in (el.get("catalogNs") or {}).get("mappings") or [])
    for slug in paths:
        if (isinstance(slug, str) and slug not in ("null", "undefined")
                and re.fullmatch(r"[\w-]+(?:/[\w-]+)?", slug)):
            return slug.removesuffix("/home")
    return ""


def _epic_page(response):
    if not isinstance(response, dict) or response.get("errors"):
        raise ValueError("Erro no catálogo da Epic")
    page = ((response.get("data") or {}).get("Catalog") or {}).get("searchStore") or {}
    if not isinstance(page.get("elements"), list) or not page["elements"]:
        raise ValueError("Página da Epic vazia ou inválida")
    return page


def _norm_title(title: str) -> str:
    """Normalize typography, preserving edition identity for price comparisons."""
    s = (title or "").replace("™", "").replace("®", "").replace("©", "")
    s = "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c))
    s = re.sub(r"[\W_]+", " ", s.casefold())
    return re.sub(r"\s+", " ", s).strip()


def _fmt_brl(cents):
    whole, fraction = divmod(cents, 100)
    return "R$ " + f"{whole:,}".replace(",", ".") + f",{fraction:02d}"


def fetch_epic_deals():
    """Pagina o searchStore (onSale) e devolve a lista crua de jogos em desconto."""
    games, start, total = [], 0, 1
    seen = set()
    while start < total and start < 1000:
        variables = {
            "category": "games/edition/base", "count": 40, "country": "BR",
            "locale": "pt-BR", "onSale": True, "sortBy": "currentPrice",
            "sortDir": "ASC", "start": start,
        }
        r = requests.post(EPIC_GQL, headers=HEADERS,
                          json={"query": SEARCH_QUERY, "variables": variables}, timeout=25)
        r.raise_for_status()
        ss = _epic_page(r.json())
        total = (ss.get("paging") or {}).get("total")
        if type(total) is not int or total <= start:
            raise ValueError("Paginação da Epic inconsistente")
        before = len(seen)
        for el in ss["elements"]:
            key = el.get("id")
            if not key:
                raise ValueError("Oferta Epic sem identificação")
            if key not in seen:
                seen.add(key)
                games.append(el)
        if len(seen) == before:
            raise ValueError("Página da Epic repetida")
        start += len(ss["elements"])
    return games


def build_entries(raw):
    """Converte elementos crus em entries limpas, filtrando shovelware."""
    out, seen = [], set()
    for el in raw:
        tp  = (el.get("price") or {}).get("totalPrice") or {}
        if tp.get("currencyCode") != "BRL":
            continue
        disc_cents = tp.get("discountPrice")
        orig_cents = tp.get("originalPrice")
        if type(disc_cents) is not int or type(orig_cents) is not int:
            continue
        if disc_cents <= 0:            # 100% off = grátis → vai na aba Grátis, não aqui
            continue
        if orig_cents <= 0:
            continue
        sale_brl = disc_cents / 100.0
        orig_brl = orig_cents / 100.0
        discount = round(100 * (orig_brl - sale_brl) / orig_brl)
        if orig_brl < MIN_ORIG_BRL or discount < MIN_DISCOUNT:
            continue
        slug = _slug(el)
        title = el.get("title")
        if not title:
            continue
        key = (title, slug)
        if key in seen:
            continue
        seen.add(key)
        out.append({
            "title":      title,
            "norm":       _norm_title(title),
            "seller":     (el.get("seller") or {}).get("name") or "",
            "cover":      _img(el),
            "url":        STORE_BASE + slug if slug else "https://store.epicgames.com/pt-BR/sale",
            "orig_price": _fmt_brl(orig_cents),
            "sale_price": _fmt_brl(disc_cents),
            "sale_brl":   round(sale_brl, 2),
            "discount":   discount,
        })
    return out


def load_steam_index(games_json_path):
    """Compara somente títulos inequívocos de um catálogo ou prévia Steam recente."""
    idx, ambiguous = {}, set()
    catalog = select_catalog(games_json_path)
    for block in catalog.get("blocks") or []:
        for g in block.get("games") or []:
            if g.get("currency") != "BRL" or g.get("country", "BR") != "BR":
                continue
            url = g.get("url") or ""
            if not isinstance(url, str) or not isinstance(g.get("name"), str):
                continue
            app = re.match(r"https://store\.steampowered\.com/app/([1-9][0-9]*)(?:/|$)", url)
            if not app or str(g.get("appid", app[1])) != app[1]:
                continue
            key = _norm_title(g.get("name", ""))
            value = g.get("sale_price")
            if not isinstance(value, str) or not re.fullmatch(
                    r"R\$\s*(?:\d{1,3}(?:\.\d{3})+,\d{2}|\d+[,.]\d{2})", value.strip()):
                continue
            price = brl_cents(value)
            if not key or not price or key in ambiguous:
                continue
            if key in idx and (idx[key]["appid"] != app[1] or idx[key]["price_cents"] != price):
                ambiguous.add(key)
                del idx[key]
                continue
            idx[key] = {"price_cents": price, "price_brl": price / 100, "appid": app[1],
                        "name": g["name"], "url": url}
    return idx


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", default="data/epic_games.json")
    args = ap.parse_args()

    now = datetime.now(timezone.utc)
    try:
        games = build_entries(fetch_epic_deals())
        if not games:
            raise ValueError("Nenhuma oferta elegível da Epic em BRL")
    except Exception as e:
        print(f"[erro] falha ao buscar Epic: {e}", file=sys.stderr)
        sys.exit(1)

    # Comparação cross-store: Steam games.json fica no mesmo diretório de saída.
    steam_idx = load_steam_index(
        os.path.join(os.path.dirname(args.json) or ".", "games.json"))
    cheaper = 0
    for g in games:
        s = steam_idx.get(g["norm"])
        g["on_steam"] = bool(s)
        g["cheaper_than_steam"] = False
        if s:
            g["steam_price"] = _fmt_brl(s["price_cents"])
            g["steam_url"] = s["url"]
            saved = s["price_cents"] - brl_cents(g["sale_price"])
            if saved > 0:
                g["cheaper_than_steam"] = True
                percent = 100 * saved / s["price_cents"]
                g["steam_save_pct"] = round(percent) or round(percent, 2)
                cheaper += 1
        g.pop("norm", None)            # campo interno, não vai pro JSON

    # Ordena: mais-barato-que-Steam → também na Steam (jogo "real") → maior desconto → menor preço.
    games.sort(key=lambda g: (not g["cheaper_than_steam"], not g["on_steam"],
                              -g["discount"], g["sale_brl"]))

    payload = {
        "generated_at":       now.isoformat(timespec="seconds"),
        "generated_at_human": datetime.now().strftime("%d/%m/%Y %H:%M"),
        "total":              len(games),
        "cheaper_than_steam": cheaper,
        "games":              games,
    }

    path = args.json
    out_dir = os.path.dirname(path) or "."
    os.makedirs(out_dir, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=out_dir, suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=1)
    os.replace(tmp, path)
    print(f"[ok] {len(games)} promocoes Epic ({cheaper} mais baratas que na Steam) -> {path}")


if __name__ == "__main__":
    main()
