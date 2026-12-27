#!/usr/bin/env python3
"""
Game Promo Ranker — backend Flask
=================================
Serve a interface clássica e os snapshots de cada fonte.

  GET /api/games
      Devolve o JSON gerado 1x/dia pelo cron (steam_sale_ranker.py --json).
      Lê de DATA_FILE (default: data/games.json). Inclui a data de geração.

  GET /api/steam-user?profile=<vanity-ou-url>
      Consulta a wishlist pública. Para incluir a biblioteca, o cliente
      pode enviar perfil e chave opcional no corpo JSON de POST /api/steam-user.
      Devolve {"ok":true,"wishlist":[appids],"owned":[appids]} ou
      {"ok":false,"error":"..."} em caso de perfil privado / inexistente.

Tudo é same-origin (front + API no mesmo host) → sem CORS.
"""

import os
import gzip
from functools import lru_cache
from pathlib import Path
from threading import RLock
from catalog_snapshot import select_catalog
import re
import json
from datetime import datetime, timedelta, timezone
import xml.etree.ElementTree as ET

import requests
from flask import Flask, jsonify, request, send_from_directory
from gamepass_view import enrich_gamepass
from price_history_view import attach_low

# ─── Config ───────────────────────────────────────────────────────────────────

BASE_DIR    = os.path.dirname(os.path.abspath(__file__))
STATIC_DIR  = os.path.join(BASE_DIR, "static")
# Caminho do JSON gerado pelo cron. Override via env DATA_FILE.
DATA_FILE   = os.environ.get(
    "DATA_FILE", os.path.join(BASE_DIR, "data", "games.json")
)
# JSON de jogos grátis (Epic + PSN), gerado por free_games.py no cron.
FREE_FILE   = os.environ.get(
    "FREE_FILE", os.path.join(BASE_DIR, "data", "free_games.json")
)
# JSON de promoções da Epic (com comparação vs Steam), gerado por epic_deals.py.
EPIC_FILE   = os.environ.get(
    "EPIC_FILE", os.path.join(BASE_DIR, "data", "epic_games.json")
)
# JSON do Xbox Game Pass PC (catálogo + chegaram/saíram), gerado por gamepass.py.
GAMEPASS_FILE = os.environ.get(
    "GAMEPASS_FILE", os.path.join(BASE_DIR, "data", "gamepass.json")
)
HTTP_TIMEOUT = 10  # segundos — todos os fetches externos
DISCOVERY_FILE = os.environ.get("DISCOVERY_FILE", os.path.join(BASE_DIR, "data", "discovery.json"))
RELEASES_FILE = os.environ.get("RELEASES_FILE", os.path.join(BASE_DIR, "data", "releases.json"))

# Headers de browser (a Steam bloqueia/limita user-agents "robôs").
BROWSER_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:124.0) "
        "Gecko/20100101 Firefox/124.0"
    ),
    "Accept-Language": "en-US,en;q=0.9",
    "Accept": "application/json, text/javascript, text/xml, */*; q=0.01",
}

app = Flask(__name__, static_folder=None)
app.config["MAX_CONTENT_LENGTH"] = 65536
app.json.ensure_ascii = False
_cache_lock = RLock()


@app.after_request
def response_headers(response):
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Content-Type-Options"] = "nosniff"
    if request.path.startswith("/api/") or request.path == "/healthz":
        response.headers["Cache-Control"] = "no-store"
    return response


def revision(path):
    try:
        info = os.stat(path)
        return str(path), info.st_mtime_ns, info.st_size, info.st_ino
    except OSError:
        return str(path), None


def history_revision():
    return revision(os.environ.get("STEAM_HISTORY_FILE",
                    os.path.join(os.path.dirname(DATA_FILE), "steam_price_history.json")))


@lru_cache(maxsize=1)
def _history(version):
    # Immutable snapshots are replaced atomically. Keep only the read model.
    try:
        with open(version[0], encoding="utf-8-sig") as handle:
            value = json.load(handle)
        if isinstance(value, dict):
            return {k: value[k] for k in ("games", "historical", "last_run")
                    if isinstance(value.get(k), dict)}
    except (OSError, ValueError):
        pass
    return {}

