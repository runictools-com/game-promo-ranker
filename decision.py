"""Recomendações locais e determinísticas. Valores monetários em centavos de BRL."""

from collections import defaultdict
from datetime import datetime, timedelta, timezone
from math import log10, sqrt


LABELS = {
    "buy": "Vale comprar",
    "wait": "Espere",
    "watch": "Acompanhe",
    "claim": "Resgate grátis",
    "included": "Já incluído",
    "expired": "Encerrada",
    "unknown": "Sem confirmação",
}
PAID = {"sale", "regular", "release"}


def _amount(value):
    return value if type(value) is int and value >= 0 else None


def _brl(cents):
    return f"R$ {cents // 100},{cents % 100:02}"


def _date(value):
    try:
        stamp = datetime.fromisoformat(value)
        if stamp.tzinfo is not None:
            return stamp.astimezone(timezone.utc)
    except (ValueError, TypeError, OverflowError):
        pass
    return None


def _period(offer):
    start, end = offer.get("starts_at"), offer.get("ends_at")
    begin, finish = _date(start), _date(end)
    invalid = (start and not begin) or (end and not finish) or (begin and finish and begin >= finish)
    return begin, finish, invalid


def _history(history, now, price):
    # A menor leitura diária evita dar mais peso a dias com muitos refreshes.
    # Brindes não têm o mesmo regime de preços das cópias pagas.
    daily = {}
    for row in history:
        stamp, value = _date(row.get("at")), _amount(row.get("price"))
        if not stamp or not value or stamp > now or (now.date() - stamp.date()).days >= 365:
            continue
        day = stamp.date()
        daily[day] = min(daily.get(day, value), value)
    dates = sorted(daily)
    count = len(dates)
    span = (dates[-1] - dates[0]).days if dates else 0
    recent_dates = [d for d in dates if (now.date() - d).days < 90]
    recent = [daily[d] for d in recent_dates]
    prior = [daily[d] for d in dates if d < now.date()]
    # A mediana anterior à oferta não pode ser arrastada pelo preço de hoje.
    baseline = sorted(daily[d] for d in recent_dates if d < now.date())
    median = None
    if len(baseline) >= 2:
        left, right = (len(baseline)-1) // 2, len(baseline) // 2
        median = (baseline[left] + baseline[right] + 1) // 2
    low = min(daily.values()) if count >= 2 else None
    episodes = 0
    if price:
        # Exigir preço maior entre ocorrências. Uma semana de promoção conta uma vez.
        for before, after in zip(recent, recent[1:]):
            if before > price >= after:
                episodes += 1
    return {
        "observations": count, "days": span, "low": low,
        "previous_low": min(prior, default=None), "median": median,
        "recent_observations": len(recent), "drops": episodes,
        "recent_days": (recent_dates[-1] - recent_dates[0]).days if recent_dates else 0,
    }


def _quality(offer):
    """Limite inferior de Wilson, com intervalo bilateral de 95%."""
    n, yes = _amount(offer.get("reviews")), _amount(offer.get("positive"))
    if not n or yes is None or yes > n:
        return None, 0
    p, z = yes / n, 1.96
    lower = (p + z*z/(2*n) - z * sqrt((p * (1-p) + z*z/(4*n))/n)) / (1 + z*z/n)
    return max(0.0, lower), n


def _cheaper(offer, other, price, now):
    if not other or not price or other.get("stale"):
        return None
    if offer.get("group") and other.get("group") and offer["group"] != other["group"]:
        return None
    start, end, invalid = _period(other)
    if invalid or (start and start > now) or (end and end <= now):
        return None
    cost = _amount(other.get("price"))
    kind = other.get("kind")
    if cost is None or cost >= price:
        return None
    if (cost == 0 and kind != "free") or (cost > 0 and kind not in PAID):
        return None
    return price - cost


