"""GamePromoRanker 2.0. Serviço local de leitura e operações sobre dados transitórios."""
import argparse
from contextlib import asynccontextmanager
from threading import Event, Thread
import ipaddress
import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path
from typing import Annotated

from fastapi import FastAPI, HTTPException
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from fastapi.openapi.docs import get_swagger_ui_html
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

import storage
from radar import radar

BASE = Path(__file__).resolve().parent
SKU = Annotated[str, StringConstraints(pattern=r"^[a-z0-9_-]+:[a-zA-Z0-9_.:-]{1,160}$")]
Cents = Annotated[int, Field(strict=True, ge=0, le=100_000_000)]


class Preferences(BaseModel):
    """Valores em centavos. Chaves por oferta, como steam:1145360. Dados não persistidos."""
    model_config = ConfigDict(extra="forbid")
    saved: list[SKU] = Field(default_factory=list, max_length=10000)
    hidden: list[SKU] = Field(default_factory=list, max_length=10000)
    owned: list[SKU] = Field(default_factory=list, max_length=30000)
    targets: dict[SKU, Cents] = Field(default_factory=dict, max_length=5000)
    budget: Cents = 10000
    gamepass: bool = False


def utcnow():
    return datetime.now(storage.UTC)


def create_app(database, *, demo=False, periodic=None):
    storage.init(database)

    @asynccontextmanager
    async def lifespan(_):
        stop = Event()
        if periodic:
            action, interval = periodic
            def repeat():
                while not stop.is_set():
                    try:
                        action()
                    except Exception as exc:
                        print(f"Atualização falhou: {type(exc).__name__}", file=sys.stderr)
                    stop.wait(interval)
            Thread(target=repeat, daemon=True, name="coleta").start()
        try:
            yield
        finally:
            stop.set()
    api = FastAPI(lifespan=lifespan, title="GamePromoRanker", version="2.0.0", redoc_url=None, docs_url=None,
                  description="Preços BRL em centavos. Consulte /api/radar para personalizar. "
                  "As operações são de leitura e não fazem compras nem gravam seu perfil.")
    api.add_middleware(GZipMiddleware, minimum_size=1024)
    api.mount("/assets", StaticFiles(directory=BASE/"assets"), name="assets")

    @api.middleware("http")
    async def headers(request, call_next):
        response = await call_next(request)
        response.headers.update({"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
                                 "Referrer-Policy": "no-referrer", "X-Frame-Options": "DENY"})
        return response

    @api.get("/docs", include_in_schema=False)
    def docs():
        return get_swagger_ui_html(openapi_url="/openapi.json", title="GamePromoRanker · API",
                                   swagger_js_url="/assets/swagger-ui-bundle.js",
                                   swagger_css_url="/assets/swagger-ui.css",
                                   swagger_favicon_url="/assets/captain.png",
                                   swagger_ui_parameters={"validatorUrl": None})

    @api.get("/", include_in_schema=False)
    def index():
        return FileResponse(BASE/"web/index.html")

    api.mount("/web", StaticFiles(directory=BASE/"web", check_dir=False), name="web")

    @api.get("/healthz", summary="Saúde do serviço e validade de cada fonte")
    def health():
        with storage.connect(database) as db:
            feeds = storage.status(db, utcnow())
        fresh = [x for x in feeds.values() if not x["stale"] and not x["error"]]
        return dict(version="2.0.0", demo=demo, feeds=feeds,
                    status="empty" if not feeds else "ok" if len(fresh)==len(feeds) else "degraded")

    @api.post("/api/radar", summary="Classificar ofertas, conferir metas e otimizar a cesta")
    def personalize(profile: Preferences):
        """Retorna items por score, alerts e missing por SKU, feeds e basket.
        Os preços da oferta e os totais são inteiros em centavos de real.
        A cesta considera apenas jogos salvos com indicação de compra.
        """
        result = radar(database, profile.model_dump(), utcnow())
        return dict(result, demo=demo)

    @api.get("/api/radar", summary="Consultar ranking geral sem preferências")
    def public():
        return personalize(Preferences())

    @api.get("/api/history/{sku}", summary="Consultar histórico completo por loja e edição",
             responses={404: {"description": "Não há observações para o SKU"}})
    def history(sku: SKU):
        with storage.connect(database) as db:
            rows = [dict(x) for x in db.execute(
                "SELECT at,price FROM history WHERE sku=? ORDER BY at", (sku,))]
            dates = {(point["at"][:10], point["price"]) for point in rows}
            rows.extend({"at": day, "price": price, "precision": "day"}
                        for day, price in db.execute("SELECT day,price FROM daily WHERE sku=?", (sku,))
                        if (day, price) not in dates)
            rows.sort(key=lambda point: point["at"])
            floors = [dict(x) for x in db.execute("SELECT * FROM floors WHERE sku=?", (sku,))]
        if not rows and not floors:
            raise HTTPException(404, "Ainda não há preços observados para esta oferta.")
        return dict(id=sku, currency="BRL", points=rows, floors=floors, demo=demo)
    return api


