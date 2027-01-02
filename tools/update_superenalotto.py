#!/usr/bin/env python3
"""Append new Italian SuperEnalotto (6/90 + Jolly + SuperStar) draws from lotteryextreme.com to public/superenalotto_it.csv.

Standard library only. Usage:
    python tools/update_superenalotto.py            # update the file (commit is done by the workflow)
    python tools/update_superenalotto.py --dry-run  # show what would be added
    python tools/update_superenalotto.py --check    # validate the whole archive only

CSV: Draw;Year;Date;N1;N2;N3;N4;N5;N6;Jolly;SuperStar (new draws on top, N1..N6 ascending).
The layout and the number rules are the same as in sayisal_tr.csv, so the archive code is shared.

Exit codes: 0 - success or nothing to do; 1 - validation / network error.
"""

import argparse
import datetime as dt
import os
import re
import sys
import time
from zoneinfo import ZoneInfo

from update_sayisal import (
    HERE, BALLS_RE, LI_RE, PICK, REQUEST_INTERVAL, UpdateError,
    build_content, format_line, http_request, read_data, validate_archive, validate_new_draws, write_data,
)

DATA_FILE = os.path.normpath(os.path.join(HERE, "..", "public", "superenalotto_it.csv"))
DRAW_URL = "https://www.lotteryextreme.com/superenalotto/winning_numbers({date})"
HEADER = "Draw;Year;Date;N1;N2;N3;N4;N5;N6;Jolly;SuperStar"

# В отличие от Турции, в Италии есть переход на летнее время
IT_TZ = ZoneInfo("Europe/Rome")
# Сегодняшний тираж (20:00) запрашиваем только после 21:00 по Италии
TODAY_CUTOFF_HOUR = 21
SATURDAY, SUNDAY = 5, 6

# Заголовок тиража на странице: «<h1>Results Superenalotto 209/2026<br>2026-12-31  &nbsp; Thursday</h1>»
TITLE_RE = re.compile(r"Results\s+Superenalotto\s+(\d+)/(\d{4})\s*<br>\s*(\d{4}-\d{2}-\d{2})", re.I)
JOLLY_RE = re.compile(r"Jolly\s*(?:<br>)?\s*<ul class='displayball'[^>]*>(.*?)</ul>", re.S | re.I)
SUPERSTAR_RE = re.compile(r"Superstar\s*(?:<br>)?\s*<ul class='displayball'[^>]*>(.*?)</ul>", re.S | re.I)


def one_ball(regex, html, name, date):
    match = regex.search(html)
    balls = [int(x) for x in LI_RE.findall(match.group(1))] if match else []
    if len(balls) != 1:
        raise UpdateError(f"Draw page {date}: expected one {name} ball, got {balls}")
    return balls[0]


def parse_draw_page(html, expected_date):
    """Разобрать страницу тиража: (номер за год, дата, [6 чисел по возрастанию, Jolly, SuperStar]) или None."""
    if html is None:
        return None
    main = BALLS_RE.search(html)
    if not main:
        return None
    title = TITLE_RE.search(html)
    if not title:
        raise UpdateError(f"Draw page {expected_date} has balls but no title with draw number")
    number, year, date = int(title.group(1)), int(title.group(2)), dt.date.fromisoformat(title.group(3))
    if date != expected_date:
        print(f"  WARNING: requested {expected_date}, page shows draw of {date}; ignored")
        return None
    if year != date.year:
        raise UpdateError(f"Draw page {date}: draw number belongs to year {year}")
    balls = [int(x) for x in LI_RE.findall(main.group(1))]
    if len(balls) != PICK:
        raise UpdateError(f"Draw page {date}: expected {PICK} main balls, got {balls}")
    jolly = one_ball(JOLLY_RE, html, "Jolly", date)
    star = one_ball(SUPERSTAR_RE, html, "SuperStar", date)
    return number, date, sorted(balls) + [jolly, star]


def fetch_page(date, _last=[0.0]):
    """Страница тиража; между запросами к сайту держим паузу."""
    time.sleep(max(0.0, REQUEST_INTERVAL - (time.monotonic() - _last[0])))
    try:
        body = http_request(DRAW_URL.format(date=date.isoformat()), not_found_ok=True)
    finally:
        _last[0] = time.monotonic()
    return None if body is None else body.decode("utf-8", errors="replace")


