"""Conversão local de wishlist pública, favoritos da v1 e manifestos Steam."""

import argparse
import json
from pathlib import Path
import re
from urllib.parse import urlsplit
from urllib.request import Request, urlopen
from xml.etree import ElementTree


def _public(url):
    request = Request(url, headers={"User-Agent": "GamePromoRanker/2.0", "Accept-Language": "pt-BR"})
    try:
        with urlopen(request, timeout=15) as response:
            payload = response.read(8_000_001)
    except OSError as error:
        raise ValueError("Não foi possível consultar a Steam. Confira o perfil e a conexão.") from error
    if len(payload) > 8_000_000:
        raise ValueError("A resposta da Steam excede o limite de 8 MB.")
    return payload


def _steamid(profile):
    value = profile.strip()
    if re.fullmatch(r"[0-9]{17}", value):
        return value
    address = urlsplit(value if "://" in value else "https://" + value)
    host = address.netloc.lower()
    if host == "steamcommunity.com":
        path = re.fullmatch(r"/(id|profiles)/([^/]+)(?:/wishlist)?/?", address.path)
    elif host == "store.steampowered.com":
        path = re.fullmatch(r"/wishlist/(id|profiles)/([^/]+)/?", address.path)
    else:
        path = None
    if address.scheme not in ("http", "https") or not path:
        raise ValueError("Informe o SteamID64 ou uma URL pública do perfil ou da wishlist Steam.")
    kind, name = path.groups()
    if kind == "profiles":
        if not re.fullmatch(r"[0-9]{17}", name):
            raise ValueError("O SteamID64 deve ter 17 dígitos.")
        return name
    if not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", name):
        raise ValueError("Nome de perfil Steam inválido.")
    xml = _public(f"https://steamcommunity.com/id/{name}/?xml=1")
    try:
        root = ElementTree.fromstring(xml)
    except ElementTree.ParseError as error:
        raise ValueError("A Steam não retornou um perfil público válido.") from error
    sid = root.findtext("steamID64", "").strip()
    if not re.fullmatch(r"[0-9]{17}", sid):
        raise ValueError("Não foi possível identificar o perfil Steam.")
    return sid


def _sku(appid):
    if (type(appid) not in (str, int) or not re.fullmatch(r"[1-9][0-9]{0,9}", str(appid))
            or int(appid) > 4_294_967_295):
        raise ValueError("A lista contém um AppID Steam inválido.")
    return f"steam:{appid}"


def wishlist(profile: str) -> list[str]:
    """Retorna IDs da lista pública. Uma resposta ausente ou privada gera ValueError."""
    sid = _steamid(profile)
    raw = _public(f"https://api.steampowered.com/IWishlistService/GetWishlist/v1/?steamid={sid}")
    try:
        rows = json.loads(raw)["response"]["items"]
    except (ValueError, KeyError, TypeError) as error:
        raise ValueError("Wishlist Steam privada, inexistente ou indisponível.") from error
    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
        raise ValueError("O formato da wishlist Steam é inválido.")
    return list(dict.fromkeys(_sku(row.get("appid")) for row in rows))


def favorites(path):
    """Lê o array de AppIDs da v1 ou um objeto com appids ou ssr_favs."""
    values = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    if isinstance(values, dict):
        values = values.get("ssr_favs", values.get("appids"))
    if isinstance(values, str):
        values = json.loads(values)
    if not isinstance(values, list):
        raise ValueError("Esperava uma lista JSON de AppIDs ou um objeto com ssr_favs ou appids.")
    return list(dict.fromkeys(_sku(value) for value in values))


def installed(folder):
    """Somente os aplicativos com manifesto na pasta indicada, inclusive compartilhados."""
    folder = Path(folder)
    if not folder.is_dir():
        raise ValueError(f"Pasta de manifestos Steam não encontrada: {folder}")
    ids = []
    for manifest in sorted(folder.glob("appmanifest_*.acf")):
        name = re.fullmatch(r"appmanifest_([0-9]+)\.acf", manifest.name, re.I)
        if not name or not manifest.is_file():
            continue
        body = manifest.read_text(encoding="utf-8-sig")
        found = re.search(r'(?im)^\s*"appid"\s+"([0-9]+)"', body)
        if not found or found[1] != name[1]:
            raise ValueError(f"AppID ausente ou inconsistente no manifesto {manifest.name}.")
        ids.append(_sku(found[1]))
    if not ids:
        raise ValueError(f"Nenhum manifesto Steam encontrado em {folder}.")
    return ids


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--wishlist", metavar="PERFIL", help="SteamID64 ou URL de perfil ou wishlist pública")
    cli.add_argument("--favorites", action="append", default=[], type=Path, metavar="JSON",
                     help="favoritos v1 em JSON (pode repetir)")
    cli.add_argument("--steamapps", action="append", default=[], type=Path, metavar="PASTA",
                     help="pasta steamapps a tratar como biblioteca instalada (pode repetir)")
    cli.add_argument("-o", "--output", required=True, type=Path, metavar="JSON",
                     help="novo arquivo de preferências para importar no GamePromoRanker")
    args = cli.parse_args(argv)
    if not (args.wishlist or args.favorites or args.steamapps):
        cli.error("Informe --wishlist, --favorites ou --steamapps.")
    if args.output.exists():
        cli.error("O arquivo de saída já existe. Escolha outro nome.")
    try:
        saved = [sku for path in args.favorites for sku in favorites(path)]
        owned = [sku for folder in args.steamapps for sku in installed(folder)]
        if args.wishlist:
            saved.extend(wishlist(args.wishlist))
        prefs = dict(saved=list(dict.fromkeys(saved)), owned=list(dict.fromkeys(owned)),
                     hidden=[], targets={}, budget=10000, gamepass=False)
        if len(prefs["saved"]) > 10_000 or len(prefs["owned"]) > 30_000:
            raise ValueError("O perfil suporta até 10.000 favoritos e 30.000 itens na biblioteca.")
        with args.output.open("x", encoding="utf-8") as stream:
            json.dump(prefs, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
    except (OSError, ValueError) as error:
        cli.error(str(error))
    print(f"{args.output} — {len(prefs['saved'])} favoritos e {len(prefs['owned'])} aplicativos instalados.")
    if args.steamapps:
        print("Confira os instalados antes de importar. Manifestos podem incluir jogos compartilhados e ferramentas.")


if __name__ == "__main__":
    main()
