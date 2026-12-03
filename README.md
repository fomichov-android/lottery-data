# lottery-data

Public lottery draw results used by the Super Loto Generator app.

| File | Lottery | Source |
|------|---------|--------|
| [`public/superloto_ua.csv`](public/superloto_ua.csv) | Super Loto 6/52 (Ukraine) | unl.ua |
| [`public/superloto_tr.csv`](public/superloto_tr.csv) | Süper Loto 6/60 (Türkiye) | lotteryextreme.com |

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
```

The app is not affiliated with any lottery operator. Results are provided as is.