def collect_new_draws(last_date, now_it, fetch):
    """Новые тиражи после last_date по возрастанию даты.

    Проверяем каждый день, а не только вт/чт/пт/сб: около праздников тиражи переносят на понедельник.
    По воскресеньям тиражей не бывает, но источник иногда показывает субботний тираж под
    воскресной датой — такой тираж возвращаем на субботу.
    """
    end = now_it.date() if now_it.hour >= TODAY_CUTOFF_HOUR else now_it.date() - dt.timedelta(days=1)
    found = {}
    day = last_date + dt.timedelta(days=1)
    while day <= end:
        parsed = parse_draw_page(fetch(day), day)
        if parsed is None:
            print(f"  {day} ({day:%a}): no draw")
        else:
            number, date, balls = parsed
            if date.weekday() == SUNDAY:
                saturday = date - dt.timedelta(days=1)
                if saturday in found or saturday <= last_date:
                    raise UpdateError(f"Draw #{number} is dated Sunday {date}, but {saturday} already has a draw")
                print(f"  WARNING: source dates draw #{number} as Sunday {date}, using {saturday}")
                date = saturday
            found[date] = (number, date, balls)
            print(f"  {date} ({date:%a}): #{number} {' '.join(map(str, balls[:PICK]))} J{balls[PICK]} S{balls[PICK + 1]}")
        day += dt.timedelta(days=1)
    return [found[d] for d in sorted(found)]


def recheck_last(row, fetch):
    """Сверить последний тираж архива с источником ещё раз: опечатки там исправляют задним числом.

    Второго независимого источника нет, поэтому расхождение — ошибка (workflow упадёт и придёт письмо).
    """
    number, date, balls = row
    for day in [date] + ([date + dt.timedelta(days=1)] if date.weekday() == SATURDAY else []):
        try:
            parsed = parse_draw_page(fetch(day), day)
        except UpdateError as e:
            print(f"WARNING: recheck of {date} skipped: {e}")
            return
        if parsed is None or parsed[0] != number:
            continue
        if parsed[2] != balls:
            raise UpdateError(f"Source changed draw #{number} of {date}: archive {balls}, now {parsed[2]}")
        print(f"Recheck of {date}: OK")
        return
    print(f"WARNING: draw #{number} of {date} is not on the source site")


def load_archive(text):
    return validate_archive(text, header=HEADER, partial_first_year=True)


def run_check(path):
    rows = load_archive(read_data(path))
    print(f"Archive OK: {len(rows)} draws, {rows[-1][1]}..{rows[0][1]}, last #{rows[0][0]}")
    return 0


def run_update(dry_run, now_it=None, fetch=fetch_page, text=None, path=DATA_FILE):
    if text is None:
        text = read_data(path)
    rows = load_archive(text)
    last_number, last_date, _ = rows[0]
    print(f"File last draw: #{last_number} {last_date} ({len(rows)} draws)")

    draws = collect_new_draws(last_date, now_it or dt.datetime.now(IT_TZ), fetch)
    if not draws:
        recheck_last(rows[0], fetch)
        print("No new draws, nothing to do.")
        return 0

    validate_new_draws(last_number, last_date, draws)
    new_lines = [format_line(*d) for d in reversed(draws)]
    for line in new_lines:
        print("  + " + line)
    content = build_content(text, new_lines)
    load_archive(content)
    if dry_run:
        print("Dry run: file not written.")
        return 0
    write_data(content, path)
    print(f"File updated: now {len(rows) + len(new_lines)} draws, last {draws[-1][1]}.")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dry-run", action="store_true", help="do not write the file")
    parser.add_argument("--check", action="store_true", help="validate the archive and exit")
    parser.add_argument("--file", default=DATA_FILE, help="CSV to update")
    args = parser.parse_args(argv)
    try:
        if args.check:
            return run_check(args.file)
        return run_update(args.dry_run, path=args.file)
    except UpdateError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
