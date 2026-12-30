"""Read-only presentation of the persisted Steam BR minimum."""
from datetime import datetime, timezone, timedelta
from urllib.parse import urlparse
from price_history_store import cents_valid, timestamp, HistoryError


def attach_low(game, appid, history, now=None):
    now = now or datetime.now(timezone.utc)
    def entry(section):
        records = history.get(section, {}) if isinstance(history, dict) else {}
        record = records.get(str(appid)) if isinstance(records, dict) else None
        if (isinstance(record, dict) and cents_valid(record.get('low_cents'))
                and record.get('currency') == 'BRL' and record.get('country') == 'BR'):
            return record
        return {}

    record = entry('games')
    external = entry('historical')
    try:
        url = urlparse(external.get('source_url')) if isinstance(external.get('source_url'), str) else None
        verified = (external.get('shop_id') == 61
                    and isinstance(external.get('source'), str) and bool(external['source'].strip())
                    and url is not None and url.scheme == 'https' and url.hostname == 'isthereanydeal.com'
                    and timestamp(external.get('low_at')) <= timestamp(external.get('checked_at')) <= now)
    except (HistoryError, ValueError, TypeError):
        verified = False
    historical = bool(verified and (not record or external['low_cents'] <= record['low_cents']))
    winner = external if historical else record
    game['price_low'] = None
    if not winner:
        return game
    cents = winner['low_cents']
    def recent(value):
        try:
            stamp = datetime.fromisoformat(value.replace('Z', '+00:00'))
            return stamp.tzinfo is not None and timedelta(0) <= now-stamp <= timedelta(hours=36)
        except (AttributeError, TypeError, ValueError):
            return False
    game['price_low'] = dict(price_cents=cents, currency='BRL', store='Steam Brasil',
        historical=historical, source_url=external.get('source_url') if historical else None,
        source=external.get('source') if historical else 'GamePromo',
        history_checked_at=external.get('checked_at') if historical else None,
        first_seen=record.get('first_seen'), low_at=winner.get('low_at'),
        last_checked=record.get('last_checked'), observation_days=len(record['observation_dates']) if isinstance(record.get('observation_dates'), list) else 0,
        at_low=recent(record.get('last_checked')) and record.get('last_price_cents') == cents,
        new_low=recent(record.get('new_low_at')) and recent(record.get('last_checked')) and record.get('last_price_cents') == cents)
    return game