def refresh(database, jobs):
    storage.init(database)
    errors = []
    with ThreadPoolExecutor(max_workers=3) as executor:
        tasks = {executor.submit(fn): slug for slug, fn in jobs.items()}
        for task in as_completed(tasks):
            slug = tasks[task]
            try:
                rows = task.result()
                storage.publish(database, slug, rows, utcnow())
                print(f"{slug}: {len(rows)} registros", flush=True)
            except Exception as exc:
                errors.append(slug)
                reason = type(exc).__name__
                storage.failed(database, slug, utcnow(), reason)
                print(f"{slug}: {reason}. Último catálogo preservado.", file=sys.stderr)
    return int(bool(errors))


def private_host(host):
    ip = ipaddress.IPv4Address(host)
    if not (ip.is_loopback or any(ip in ipaddress.ip_network(block)
            for block in ("10.0.0.0/8", "192.168.0.0/16", "172.16.0.0/12"))):
        raise ValueError("Use loopback ou o IP privado da máquina na rede doméstica.")
    return str(ip)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=Path(os.getenv("GPR_DATA", BASE/"data")))
    commands = parser.add_subparsers(dest="action", required=True)
    serve = commands.add_parser("serve", help="Iniciar o painel na rede privada")
    serve.add_argument("--host", type=private_host, default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8177)
    serve.add_argument("--demo", action="store_true", help="Amostra isolada, preços fictícios")
    serve.add_argument("--every", type=int, choices=range(1, 25), metavar="HORAS",
                       help="Atualizar ao iniciar e depois a cada 1 a 24 horas")
    serve.add_argument("--pages", type=int, default=5, help="0 percorre as ofertas Steam até o fim")
    serve.add_argument("--profile", type=Path, help="JSON privado para reconsultar AppIDs Steam")
    collect = commands.add_parser("refresh", help="Atualizar sem descartar a última coleta válida")
    collect.add_argument("--pages", type=int, default=5, help="0 percorre as ofertas Steam até o fim")
    collect.add_argument("--profile", type=Path, help="Reconsultar também os jogos Steam salvos")
    collect.add_argument("--only", nargs="+", help="Selecionar fontes pelo identificador")
    migration = commands.add_parser("import-v1", help="Importar uma cópia privada de steam_price_history.json")
    migration.add_argument("file", type=Path)
    migration.add_argument("--series", type=Path, help="Série diária Steam BRL da versão anterior")
    report = commands.add_parser("report", help="Relatório JSON para automações locais")
    report.add_argument("--profile", type=Path)
    report.add_argument("--demo", action="store_true")
    args = parser.parse_args()
    demo = getattr(args, "demo", False)
    db = args.data/("demo.sqlite3" if demo else "ranker.sqlite3")
    if demo:
        from sample import seed
        seed(db, utcnow())
    profile = Preferences.model_validate_json(args.profile.read_bytes()) if getattr(args, "profile", None) else Preferences()
    periodic = None
    if demo and getattr(args, "every", None):
        parser.error("Não é possível atualizar a amostra com dados reais")
    if args.action == "refresh" or getattr(args, "every", None):
        from sources import collectors
        if not 0 <= args.pages <= 400:
            parser.error("Informe de 0 a 400 páginas")
        tracked = sorted({x.split(":")[1] for x in set(profile.saved) | set(profile.targets)
                          if x.startswith("steam:") and x[6:].isdigit()})
        jobs = collectors(pages=args.pages, appids=tracked)
        if getattr(args, "only", None):
            if set(args.only)-jobs.keys():
                parser.error("Fontes disponíveis: "+", ".join(jobs))
            jobs = {x: jobs[x] for x in args.only}
        if args.action == "refresh":
            return refresh(db, jobs)
        periodic = (lambda: refresh(db, jobs), args.every * 3600)
    storage.init(db)
    if args.action == "import-v1":
        games, records = storage.import_v1(db, args.file)
        print(f"{games} registros locais e {records} mínimos externos processados.")
        if args.series:
            count = storage.import_series(db, args.series)
            print(f"{count} preços diários processados.")
    elif args.action == "report":
        result = radar(db, profile.model_dump(), utcnow())
        print(json.dumps(dict(result, demo=demo), ensure_ascii=True))
    else:
        import uvicorn
        uvicorn.run(create_app(db, demo=demo, periodic=periodic), host=args.host, port=args.port, access_log=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
