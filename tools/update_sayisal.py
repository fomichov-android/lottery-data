#!/usr/bin/env python3
"""Append new Turkish Çılgın Sayısal Loto (6/90 + Joker + SuperStar) draws from lotobak.com.tr (fast) or lotteryextreme.com (fallback)
to public/sayisal_tr.csv.

Standard library only. Usage:
    python tools/update_sayisal.py            # update the file (commit is done by the workflow)
    python tools/update_sayisal.py --dry-run  # show what would be added
    python tools/update_sayisal.py --check    # validate the whole archive only

CSV: Draw;Year;Date;N1;N2;N3;N4;N5;N6;Joker;SuperStar (new draws on top, N1..N6 ascending).
Joker is the 7th ball from the same 1..90 machine; SuperStar is a separate 1..90 machine.
SuperStar is empty where the source has no value.

Exit codes: 0 - success or nothing to do; 1 - validation / network error.
"""

import argparse
import datetime as dt
import os
import re
import sys
import time
import urllib.error
import urllib.request

import lotobak

HERE = os.path.dirname(os.path.abspath(__file__))
DATA_FILE = os.path.normpath(os.path.join(HERE, "..", "public", "sayisal_tr.csv"))
DRAW_URL = "https://www.lotteryextreme.com/turkey/sayisal-loto({date})"

# Обезличенный браузерный User-Agent: никаких контактов/персональных данных в заголовках
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36"
)
TIMEOUT = 30
RETRIES = 3
RETRY_PAUSE = 5
REQUEST_INTERVAL = 2.0  # не чаще одного запроса к сайту раз в 2 секунды

LOTOBAK_GAME = "cilgin-sayisal-loto"
LOTOBAK_EXTRAS = ("Joker", "SüperStar")

HEADER = "Draw;Year;Date;N1;N2;N3;N4;N5;N6;Joker;SuperStar"
BALL_MIN, BALL_MAX, PICK = 1, 90, 6
FIELDS = 3 + PICK + 2
# Турция с 2016 года живёт в UTC+3 без перехода на летнее время
TR_TZ = dt.timezone(dt.timedelta(hours=3), "TRT")
# Регулярные дни тиражей: понедельник, среда, суббота (date.weekday())
DRAW_WEEKDAYS = {0, 2, 5}
# Сегодняшний тираж (21:30) запрашиваем у lotteryextreme только после 23:00 по Турции
TODAY_CUTOFF_HOUR = 23

DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
# Заголовок тиража на странице: «Wednesday 16th December 2026 (150)<BR>»
TITLE_RE = re.compile(
    r">\s*[A-Z][a-z]+day\s+(\d{1,2})(?:st|nd|rd|th)\s+([A-Za-z]+)\s+(\d{4})\s*\((\d+)\)\s*<"
)
BALLS_RE = re.compile(r"<ul class='displayball'[^>]*>(.*?)</ul>", re.S)
JOKER_RE = re.compile(r"Joker\s*<ul class='displayball'[^>]*>(.*?)</ul>", re.S)
SUPERSTAR_RE = re.compile(r"Super\s*(?:<br>)?\s*Star\s*<ul class='displayball'[^>]*>(.*?)</ul>", re.S | re.I)
LI_RE = re.compile(r"<li[^>]*>\s*(\d+)")
MONTHS = {m: i for i, m in enumerate(
    ["January", "February", "March", "April", "May", "June", "July",
     "August", "September", "October", "November", "December"], start=1)}


class UpdateError(Exception):
    pass


# ---------------------------------------------------------------- сеть

def http_request(url, data=None, headers=None, method=None, not_found_ok=False):
    """Вернуть тело ответа (bytes); ретраи на сетевые ошибки и 5xx/429.

    not_found_ok=True: на HTTP 404 вернуть None (у lotteryextreme так выглядит «тиража нет»).
    """
    hdrs = {"User-Agent": USER_AGENT}
    hdrs.update(headers or {})
    last_err = None
    for attempt in range(1, RETRIES + 1):
        req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
                return resp.read()
        except urllib.error.HTTPError as e:
            e.read()
            if e.code == 404 and not_found_ok:
                return None
            if e.code < 500 and e.code != 429:
                raise UpdateError(f"HTTP {e.code} for {safe_url(url)}") from None
            last_err = f"HTTP {e.code}"
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            last_err = type(e).__name__ + ": " + str(getattr(e, "reason", e))
        if attempt < RETRIES:
            print(f"  retry {attempt}/{RETRIES - 1} for {safe_url(url)} ({last_err})")
            time.sleep(RETRY_PAUSE)
    raise UpdateError(f"Request failed after {RETRIES} attempts: {safe_url(url)} ({last_err})")


