# lottery-data

Public lottery draw results used by the Super Loto Generator app.

| File | Lottery | Source |
|------|---------|--------|
| [`public/superloto_ua.csv`](public/superloto_ua.csv) | Super Loto 6/52 (Ukraine) | unl.ua |
| [`public/superloto_tr.csv`](public/superloto_tr.csv) | Süper Loto 6/60 (Türkiye) | lotobak.com.tr, fallback and cross-check: lotteryextreme.com |
| [`public/sayisal_tr.csv`](public/sayisal_tr.csv) | Çılgın Sayısal Loto 6/90 + Joker + SuperStar (Türkiye) | lotobak.com.tr, fallback and cross-check: lotteryextreme.com |
| [`public/superenalotto_it.csv`](public/superenalotto_it.csv) | SuperEnalotto 6/90 + Jolly + SuperStar (Italy) | lotteryextreme.com |

Published at `https://data.fomichovapps.com/<file>` (GitHub Pages).

A scheduled workflow (`.github/workflows/update.yml`) runs every 3 hours, appends new draws
(newest first, right after the header), commits with the built-in `GITHUB_TOKEN` and redeploys Pages.
No personal access tokens are used.

Turkish draws take place at 21:30 (UTC+3). `.github/workflows/evening.yml` starts before the draw, waits for
the result and then runs `update.yml`, so results are normally published the same evening. A draw is
accepted only if two requests a minute apart return the same complete numbers and all format, range and
numbering checks pass. The next runs compare it with lotteryextreme.com and fail if the numbers differ.

## Attribution

Turkish results: Kaynak: [Lotobak](https://www.lotobak.com.tr/) (lotobak.com.tr) · Resmi veri: Milli Piyango
Online (Sisal Şans). Data licence: [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Changes: numbers
are sorted and converted to CSV.

Local run (Python 3.10+, standard library only):

```
python -m unittest discover -s tools
python tools/update_ua.py --dry-run
python tools/update_tr.py --dry-run
python tools/update_tr.py --check
python tools/update_sayisal.py --dry-run
python tools/update_sayisal.py --check
python tools/update_superenalotto.py --dry-run
python tools/update_superenalotto.py --check
```

The app is not affiliated with any lottery operator. Results are provided as is.

## sayisal_tr.csv

`Draw;Year;Date;N1;N2;N3;N4;N5;N6;Joker;SuperStar`, newest first. N1..N6 ascending; Joker is the 7th ball
from the same 1..90 machine; SuperStar is a separate 1..90 machine (introduced 2021-10-20, empty before).
Archive since the 6/90 format started (draw #1, 2020-08-03), built from lotteryextreme.com and cross-checked
on 2026-12-19 against lotteryguru.com (212 of 213 common draws identical) and lotobil.com. Two source errors
were fixed: 2023-04-12 (38 shown as "3" and "8") and 2026-07-13 (13 shown as "3").

## superenalotto_it.csv

`Draw;Year;Date;N1;N2;N3;N4;N5;N6;Jolly;SuperStar`, newest first. Same layout as `sayisal_tr.csv`: Jolly is
the 7th ball from the same 1..90 machine, SuperStar is a separate 1..90 machine (empty for four draws of
2010-11-27..2010-12-04, missing in the source). Draws: Tue, Thu, Fri, Sat at 20:00 (Europe/Rome), plus extra
Mondays around holidays. The archive starts on 2009-07-02: before July 2009 the numbers were taken from the
Lotto draws. Built from lotteryextreme.com; 167 draws of 2022-2026 were compared with the operator's site
(sisal.it) on 2027-01-02, all numbers match. The source sometimes shows a Saturday draw under Sunday
(2026-01-24, 2026-11-21): there are no Sunday draws, so the updater moves such a draw back to Saturday.
