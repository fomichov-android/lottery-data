# lottery-data

Public lottery draw results used by the Super Loto Generator app.

| File | Lottery | Source |
|------|---------|--------|
| [`public/superloto_ua.csv`](public/superloto_ua.csv) | Super Loto 6/52 (Ukraine) | unl.ua |
| [`public/superloto_tr.csv`](public/superloto_tr.csv) | Süper Loto 6/60 (Türkiye) | lotteryextreme.com |
| [`public/sayisal_tr.csv`](public/sayisal_tr.csv) | Çılgın Sayısal Loto 6/90 + Joker + SuperStar (Türkiye) | lotteryextreme.com |

Published at `https://data.fomichovapps.com/<file>` (GitHub Pages).

A scheduled workflow (`.github/workflows/update.yml`) runs every 3 hours, appends new draws
(newest first, right after the header), commits with the built-in `GITHUB_TOKEN` and redeploys Pages.
No personal access tokens are used.

Local run (Python 3.10+, standard library only):

```
python -m unittest discover -s tools
python tools/update_ua.py --dry-run
python tools/update_tr.py --dry-run
python tools/update_tr.py --check
python tools/update_sayisal.py --dry-run
python tools/update_sayisal.py --check
```

The app is not affiliated with any lottery operator. Results are provided as is.

## sayisal_tr.csv

`Draw;Year;Date;N1;N2;N3;N4;N5;N6;Joker;SuperStar`, newest first. N1..N6 ascending; Joker is the 7th ball
from the same 1..90 machine; SuperStar is a separate 1..90 machine (introduced 2021-10-20, empty before).
Archive since the 6/90 format started (draw #1, 2020-08-03), built from lotteryextreme.com and cross-checked
on 2026-12-19 against lotteryguru.com (212 of 213 common draws identical) and lotobil.com. Two source errors
were fixed: 2023-04-12 (38 shown as "3" and "8") and 2026-07-13 (13 shown as "3").
