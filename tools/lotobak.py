#!/usr/bin/env python3
"""Fast source of Turkish draws: open JSON API of lotobak.com.tr (data licence CC BY 4.0).

Results appear there on the evening of the draw, much earlier than on lotteryextreme.com, which
stays the fallback and the independent cross-check (see update_tr.py and update_sayisal.py).

Usage:
    python tools/lotobak.py --wait   # wait for tonight's draw to be published (evening workflow)

Prints "ready=true|false" to $GITHUB_OUTPUT when it is set. Standard library only.
"""

import argparse
import datetime as dt
import json
import os
import sys
import time

API_URL = "https://www.lotobak.com.tr/api/v1/sonuclar/{game}/"
HEADERS = {"User-Agent": "lottery-data-updater", "Accept": "application/json"}

TR_TZ = dt.timezone(dt.timedelta(hours=3), "TRT")
DRAW_TIME = dt.time(21, 30)
# Ждём результат до полуночи по Турции; дальше работает обычный запуск каждые 3 часа
WAIT_UNTIL = dt.time(23, 59)
POLL_SECONDS = 120
# Числа должны прийти одинаковыми дважды с такой паузой: защита от записи, которую ещё правят
CONFIRM_SECONDS = 60


class LotobakError(Exception):
    pass


def parse_draws(body, now_tr, extras=()):
    """Ответ API -> [(номер за год, дата, [6 чисел по возрастанию, *extras])] по возрастанию даты.

    extras — названия дополнительных шаров (Joker, SüperStar) в нужном порядке. Тираж, у которого
    их ещё нет, пропускаем: он опубликован не полностью. Тиражи из будущего — ошибка источника.
    """
    try:
        raw = json.loads(body)["draws"]
        draws = []
        for item in raw:
            date = dt.date.fromisoformat(item["date"])
            if dt.datetime.combine(date, DRAW_TIME, TR_TZ) > now_tr:
                raise LotobakError(f"draw {date} is in the future")
            values = {e["label"]: e["value"] for e in item["extras"]}
            if any(values.get(label) is None for label in extras) or not item["numbers"]:
                print(f"  lotobak: draw {date} is incomplete, skipped")
                continue
            balls = sorted(item["numbers"]) + [values[label] for label in extras]
            number = item["number"]
            if not all(type(x) is int for x in [number, *balls]):
                raise LotobakError(f"draw {date}: non-integer value")
            draws.append((number, date, balls))
    except (KeyError, TypeError, ValueError) as e:
        raise LotobakError(f"unexpected response: {type(e).__name__}: {e}") from None
    return sorted(draws, key=lambda d: d[1])


def load_draws(game, now_tr, request, extras=()):
    """Последние тиражи игры; если сегодняшнего в общем списке ещё нет — спрашиваем его отдельно.

    Ответы API кешируются по регионам: 27.12.2026 один сервер GitHub уже видел тираж, а другой
    ещё больше десяти минут получал старый список. У страницы тиража свой кеш, он часто свежее.
    """
    url = API_URL.format(game=game)
    draws = parse_draws(request(url, headers=HEADERS), now_tr, extras)
    today = now_tr.date()
    if now_tr >= dt.datetime.combine(today, DRAW_TIME, TR_TZ) and all(d[1] != today for d in draws):
        body = request(f"{url}{today.isoformat()}/", headers=HEADERS, not_found_ok=True)
        if body is not None:
            try:
                single = json.dumps({"draws": [json.loads(body)["draw"]]})
            except (KeyError, TypeError, ValueError) as e:
                raise LotobakError(f"unexpected response: {type(e).__name__}: {e}") from None
            draws += [d for d in parse_draws(single, now_tr, extras) if d[1] == today]
    return draws


def new_draws(game, last_date, now_tr, request, extras=(), sleep=time.sleep):
    """Тиражи новее last_date. Если они есть, запрашиваем второй раз и сверяем."""
    def load():
        return [d for d in load_draws(game, now_tr, request, extras) if d[1] > last_date]

    draws = load()
    if draws:
        sleep(CONFIRM_SECONDS)
        if load() != draws:
            raise LotobakError("draws changed between two requests")
    return draws


# ---------------------------------------------------------------- ожидание вечернего тиража

def tonight_game(date):
    """(модуль обновления, тираж которого сегодня) или None."""
    import update_sayisal
    import update_tr
    for module in (update_tr, update_sayisal):
        if date.weekday() in module.DRAW_WEEKDAYS:
            return module
    return None


def wait_for_draw(now, sleep, request=None):
    """Дождаться публикации сегодняшнего тиража. True — появился и его ещё нет в архиве."""
    today = now().date()
    module = tonight_game(today)
    if module is None:
        print("No draw today.")
        return False
    if module.validate_archive(module.read_data(module.DATA_FILE))[0][1] >= today:
        print(f"Draw of {today} is already in the archive.")
        return False
    start = dt.datetime.combine(today, DRAW_TIME, TR_TZ)
    end = dt.datetime.combine(today, WAIT_UNTIL, TR_TZ)
    if now() < start:
        print(f"Waiting for {start:%H:%M} TRT")
        sleep((start - now()).total_seconds() + 1)
    request = request or module.http_request
    while now() < end:
        try:
            draws = load_draws(module.LOTOBAK_GAME, now(), request, module.LOTOBAK_EXTRAS)
            if draws and draws[-1][1] == today:
                print(f"{now():%H:%M} TRT: draw of {today} is published")
                return True
            print(f"{now():%H:%M} TRT: not yet")
        except (LotobakError, module.UpdateError) as e:
            print(f"{now():%H:%M} TRT: {e}")
        sleep(POLL_SECONDS)
    print("Draw was not published in time.")
    return False


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--wait", action="store_true", required=True, help="wait for tonight's draw")
    parser.parse_args(argv)
    ready = wait_for_draw(lambda: dt.datetime.now(TR_TZ), time.sleep)
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as f:
            f.write(f"ready={'true' if ready else 'false'}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
