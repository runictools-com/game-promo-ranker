"""Cenário ilustrativo isolado. Nenhum preço aqui é uma cotação real."""
from datetime import timedelta

import storage


def seed(database, now):
    storage.init(database)
    with storage.connect(database) as db:
        if db.execute("SELECT 1 FROM feed LIMIT 1").fetchone():
            # Evita o acúmulo de séries sintéticas ao reiniciar a demonstração.
            for table in ("feed", "listings", "history", "floors"):
                db.execute(f"DELETE FROM {table}")
    rows = []
    for appid, title, regular, price, prior, approval, tags in (
        (1145360, "Hades", 7499, 2249, 2999, 98, ["Ação", "Roguelike"]),
        (367520, "Hollow Knight", 2799, 1399, 999, 96, ["Metroidvania"]),
        (588650, "Dead Cells", 4749, 2374, 2374, 92, ["Roguelike"]),
        (504230, "Celeste", 3699, 924, 1399, 97, ["Plataforma"]),
        (413150, "Stardew Valley", 4799, 2399, 2399, 98, ["Simulação"]),
        (387290, "Ori and the Blind Forest: Definitive Edition", 3999, 1999, 999, 95, ["Plataforma"]),
        (105600, "Terraria", 3299, 2499, 2499, 95, ["Sobrevivência"]),
    ):
        sku = f"steam:{appid}"
        rows.append(dict(id=sku, title=title, platform="PC", kind="sale", store="Steam",
                         url=f"https://store.steampowered.com/app/{appid}/?cc=br",
                         image=f"https://shared.fastly.steamstatic.com/store_item_assets/steam/apps/{appid}/header.jpg",
                         price=price, regular=regular, tags=tags, positive=approval*1000, reviews=100000,
                         ends_at=(now+timedelta(hours=16)).isoformat()))
        with storage.connect(database) as db:
            for days, amount in [(80,regular), (60,prior), (47,regular), (33,prior), (21,regular), (3,regular)]:
                storage.observe(db, sku, (now-timedelta(days=days)).isoformat(), amount)
    storage.publish(database, "steam", rows, now)
    storage.publish(database, "gog", [
        dict(id="gog:demo", title="Stardew Valley", platform="PC", kind="sale", store="GOG",
             price=1999, regular=4799, url="https://www.gog.com/game/stardew_valley")], now)
