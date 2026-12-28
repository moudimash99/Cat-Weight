# Pick up: alert when a cat stops eating or loses weight

**What it is.** `health_check.py`, a daily check on the logged data. Per cat it says OK, ALERT or UNKNOWN. A silent
scale, a missing log or no weigh-in for 14 days is UNKNOWN and is alerted too; it never reads as healthy.

**State.** Works from the command line. Nothing runs it yet, and nothing is sent: `CAT_ALERTS=1` switches alerts on
(off by default) and `send()` is a stub that prints. The website is unchanged.

**How to check.**
- `pytest test_health_check.py`
- `python health_check.py --db cat_data.db --now "2026-01-12 08:00" --bowl Simba=<bowl log>.csv`
- `python replay_check.py cat_data.db <bowl logs>`: alerts per month, and days until a made-up loss is seen.

**Limits.**
- This repo logs weigh-ins only. Bowl visits come from the scale logs of the weight_tracker repo, one file per bowl,
  so "visits" means visits to that bowl by any cat. Without `--bowl` the check says eating is not checked.
- The logs in hand cover growing kittens: growth hides a loss. Numbers for a grown cat are simulated.
- A 5% loss is close to the weighing noise (2.4 to 2.7%): weigh every day or two, not weekly, to see it.

**Next step.** Run the replay on the live database, choose who gets the alert and how, fill in `send()`, then
schedule the check once a day.