# ─── Frontend estático ────────────────────────────────────────────────────────

@app.route("/")
def index():
    return send_from_directory(STATIC_DIR, "index.html")


@app.route("/favicon.svg")
def favicon():
    # favicon.svg vive na raiz do projeto (mantido junto do gerador)
    return send_from_directory(BASE_DIR, "favicon.svg", mimetype="image/svg+xml")


@app.route("/static/<path:filename>")
def static_files(filename):
    return send_from_directory(STATIC_DIR, filename)

# ─── /api/games ───────────────────────────────────────────────────────────────

def load_price_history():
    with _cache_lock:
        return _history(history_revision())


@lru_cache(maxsize=1)
def _games(full, preview, history_key, minute):
    payload = select_catalog(full[0], allow_stale=True)
    if not payload:
        return None
    history = _history(history_key)
    for block in payload["blocks"]:
        for game in block["games"]:
            attach_low(game, game.get("appid"), history)
    body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return body, gzip.compress(body, compresslevel=3)

@app.route("/api/games")
def api_games():
    """Devolve o JSON gerado pelo cron. 503 se ainda não houver dados."""
    with _cache_lock:
        bodies = _games(revision(DATA_FILE), revision(Path(DATA_FILE).with_name("games_preview.json")),
                        history_revision(), int(datetime.now(timezone.utc).timestamp() // 60))
    if not bodies:
        return jsonify({
            "ok": False,
            "error": "dados ainda nao gerados — rode o cron (steam_sale_ranker.py --json)",
            "blocks": [],
        }), 503
    compressed = request.accept_encodings["gzip"] > 0
    response = app.response_class(bodies[int(compressed)], mimetype="application/json")
    response.headers["Vary"] = "Accept-Encoding"
    if compressed:
        response.headers["Content-Encoding"] = "gzip"
    return response

# ─── /api/free-games ──────────────────────────────────────────────────────────

@app.route("/api/free-games")
def api_free_games():
    """JSON de jogos grátis (Epic): current/upcoming/history. 503 se ainda vazio."""
    if not os.path.exists(FREE_FILE):
        return jsonify({
            "ok": False,
            "error": "jogos gratis ainda nao coletados — rode o cron (free_games.py)",
            "current": [], "upcoming": [], "history": [],
        }), 503
    directory = os.path.dirname(FREE_FILE) or "."
    return send_from_directory(directory, os.path.basename(FREE_FILE),
                               mimetype="application/json")

# ─── /api/epic-games ──────────────────────────────────────────────────────────

@app.route("/api/epic-games")
def api_epic_games():
    """JSON de promoções da Epic (com comparação cross-store vs Steam). 503 se vazio."""
    if not os.path.exists(EPIC_FILE):
        return jsonify({
            "ok": False,
            "error": "promocoes Epic ainda nao coletadas — rode o cron (epic_deals.py)",
            "games": [],
        }), 503
    directory = os.path.dirname(EPIC_FILE) or "."
    return send_from_directory(directory, os.path.basename(EPIC_FILE),
                               mimetype="application/json")

# ─── /api/gamepass ────────────────────────────────────────────────────────────

@app.route("/api/gamepass")
def api_gamepass():
    """JSON do Xbox Game Pass PC: catalog + added + removed. 503 se ainda vazio."""
    if not os.path.exists(GAMEPASS_FILE):
        return jsonify({
            "ok": False,
            "error": "catalogo Game Pass ainda nao coletado — rode o cron (gamepass.py)",
            "added": [], "removed": [], "catalog": [],
        }), 503
    with open(GAMEPASS_FILE, encoding="utf-8-sig") as handle:
        payload = json.load(handle)
    prices_file = os.environ.get('GAMEPASS_PRICES_FILE', os.path.join(os.path.dirname(GAMEPASS_FILE), 'gamepass_prices.json'))
    try:
        with open(prices_file, encoding='utf-8-sig') as handle:
            comparison = json.load(handle)
    except (OSError, ValueError):
        comparison = {}
    payload = enrich_gamepass(payload, comparison)
    history = load_price_history()
    for section in ('catalog', 'added', 'removed'):
        for game in payload.get(section, []):
            price = (comparison.get('prices') or {}).get(game.get('id')) or {}
            attach_low(game, price.get('appid'), history)
    response = jsonify(payload)
    response.headers['Cache-Control'] = 'no-store'
    return response

# ─── /api/steam-user ──────────────────────────────────────────────────────────

# Aceita: URL completa, ".../id/<vanity>", ".../profiles/<steamid64>", ou só o vanity.
@app.route("/api/releases")
def api_releases():
    try:
        with open(RELEASES_FILE, encoding="utf-8") as stream:
            data = json.load(stream)
        if not isinstance(data, dict) or not isinstance(data.get("releases"), list):
            raise ValueError("invalid snapshot")
    except (OSError, ValueError):
        return jsonify(ok=False, error="Calendário ainda sem dados verificados.", releases=[]), 503
    try:
        until = datetime.fromisoformat(data["valid_until"].replace("Z", "+00:00"))
        data["stale"] = bool(data.get("stale")) or until.tzinfo is None or until < datetime.now(timezone.utc)
    except (KeyError, TypeError, ValueError):
        data["stale"] = True
    history = load_price_history()
    for game in data['releases']:
        attach_low(game, game.get('appid'), history)
    response = jsonify(data)
    response.headers["Cache-Control"] = "no-store"
    return response


@app.route("/api/discovery")
def api_discovery():
    """Serve discovery snapshots without renewing the collection timestamp."""
    try:
        with open(DISCOVERY_FILE, encoding="utf-8") as stream:
            data = json.load(stream)
        if not isinstance(data, dict):
            raise ValueError("invalid snapshot")
    except (OSError, ValueError):
        return jsonify(ok=False, error="Radar ainda sem dados verificados.",
                       campaigns=[], events=[], indie_games=[], sources=[]), 503
    now = datetime.now(timezone.utc)
    def expired(value, date_end=False, state=""):
        try:
            value = str(value)
            stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
            if len(value) == 10 and date_end:
                offset = -5 if state == "AC" else -4 if state in {"AM", "RR", "RO", "MT", "MS"} else -3
                stamp = stamp.replace(hour=23, minute=59, second=59, microsecond=999999,
                                      tzinfo=timezone(timedelta(hours=offset)))
            if stamp.tzinfo is None:
                stamp = stamp.replace(tzinfo=timezone.utc)
            return stamp < now
        except (TypeError, ValueError):
            return True
    stale = expired(data.get("valid_until"))
    data["stale"] = stale
    data["campaigns"] = [c for c in data.get("campaigns", [])
                         if not stale and not expired(c.get("valid_until"))
                         and not expired(c.get("end_date"), date_end=True)]
    data["events"] = [{**e, "stale": expired(e.get("valid_until"), date_end=True, state=e.get("state", ""))}
                      for e in data.get("events", []) if not expired(e.get("end_date"), date_end=True, state=e.get("state", ""))]
    data["indie_games"] = [] if stale else [g for g in data.get("indie_games", [])
                                           if not expired(g.get("valid_until"))]
    response = jsonify(data)
    response.headers["Cache-Control"] = "no-store"
    return response


_RE_ID       = re.compile(r"steamcommunity\.com/id/([^/?#]+)", re.IGNORECASE)
_RE_PROFILES = re.compile(r"steamcommunity\.com/profiles/(\d+)", re.IGNORECASE)
_RE_STEAMID  = re.compile(r"^\d{17}$")
_RE_APIKEY   = re.compile(r"^[0-9A-Fa-f]{32}$")


def _parse_profile(raw: str):
    """
    Normaliza a entrada do usuário em (kind, value):
      kind == 'id'        → vanity URL  (.../id/<value>)
      kind == 'profiles'  → steamid64   (.../profiles/<value>)
    Retorna (None, None) se não der pra extrair nada.
    """
    s = (raw or "").strip()
    if not s:
        return None, None

    m = _RE_PROFILES.search(s)
    if m:
        return "profiles", m.group(1)

    m = _RE_ID.search(s)
    if m:
        return "id", m.group(1)

    # Sem URL: se forem 17 dígitos é um steamid64, senão tratamos como vanity.
    bare = s.rstrip("/").split("/")[-1]
    if _RE_STEAMID.match(bare):
        return "profiles", bare
    # remove um eventual "@" colado por engano e espaços
    bare = bare.lstrip("@").strip()
    if bare:
        return "id", bare
    return None, None


def _resolve_steamid64(kind: str, value: str):
    """
    Devolve (steamid64:str|None, erro:str|None).
      - kind=='profiles' → value já é o steamID64.
      - kind=='id'       → resolve o vanity via id/<vanity>/?xml=1 → <steamID64>.
    Os endpoints atuais da Steam (wishlist/owned) exigem o steamID64 numérico;
    o XML do perfil é o único caminho público p/ resolver um vanity sem API key.
    """
    if kind == "profiles":
        return value, None
    try:
        r = requests.get(
            f"https://steamcommunity.com/id/{value}/",
            params={"xml": 1}, headers=BROWSER_HEADERS, timeout=HTTP_TIMEOUT,
        )
    except requests.RequestException:
        return None, "falha de rede ao resolver o perfil"
    if r.status_code != 200:
        return None, "perfil nao encontrado"
    try:
        root = ET.fromstring(r.content)
    except ET.ParseError:
        return None, "perfil nao encontrado"
    # <response><error>The specified profile could not be found.</error></response>
    err = root.find("error")
    if err is not None and (err.text or "").strip():
        return None, "perfil nao encontrado (confira o nome/URL)"
    sid = root.find("steamID64")
    if sid is not None and (sid.text or "").strip().isdigit():
        return sid.text.strip(), None
    return None, "nao foi possivel resolver o steamID64 do perfil"


def _fetch_wishlist(steamid64: str):
    """
    Wishlist pública via IWishlistService/GetWishlist/v1 (SEM API key — endpoint
    atual; o antigo store.../wishlistdata foi descontinuado pela Steam em 2024).
    Retorna (appids:list[int]|None, erro:str|None). None = privada/indisponível.
    """
    try:
        r = requests.get(
            "https://api.steampowered.com/IWishlistService/GetWishlist/v1/",
            params={"steamid": steamid64},
            headers=BROWSER_HEADERS, timeout=HTTP_TIMEOUT,
        )
    except requests.RequestException:
        return None, "falha de rede ao buscar a wishlist"
    if r.status_code != 200:
        return None, "wishlist privada (deixe a lista de desejos publica na Steam)"
    try:
        data = r.json()
    except ValueError:
        return None, "resposta invalida da wishlist"
    items = (data.get("response") or {}).get("items")
    if items is None:
        # response == {} → wishlist privada (ou inexistente)
        return None, "wishlist privada (deixe a lista de desejos publica na Steam)"
    appids: list[int] = []
    for it in items:
        ap = it.get("appid")
        if isinstance(ap, int):
            appids.append(ap)
        elif str(ap).isdigit():
            appids.append(int(ap))
    return appids, None


def _fetch_owned(steamid64: str, api_key: str):
    """
    Biblioteca via IPlayerService/GetOwnedGames — REQUER API key. A Steam fechou
    o acesso anônimo à biblioteca em 2024 (games?xml=1 redireciona p/ /login), e
    GetOwnedGames sem key responde 401. Sem key → aviso não-fatal (não erro).
    Retorna (appids:list[int]|None, aviso/erro:str|None).
    """
    if not api_key:
        return None, ("remover jogos que voce ja tem precisa de uma API key "
                      "opcional — a Steam fechou o acesso anonimo a biblioteca")
    try:
        r = requests.get(
            "https://api.steampowered.com/IPlayerService/GetOwnedGames/v1/",
            params={
                "key": api_key, "steamid": steamid64,
                "include_appinfo": 0, "include_played_free_games": 1,
                "format": "json",
            },
            headers=BROWSER_HEADERS, timeout=HTTP_TIMEOUT,
        )
    except requests.RequestException:
        return None, "falha de rede ao buscar a biblioteca"
    if r.status_code in (401, 403):
        return None, "API key invalida (a comparacao de wishlist segue funcionando)"
    if r.status_code != 200:
        return None, "biblioteca indisponivel no momento"
    try:
        data = r.json()
    except ValueError:
        return None, "resposta invalida da biblioteca"
    games = (data.get("response") or {}).get("games")
    if games is None:
        return None, "detalhes de jogo privados (deixe 'Detalhes do jogo: Publico')"
    appids: list[int] = []
    for g in games:
        ap = g.get("appid")
        if isinstance(ap, int):
            appids.append(ap)
        elif str(ap).isdigit():
            appids.append(int(ap))
    return appids, None


@app.route("/api/steam-user", methods=["GET", "POST"])
def api_steam_user():
    options = request.get_json(silent=True) if request.method == "POST" else request.args
    if "key" in request.args:
        return jsonify(ok=False, error="Use POST com JSON para a chave Steam."), 400
    if (not isinstance(options, dict) or not isinstance(options.get("profile"), str)
            or not isinstance(options.get("key", ""), str)):
        return jsonify(ok=False, error="Informe o perfil Steam."), 400
    profile_raw = options["profile"].strip()
    api_key = options.get("key", "").strip()
    if api_key and not _RE_APIKEY.match(api_key):
        api_key = ""  # key malformada → ignora e segue só com a wishlist

    kind, value = _parse_profile(profile_raw)
    if not kind:
        return jsonify({
            "ok": False,
            "error": "informe seu perfil, ex.: https://steamcommunity.com/id/seu_perfil",
        })

    # Endpoints atuais exigem o steamID64; resolvemos o vanity primeiro.
    steamid64, sid_err = _resolve_steamid64(kind, value)
    if not steamid64:
        return jsonify({"ok": False, "error": sid_err or "perfil nao encontrado"})

    # Wishlist é o recurso principal (sem key); owned é opcional (precisa key).
    wishlist, w_err = _fetch_wishlist(steamid64)
    owned,    o_err = _fetch_owned(steamid64, api_key)

    if wishlist is None:
        return jsonify({"ok": False, "error": w_err or "wishlist privada ou nao encontrada"})

    return jsonify({
        "ok": True,
        "profile": {"steamid64": steamid64},
        "wishlist": sorted(set(wishlist or [])),
        "owned":    sorted(set(owned or [])),
        # aviso não-fatal quando a biblioteca não veio (sem key / privada)
        "warnings": [o_err] if (owned is None and o_err) else [],
    })

# ─── Healthcheck ──────────────────────────────────────────────────────────────

@app.route("/healthz")
def healthz():
    now = datetime.now(timezone.utc)

    def snapshot(path):
        try:
            with open(path, encoding="utf-8-sig") as stream:
                value = json.load(stream)
            return value if isinstance(value, dict) else {}
        except (OSError, ValueError):
            return {}

    def fresh(value):
        try:
            stamp = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
            age = (now - stamp.astimezone(timezone.utc)).total_seconds()
            return stamp.tzinfo is not None and 0 <= age <= 36 * 3600
        except (TypeError, ValueError):
            return False

    games = snapshot(DATA_FILE)
    history = load_price_history()
    history_run = history.get("last_run", {}) if isinstance(history.get("last_run"), dict) else {}
    checks = {
        "data_present": bool(games.get("blocks")),
        "catalog_complete": isinstance(games.get("coverage"), dict) and games["coverage"].get("complete_catalog") is True,
        "catalog_fresh": fresh(games.get("generated_at")),
        "history_present": bool(history.get("games")) and bool(history.get("historical")),
        "history_fresh": history_run.get("status") == "ok" and fresh(history_run.get("finished_at")),
    }
    body = {"ok": all(checks.values()), **checks,
            "preview_fresh": fresh(snapshot(Path(DATA_FILE).with_name("games_preview.json")).get("generated_at")),
            "jobs": snapshot(Path(DATA_FILE).with_name("refresh_status.json")).get("jobs", []),
            "catalog_generated_at": games.get("generated_at"),
            "history_finished_at": history_run.get("finished_at")}
    return jsonify(body), 200 if body["ok"] else 503


if __name__ == "__main__":
    # Local development. The Windows station uses Waitress.
    app.run(host="127.0.0.1", port=8000, debug=False)
