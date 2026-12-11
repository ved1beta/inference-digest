# Inference Digest

A daily ranked list of up to 10 merged PRs an inference engineer should know about, with the bug reports and papers behind them.

**Read it: https://ved1beta.github.io/inference-digest/**

## How it works

Each night a GitHub Action looks at the previous UTC day:

1. **Collect** every merged PR in the repos listed in `config.toml`.
2. **Filter** out docs, CI, tests and dependency bumps.
3. **Score** the rest on impact, reach and transferable lesson.
4. **Select** up to 10, at most 4 per repo, with up to 3 places kept for additions and speedups.
5. **Research** each one from its diff, discussion, linked issues and the web.
6. **Verify** every claim: its quote must appear in the cited source, or the claim is shown as "not stated".
7. **Publish** the site.

## Running it

Needs [uv](https://docs.astral.sh/uv/), the `gh` CLI signed in, and a Baseten key in `.env` as `BASETEN_API_KEY`.

```bash
set -a; . ./.env; set +a
uv run digest run 2026-12-10                  # build one day
uv run digest review 2026-12-04 2026-12-10    # list picks and why they ranked
uv run digest claims 2026-12-04 2026-12-10    # random claims to check by hand
uv run digest compare 2026-12-10              # two research models side by side
uv run digest site                            # rebuild public/
uv run pytest
```

Models, weights and spending limits are in `config.toml`. Spend per day is recorded in `data/spend.json`, and the job stops at the limits.

Summaries are written by AI models and can be wrong. Follow the source links before relying on one.
