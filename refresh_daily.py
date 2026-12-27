"""Run daily collectors independently; a failure does not stop other sources."""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from catalog_snapshot import fresh, read_payload


def timeout_for(script):
    # During seasonal sales the catalog alone can take > 30 min. History
    # scans tens of thousands of IDs in paced batches with checkpoints.
    return 3 * 3600 if script in {"steam_sale_ranker.py", "steam_history_daily.py",
                                   "steam_historical_import.py"} else 1800


# Keep the Steam catalog and its persisted BRL minima first: these power the
# primary deal list and its purple/yellow historical-low states. Auxiliary
# stores may fail or rate-limit without delaying those core facts.
JOBS = [('steam_sale_ranker.py', 'games.json', None),
        ('steam_history_daily.py', 'steam_price_history.json', []),
        ('steam_historical_import.py', 'steam_price_history.json', []),
        ('discovery.py', 'discovery.json', []),
        ('steam_releases.py', 'releases.json', []),
        ('free_games.py', 'free_games.json', []),
        ('epic_deals.py', 'epic_games.json', []),
        ('gamepass.py', 'gamepass.json', []),
        ('gamepass_prices.py', 'gamepass_prices.json', ['--max-lookups', '600'])]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--data-dir', default='data')
    parser.add_argument('--pages', type=int, default=20)
    parser.add_argument('--quick-start', action='store_true',
                        help='Publish a separate partial Steam list when no fresh snapshot exists')
    args = parser.parse_args()
    folder = Path(args.data_dir).resolve()
    folder.mkdir(parents=True, exist_ok=True)
    jobs = [(script, output, [str(args.pages)] if options is None else options)
            for script, output, options in JOBS]
    if args.quick_start:
        now = datetime.now(timezone.utc)
        if not any(fresh(read_payload(folder / name), now)
                   for name in ('games.json', 'games_preview.json')):
            jobs.insert(0, ('steam_sale_ranker.py', 'games_preview.json', ['--preview-pages', '40']))
    results = []
    for script, output, options in jobs:
        print(f'\n[start] {script}', flush=True)
        started = time.monotonic()
        source = 'steam_preview' if output == 'games_preview.json' else script
        results.append({'source': source, 'status': 'running',
                        'started_at': datetime.now(timezone.utc).isoformat()})
        def checkpoint():
            temp = folder / 'refresh_status.json.tmp'
            temp.write_text(json.dumps({'jobs': results}, indent=2), encoding='utf-8')
            os.replace(temp, folder / 'refresh_status.json')
        checkpoint()
        try:
            run = subprocess.run([sys.executable, '-B', '-X', 'utf8', '-u', str(Path(__file__).parent / script), *options,
                                  '--json', str(folder / output)], timeout=timeout_for(script), check=False,
                                 creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
                                 stdout=sys.stdout, stderr=sys.stderr)
            status = 'ok' if run.returncode == 0 else 'failed'
        except subprocess.TimeoutExpired:
            status = 'timeout'
        except OSError:
            status = 'failed'
        results[-1].update(status=status, finished_at=datetime.now(timezone.utc).isoformat(),
                           seconds=round(time.monotonic() - started, 2))
        checkpoint()
        print(f'[done] {script}: {status}', flush=True)
    return 0 if all(row['status'] == 'ok' for row in results) else 1


if __name__ == '__main__':
    sys.exit(main())