def evaluate(offer, history, *, target=None, alternative=None, subscribed=False, now=None):
    """Avalia uma edição. A origem deve garantir que o histórico e o par são comparáveis."""
    now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    kind = offer.get("kind")
    price = _amount(offer.get("price"))
    regular = _amount(offer.get("regular"))
    target = _amount(target)
    savings = discount = None
    if regular and price is not None and regular >= price and kind in PAID | {"free"}:
        savings = regular - price
        discount = min(99 if price else 100, (100*savings + regular//2) // regular)
    data = _history(history, now, price)
    lower, n = _quality(offer)
    external = _amount(offer.get("external_low"))
    floor = min((v for v in (data["low"], external) if v is not None), default=None)
    near = bool(price and floor and price * 100 <= floor * 110)
    expensive = bool(price and floor and price * 100 > floor * 120)
    met = target is not None and price is not None and price <= target
    cheaper = _cheaper(offer, alternative, price, now)
    start, end, invalid = _period(offer)
    reasons = []
    data.update(
        wilson=round(lower*100, 1) if lower is not None else None,
        confidence="Baixa", discount=discount, savings=savings,
        near_low=near, target_met=met, cheaper_by=cheaper, reasons=reasons,
        external_low=external,
    )

    def finish(code, score, reason):
        if reason:
            reasons.insert(0, reason)
        data.update(verdict=code, label=LABELS[code], score=max(0, min(100, round(score))),
                    eligible=code == "buy")
        return data

    if end and end <= now:
        return finish("expired", 0, "O prazo informado já terminou.")
    if offer.get("stale") or invalid:
        return finish("unknown", 0, "Confira a oferta na loja. Os dados perderam a validade.")
    if (start and start > now) or kind == "upcoming" or offer.get("coming_soon"):
        return finish("watch", 0, "A oferta ainda não começou.")
    if offer.get("owned"):
        return finish("wait", 0, "Você já tem este jogo na biblioteca.")
    if kind == "free" and price == 0:
        if end:
            reasons.append("Confira o prazo de resgate na loja.")
        return finish("claim", 100, "A loja oferece o jogo por R$ 0,00.")
    if (subscribed or offer.get("subscribed")) and kind in PAID | {"subscription"}:
        return finish("included", 0, "Jogue com seu Game Pass enquanto o título estiver no catálogo.")
    if kind == "subscription":
        return finish("watch", 0, "O acesso depende de uma assinatura ativa.")
    if kind == "campaign":
        return finish("watch", 0, "Confira os riscos, o frete e a previsão de entrega da campanha.")
    if kind not in PAID or not price:
        return finish("unknown", 0, "Não foi possível confirmar um preço de compra em reais.")

    recent = data["recent_observations"]
    median = data["median"]
    below_median = bool(median and price * 100 <= median * 85)
    strong_quality = n >= 100 and lower >= .75
    weak_quality = n >= 30 and lower < .55
    if recent >= 12 and data["recent_days"] >= 30 and n >= 100:
        data["confidence"] = "Alta"
    elif recent >= 3 or n >= 100 or external is not None:
        data["confidence"] = "Média"

    # 35 pontos para avaliações, 38 para desconto, 17 para histórico e 10 para a meta.
    volume = .40 + .60 * min(1, log10(1+n) / 5)
    quality = 35 * (lower or 0) ** 3 * volume
    score = quality + .38 * (discount or 0) + 10 * met
    score += 8 * near + 9 * below_median
    if cheaper:
        store = alternative.get("store") or "outra loja"
        reasons.append(f"Economize mais {_brl(cheaper)} em {store}.")
    if target is not None:
        if met:
            reasons.append(f"Atingiu sua meta de {_brl(target)}.")
        else:
            reasons.append(f"Faltam {_brl(price-target)} para chegar à sua meta.")
    if external is not None and external == floor:
        reasons.append(f"A mínima histórica verificada na Steam Brasil é {_brl(external)}.")
    if data["low"] is not None and data["low"] != external:
        reasons.append(f"Menor preço observado em {data['observations']} datas: {_brl(data['low'])}.")
    elif data["low"] is None and external is None:
        reasons.append("Faltam datas distintas para comparar o menor preço observado.")
    if below_median:
        reasons.append(f"Você paga {_brl(median-price)} abaixo da mediana recente de {_brl(median)}.")
    if data["drops"] >= 2:
        score -= 3
        reasons.append(f"O preço caiu até este valor ou menos {data['drops']} vezes em 90 dias.")
    if n:
        reasons.append(f"Aprovação conservadora de {data['wilson']:g}% em {n} avaliações (Wilson 95%).")
    else:
        reasons.append("Sem avaliações suficientes para estimar a aprovação.")
    if end and end - now <= timedelta(days=1):
        reasons.append("A oferta termina em até 24 horas.")

    if offer.get("free_soon") and not cheaper:
        date = _date(offer["free_soon"])
        if date and now < date <= now + timedelta(days=14):
            local = date.astimezone(timezone(timedelta(hours=-3)))
            return finish("wait", score * .3,
                          f"A Epic anunciou resgate gratuito a partir de {local:%d/%m às %H:%M} (Brasília). "
                          "Confirme a edição e o início antes de pagar.")
    if cheaper or (target is not None and not met):
        return finish("wait", score * .5, None)
    if weak_quality:
        return finish("wait", score * .5, "As avaliações pedem cautela, mesmo com desconto.")
    if expensive:
        return finish("wait", score * .6, f"O preço está mais de 20% acima de {_brl(floor)}.")
    if met:
        return finish("buy", score, None)
    if near and recent >= 3 and below_median:
        return finish("buy", score, "Perto do menor preço e pelo menos 15% abaixo da mediana recente.")
    if strong_quality and ((discount or 0) >= 50 or (near and (discount or 0) >= 25)):
        return finish("buy", score, "O desconto e as avaliações favorecem a compra.")
    return finish("watch", score, "Ainda há pouca evidência de uma boa oportunidade.")


def plan(items, budget):
    """Maximiza a soma das notas, com uma oferta por jogo e desempate pelo menor gasto.

    Fronteira de Pareto por grupo. Se houver estados demais, amostra a fronteira
    sem arredondar preços. Nesse caso, exact=False sinaliza a aproximação.
    """
    budget = _amount(budget) or 0
    groups = defaultdict(list)
    seen = set()
    for item in items:
        sku, cost, score = item.get("id"), _amount(item.get("price")), _amount(item.get("score"))
        if (not sku or sku in seen or not cost or cost > budget or not score
                or item.get("verdict") != "buy" or item.get("eligible") is False
                or item.get("saved") is False or item.get("kind", "sale") not in PAID
                or any(item.get(k) for k in ("stale", "owned", "excluded", "hidden", "subscribed"))):
            continue
        groups[item.get("group") or sku].append(item)
        seen.add(sku)

    def summarize(chosen, exact):
        total = sum(row["price"] for row in chosen)
        return {
            "ids": [row["id"] for row in chosen], "count": len(chosen),
            "total": total, "remaining": budget - total,
            "score": sum(row["score"] for row in chosen),
            "savings": sum(_amount(row.get("savings")) or 0 for row in chosen), "exact": exact,
        }

    # Se todos os melhores candidatos couberem, essa escolha já é ótima.
    winners = [min(groups[key], key=lambda i: (-i["score"], i["price"], i["id"]))
               for key in sorted(groups)]
    if sum(item["price"] for item in winners) <= budget:
        return summarize(winners, True)

    # O bit i identifica a oferta i. Mantemos uma solução por custo alcançável.
    offers = []
    states = {0: (0, 0)}
    exact = True
    limit = max(384, min(4096, 1_000_000 // max(1, len(seen))))
    for group in sorted(groups):
        candidates = states.copy()
        best = 0
        for item in sorted(groups[group], key=lambda i: (i["price"], -i["score"], i["id"])):
            if item["score"] <= best:
                continue
            best = item["score"]
            bit = 1 << len(offers)
            offers.append(item)
            for total, (points, mask) in states.items():
                new = total + item["price"]
                if new > budget:
                    break
                if points + best > candidates.get(new, (0, 0))[0]:
                    candidates[new] = (points + best, mask | bit)
        states = {}
        previous = -1
        for total in sorted(candidates):
            if candidates[total][0] > previous:
                states[total] = candidates[total]
                previous = candidates[total][0]
        if len(states) > limit:
            exact = False
            costs = list(states)
            keep = [costs[i * (len(costs)-1) // (limit-1)] for i in range(limit)]
            states = {cost: states[cost] for cost in keep}

    _, mask = states[max(states)]
    chosen = [row for i, row in enumerate(offers) if mask & (1 << i)]
    return summarize(chosen, exact)
