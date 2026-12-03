#!/usr/bin/env python3
"""Append new Super Loto (Ukraine) draws from unl.ua to public/superloto_ua.csv.

Standard library only. Usage:
    python tools/update_ua.py            # update the file (commit is done by the workflow)
    python tools/update_ua.py --dry-run  # show what would be added

Exit codes: 0 - success or nothing to do; 1 - validation / network error.
"""

import argparse
import io
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
DATA_FILE = os.path.normpath(os.path.join(HERE, "..", "public", "superloto_ua.csv"))
RESULT_URL = "https://unl.ua/api/result/superloto"
GETFILE_URL = (
    "https://unl.ua/api/getfile?mindraw={lo}&maxdraw={hi}&type=csv&game=superloto"
)

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36"
)
TIMEOUT = 30
RETRIES = 3
RETRY_PAUSE = 5
FALLBACK_SPAN = 20

FIELD_COUNT = 21  # 20 values + empty item after the trailing ';'
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
BALL_MIN, BALL_MAX = 1, 52


class UpdateError(Exception):
    pass


class NoData(Exception):
    """unl.ua answered 'No data found' (no draws in requested range)."""


# ---------------------------------------------------------------- network

def http_request(url, data=None, headers=None, method=None):
    """Return response body bytes; retries on network errors and 5xx/429."""
    hdrs = {"User-Agent": USER_AGENT}
    hdrs.update(headers or {})
    last_err = None
    for attempt in range(1, RETRIES + 1):
        req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
                return resp.read()
        except urllib.error.HTTPError as e:
            body = e.read()
            if e.code == 400 and b"No data found" in body:
                raise NoData()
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


def fetch_site_last_draw():
    data = json.loads(http_request(RESULT_URL).decode("utf-8"))
    value = data.get("lastDraw", data.get("draw"))
    try:
        return int(value)
    except (TypeError, ValueError):
        raise UpdateError(f"Unexpected result JSON, no lastDraw: {str(data)[:200]}")


def fetch_draws_csv(lo, hi):
    """Download zip with draws lo..hi, return CSV text (decoded cp1251) or None."""
    try:
        blob = http_request(GETFILE_URL.format(lo=lo, hi=hi))
    except NoData:
        return None
    try:
        with zipfile.ZipFile(io.BytesIO(blob)) as zf:
            names = [n for n in zf.namelist() if n.lower().endswith(".csv")]
            if len(names) != 1:
                raise UpdateError(f"Expected one CSV in zip, got {zf.namelist()}")
            raw = zf.read(names[0])
    except zipfile.BadZipFile:
        raise UpdateError(f"Response is not a zip: {blob[:200]!r}")
    return raw.decode("cp1251")


# ---------------------------------------------------------------- pure logic

def split_data(text):
    """Return (header, data_lines, newline) of the CSV text."""
    newline = "\r\n" if "\r\n" in text else "\n"
    lines = text.split(newline)
    if not lines or not lines[0].startswith("Розіграш;"):
        raise UpdateError("CSV header not found")
    data = [l for l in lines[1:] if l.strip()]
    if not data:
        raise UpdateError("CSV has no draws")
    return lines[0], data, newline


def draw_number(line):
    try:
        return int(line.split(";", 1)[0])
    except ValueError:
        raise UpdateError(f"Bad draw number in line: {line[:60]!r}")


def validate_line(line):
    """Validate one CSV line, return its draw number."""
    fields = line.split(";")
    if len(fields) != FIELD_COUNT or fields[-1] != "":
        raise UpdateError(f"Expected {FIELD_COUNT} fields ending with ';': {line!r}")
    if not fields[0].isdigit():
        raise UpdateError(f"Draw number is not an integer: {line!r}")
    if not DATE_RE.match(fields[1]):
        raise UpdateError(f"Date is not YYYY-MM-DD: {line!r}")
    balls = []
    for raw in fields[4:10]:
        if not raw.isdigit():
            raise UpdateError(f"Ball is not an integer: {line!r}")
        ball = int(raw)
        if not BALL_MIN <= ball <= BALL_MAX:
            raise UpdateError(f"Ball {ball} out of range {BALL_MIN}..{BALL_MAX}: {line!r}")
        balls.append(ball)
    if len(set(balls)) != 6:
        raise UpdateError(f"Balls are not unique: {line!r}")
    return int(fields[0])