def safe_url(url):
    return url


def read_data(path):
    """Прочитать CSV из репозитория (байт-в-байт, без перевода строк)."""
    with open(path, encoding="utf-8", newline="") as f:
        return f.read()


def write_data(content, path):
    """Записать CSV в репозиторий; коммит и публикацию делает workflow."""
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(content)


class SitePoller:
    """Загрузка страниц тиражей с паузой между запросами."""

    def __init__(self, interval=REQUEST_INTERVAL):
        self.interval = interval
        self._last = None

    def fetch(self, date):
        if self._last is not None:
            wait = self.interval - (time.monotonic() - self._last)
            if wait > 0:
                time.sleep(wait)
        try:
            body = http_request(DRAW_URL.format(date=date.isoformat()), not_found_ok=True)
        finally:
            self._last = time.monotonic()
        return None if body is None else body.decode("utf-8", errors="replace")


# ---------------------------------------------------------------- чистая логика

def parse_draw_page(html, expected_date=None):
    """Разобрать страницу тиража: (номер за год, дата, [6 чисел по возрастанию, Joker, SuperStar]) или None.

    SuperStar = None, если на странице его нет.

    None — на странице нет блока с шарами (тиража на эту дату нет).
    Если дата в заголовке страницы не совпадает с запрошенной — тоже None
    (сайт показал другой тираж), с предупреждением.
    """
    if html is None:
        return None
    balls_m = BALLS_RE.search(html)
    if not balls_m:
        return None
    title_m = TITLE_RE.search(html)
    if not title_m:
        raise UpdateError("Draw page has balls but no title with draw number")
    day, month_name, year, number = title_m.groups()
    if month_name not in MONTHS:
        raise UpdateError(f"Unknown month in draw title: {month_name!r}")
    date = dt.date(int(year), MONTHS[month_name], int(day))
    if expected_date is not None and date != expected_date:
        print(f"  WARNING: requested {expected_date}, page shows draw of {date}; ignored")
        return None
    balls = [int(x) for x in LI_RE.findall(balls_m.group(1))]
    if len(balls) != PICK:
        # Бывает на сайте: 12.04.2023 «38» показан как два шара «3» и «8» — такой тираж не берём
        raise UpdateError(f"Draw page {date}: expected {PICK} main balls, got {balls}")
    joker_m = JOKER_RE.search(html)
    if not joker_m:
        raise UpdateError(f"Draw page {date} has no Joker")
    joker = [int(x) for x in LI_RE.findall(joker_m.group(1))]
    if len(joker) != 1:
        raise UpdateError(f"Draw page {date}: expected one Joker ball, got {joker}")
    star_m = SUPERSTAR_RE.search(html)
    star = [int(x) for x in LI_RE.findall(star_m.group(1))] if star_m else []
    if len(star) > 1:
        raise UpdateError(f"Draw page {date}: expected one SuperStar ball, got {star}")
    return int(number), date, sorted(balls) + [joker[0], star[0] if star else None]


def format_line(number, date, balls):
    """balls = 6 чисел + Joker + SuperStar (None → пустое поле)."""
    return ";".join([str(number), str(date.year), date.isoformat(),
                     *("" if b is None else str(b) for b in balls)])


def parse_line(line):
    """Строка CSV -> (номер, дата, шары) с проверкой формата и чисел."""
    fields = line.split(";")
    if len(fields) != FIELDS:
        raise UpdateError(f"Expected {FIELDS} fields: {line!r}")
    if not all(f.isdigit() for f in fields[:2] + fields[3:-1]) or not (fields[-1] == "" or fields[-1].isdigit()):
        raise UpdateError(f"Non-integer field: {line!r}")
    if not DATE_RE.match(fields[2]):
        raise UpdateError(f"Date is not YYYY-MM-DD: {line!r}")
    try:
        date = dt.date.fromisoformat(fields[2])
    except ValueError:
        raise UpdateError(f"Invalid date: {line!r}") from None
    if int(fields[1]) != date.year:
        raise UpdateError(f"Year does not match date: {line!r}")
    balls = [int(x) for x in fields[3:-1]] + [int(fields[-1]) if fields[-1] else None]
    validate_balls(balls, line)
    if balls[:PICK] != sorted(balls[:PICK]):
        raise UpdateError(f"Balls are not in ascending order: {line!r}")
    number = int(fields[0])
    if number < 1:
        raise UpdateError(f"Draw number must be >= 1: {line!r}")
    return number, date, balls


def validate_balls(balls, context):
    """6 основных + Joker (все 7 разные, из одного барабана) + SuperStar (отдельный барабан или None)."""
    if len(balls) != PICK + 2:
        raise UpdateError(f"Expected {PICK} balls + Joker + SuperStar, got {len(balls)}: {context!r}")
    main_and_joker, star = balls[:PICK + 1], balls[PICK + 1]
    for b in main_and_joker + ([] if star is None else [star]):
        if not BALL_MIN <= b <= BALL_MAX:
            raise UpdateError(f"Ball {b} out of range {BALL_MIN}..{BALL_MAX}: {context!r}")
    if len(set(main_and_joker)) != PICK + 1:
        raise UpdateError(f"Balls (with Joker) are not unique: {context!r}")


def split_csv(text, header=HEADER):
    """Вернуть (строки данных) файла; проверить заголовок, UTF-8 без BOM, LF."""
    if text.startswith("﻿"):
        raise UpdateError("CSV must be UTF-8 without BOM")
    if "\r" in text:
        raise UpdateError("CSV must use LF line endings")
    lines = text.split("\n")
    if lines[0] != header:
        raise UpdateError(f"CSV header must be {header!r}, got {lines[0]!r}")
    data = [l for l in lines[1:] if l.strip()]
    if not data:
        raise UpdateError("CSV has no draws")
    return data


def validate_archive(text, header=HEADER, partial_first_year=False):
    """Полная проверка архива: формат, даты строго по убыванию, номера в каждом году 1..N.

    partial_first_year: архив начинается посреди года, поэтому самый ранний год может идти не с 1.

    Возвращает список (номер, дата, шары) в порядке файла (новые сверху).
    """
    rows = [parse_line(l) for l in split_csv(text, header)]
    for (n1, d1, _), (n2, d2, _) in zip(rows, rows[1:]):
        if d2 >= d1:
            raise UpdateError(f"Dates are not strictly descending: {d1} then {d2}")
    by_year = {}
    for number, date, _ in rows:
        by_year.setdefault(date.year, []).append(number)
    for year, numbers in by_year.items():
        # в файле новые сверху, значит внутри года номера идут N..1
        first = numbers[-1] if partial_first_year and year == min(by_year) else 1
        expected = list(range(first + len(numbers) - 1, first - 1, -1))
        if numbers != expected:
            bad = next(i for i, (a, b) in enumerate(zip(numbers, expected)) if a != b)
            raise UpdateError(
                f"Year {year}: draw numbers are not {first}..{first + len(numbers) - 1} without gaps "
                f"(position {bad}: got {numbers[bad]}, expected {expected[bad]})"
            )
    return rows


def validate_new_draws(last_number, last_date, draws):
    """Проверить цепочку новых тиражей после последнего в файле.

    draws — список (номер, дата, шары) по возрастанию даты.
    Номер = предыдущий + 1 в том же году или 1 при смене года; дата строго больше.
    """
    prev_number, prev_date = last_number, last_date
    for number, date, balls in draws:
        validate_balls(balls, f"{date} #{number}")
        if date <= prev_date:
            raise UpdateError(f"Draw date {date} is not after {prev_date}")
        expected = 1 if date.year != prev_date.year else prev_number + 1
        if number != expected:
            raise UpdateError(
                f"Draw {date}: number {number}, expected {expected} "
                f"(previous #{prev_number} on {prev_date})"
            )
        prev_number, prev_date = number, date


def build_content(text, new_lines):
    """Вставить новые строки сразу после заголовка, остальное — байт-в-байт."""
    header, sep, rest = text.partition("\n")
    if not sep:
        raise UpdateError("CSV has no data lines")
    return header + "\n" + "\n".join(new_lines) + "\n" + rest


def candidate_dates(last_date, now_tr):
    """Даты для проверки: (регулярные пн/ср/сб, остальные дни) в интервале (last_date, сегодня].

    Сегодня включается, только если по Турции уже 23:00 или позже.
    """
    today = now_tr.date()
    end = today if now_tr.hour >= TODAY_CUTOFF_HOUR else today - dt.timedelta(days=1)
    regular, other = [], []
    day = last_date + dt.timedelta(days=1)
    while day <= end:
        (regular if day.weekday() in DRAW_WEEKDAYS else other).append(day)
        day += dt.timedelta(days=1)
    return regular, other


def chain_has_gap(last_number, last_date, draws):
    """True, если в найденных тиражах есть разрыв нумерации (значит, был тираж в нерегулярный день)."""
    prev_number, prev_date = last_number, last_date
    for number, date, _ in draws:
        expected = 1 if date.year != prev_date.year else prev_number + 1
        if number != expected:
            return True
        prev_number, prev_date = number, date
    return False