def parse_new_draws(csv_text, last):
    """Validate site CSV; return new lines sorted by draw number descending.

    Draws <= last are ignored; the rest must be exactly last+1..max without gaps.
    """
    lines = [l for l in csv_text.replace("\r\n", "\n").split("\n") if l.strip()]
    if lines and lines[0].startswith("Розіграш;"):
        lines = lines[1:]
    by_number = {}
    for line in lines:
        number = validate_line(line)
        if number in by_number:
            raise UpdateError(f"Duplicate draw {number}")
        if number > last:
            by_number[number] = line
    if not by_number:
        return []
    expected = list(range(last + 1, max(by_number) + 1))
    if sorted(by_number) != expected:
        missing = sorted(set(expected) - set(by_number))
        raise UpdateError(f"Draws are not consecutive after {last}, missing: {missing}")
    return [by_number[n] for n in sorted(by_number, reverse=True)]


def build_content(text, new_lines):
    """Insert new lines right after the header, keeping the rest byte-for-byte."""
    newline = "\r\n" if "\r\n" in text else "\n"
    header, sep, rest = text.partition(newline)
    if not sep:
        raise UpdateError("CSV has no data lines")
    return header + newline + newline.join(new_lines) + newline + rest


# ---------------------------------------------------------------- main

def collect_new_draws(last):
    """Primary: last draw number from the result API, then getfile for exactly
    last+1..site_last. Fallback (result API unavailable): getfile for
    last+1..last+FALLBACK_SPAN - the site clamps the range to existing draws
    and answers 400 'No data found' when there are none."""
    try:
        site_last = fetch_site_last_draw()
    except (UpdateError, NoData, ValueError) as e:
        print(f"Result API failed ({e}); falling back to getfile range")
        csv_text = fetch_draws_csv(last + 1, last + FALLBACK_SPAN)
        return [] if csv_text is None else parse_new_draws(csv_text, last)

    print(f"Site last draw (result API): {site_last}")
    if site_last <= last:
        return []
    csv_text = fetch_draws_csv(last + 1, site_last)
    if csv_text is None:
        raise UpdateError(f"Site reports draw {site_last} but getfile has no data")
    new_lines = parse_new_draws(csv_text, last)
    if not new_lines or draw_number(new_lines[0]) != site_last:
        got = draw_number(new_lines[0]) if new_lines else last
        raise UpdateError(f"getfile returned draws up to {got}, expected {site_last}")
    return new_lines


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dry-run", action="store_true", help="do not write the file")
    parser.add_argument("--file", default=DATA_FILE, help="CSV to update")
    args = parser.parse_args(argv)

    try:
        text = read_data(args.file)
        _, data, _ = split_data(text)
        last = draw_number(data[0])
        validate_line(data[0])
        print(f"File last draw: {last} ({len(data)} draws)")

        new_lines = collect_new_draws(last)
        if not new_lines:
            print("No new draws, nothing to do.")
            return 0

        numbers = [draw_number(l) for l in new_lines]
        print(f"New draws: {min(numbers)}..{max(numbers)} ({len(numbers)})")
        for line in new_lines:
            print("  + " + line)

        content = build_content(text, new_lines)

        if args.dry_run:
            print(f"Dry run: file not written (new size {len(content.encode('utf-8'))} bytes).")
            return 0

        write_data(content, args.file)
        print(f"File updated: now {len(data) + len(new_lines)} draws, last {max(numbers)}.")
        return 0
    except UpdateError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