# ---------------------------------------------------------------- main

def collect_new_draws(last_number, last_date, now_tr, fetch_page):
    """Опросить сайт по датам-кандидатам, вернуть найденные тиражи по возрастанию даты.

    1) регулярные дни (пн/ср/сб);
    2) все остальные дни — если с последнего тиража прошло больше одного дня тиражей
       или в найденной нумерации есть разрыв (перенесённый/дополнительный тираж).
    """
    regular, other = candidate_dates(last_date, now_tr)
    found = {}

    def poll(days):
        for day in days:
            parsed = parse_draw_page(fetch_page(day), expected_date=day)
            if parsed is None:
                print(f"  {day} ({day:%a}): no draw")
                continue
            number, date, balls = parsed
            print(f"  {day} ({day:%a}): #{number} {' '.join(map(str, balls[:PICK]))} J{balls[PICK]} S{balls[PICK + 1]}")
            found[date] = parsed

    print(f"Checking regular draw days: {[d.isoformat() for d in regular]}")
    poll(regular)
    found_sorted = [found[d] for d in sorted(found)]
    if other and (len(regular) > 1 or chain_has_gap(last_number, last_date, found_sorted)):
        print(f"Checking other days: {[d.isoformat() for d in other]}")
        poll(other)
    draws = [found[d] for d in sorted(found)]
    for _, date, _ in draws:
        if date.weekday() not in DRAW_WEEKDAYS:
            print(f"WARNING: draw on non-regular day {date} ({date:%A})")
    return draws


def fast_draws(last_number, last_date, now_tr, request=http_request, sleep=time.sleep):
    """Новые тиражи из lotobak.com.tr; [] — нет новых или источник подвёл (тогда спросим lotteryextreme)."""
    try:
        draws = lotobak.new_draws(LOTOBAK_GAME, last_date, now_tr, request, LOTOBAK_EXTRAS, sleep)
        validate_new_draws(last_number, last_date, draws)
    except (lotobak.LotobakError, UpdateError) as e:
        print(f"WARNING: lotobak: {e}")
        return []
    print(f"lotobak: new draws {[d.isoformat() for _, d, _ in draws]}")
    return draws


def cross_check(row, now_tr, fetch_page):
    """Сверить последний тираж архива с независимым источником, когда тот его опубликует.

    Расхождение — ошибка (workflow упадёт и придёт письмо). Недоступность сайта — только предупреждение.
    """
    number, date, balls = row
    if date >= now_tr.date():
        return
    try:
        parsed = parse_draw_page(fetch_page(date), expected_date=date)
    except UpdateError as e:
        print(f"WARNING: cross-check of {date} skipped: {e}")
        return
    if parsed is None:
        print(f"Cross-check of {date}: not published by lotteryextreme yet")
    elif parsed != (number, date, balls):
        raise UpdateError(f"Sources differ for {date}: archive #{number} {balls}, lotteryextreme {parsed}")
    else:
        print(f"Cross-check of {date}: OK")


def run_check(path):
    rows = validate_archive(read_data(path))
    years = {}
    for _, date, _ in rows:
        years[date.year] = years.get(date.year, 0) + 1
    print(f"Archive OK: {len(rows)} draws, {rows[-1][1]}..{rows[0][1]}, last #{rows[0][0]}")
    print("Draws per year: " + ", ".join(f"{y}: {n}" for y, n in sorted(years.items())))
    return 0


def run_update(dry_run, now_tr=None, fetch_page=None, text=None, path=DATA_FILE, fast=fast_draws):
    if text is None:
        text = read_data(path)
    rows = validate_archive(text)
    last_number, last_date, _ = rows[0]
    print(f"File last draw: #{last_number} {last_date} ({len(rows)} draws)")

    now_tr = now_tr or dt.datetime.now(TR_TZ)
    fetch_page = fetch_page or SitePoller().fetch
    draws = fast(last_number, last_date, now_tr) or collect_new_draws(last_number, last_date, now_tr, fetch_page)
    if not draws:
        cross_check(rows[0], now_tr, fetch_page)
        print("No new draws, nothing to do.")
        return 0

    validate_new_draws(last_number, last_date, draws)
    new_lines = [format_line(*d) for d in reversed(draws)]
    print(f"New draws: {len(new_lines)}")
    for line in new_lines:
        print("  + " + line)
    content = build_content(text, new_lines)
    validate_archive(content)

    if dry_run:
        print(f"Dry run: file not written (new size {len(content.encode('utf-8'))} bytes).")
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
