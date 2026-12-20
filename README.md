# Cat-Weight

A small Flask site to log the cats' weigh-ins and see them as a chart against a kitten growth range for their age
(male and female reference curves). Behind a login. The page shows the last 2 months; `?duration=<months>` shows more.
Entries are added and deleted on the page; the data is one SQLite file, `data/cat_data.db`.

## Run it on the PC

- `pip install -r requirements.txt`, then `python app.py`: http://localhost:5000 (Flask's debug server).
- In the container it runs as `gunicorn -w 3 -b 0.0.0.0:8002 app:app` (the `dockerfile`).
- `init_db.py` starts the database **from scratch**: it drops the weights table and loads the first weigh-ins written
  in the script. Never run it against the live database. `docker-compose.yml` is the old Docker setup on the server,
  no longer used.

How it is deployed: the "Deploy" row below.

<!-- where-it-runs: made by Infra/scripts/readmes.py from Infra/services.yaml; edit the entry there, not here -->
## Where it runs

**cat-weight** (web-app, production): Cat weight tracker (Flask + SQLite).

| | |
|---|---|
| Runs | k8s apps/Deployment cat-weight on acer-laptop |
| Address | https://cat.machaka.net |
| Deploy | Build on the server from ~/Cat-Weight (tag = commit), docker save, copy to the Acer and `sudo k3s ctr images import` there (README "For an app on the Acer"), set the tag, apply. |
| Manifest | Infra/k8s/apps/cat-weight/cat-weight.yaml |
| Image | cat-weight, built on the server from ~/Cat-Weight, tag = commit (pull Never) |
| Data | hostPath /srv/apps/cat-weight on the Acer (SQLite); also read by the lab (read-only) |
| Check | Pod Ready (tcpSocket :8002); Homepage siteMonitor http://cat-weight.apps.svc |

Where what runs differs from the code:

- The repo is in Documents/GitHub, not Documents/Coding; Coding/Weight_Food_Tracker is an empty folder, not this app.

From the home's service catalog, [Infra/services.yaml](https://github.com/moudimash99/Infra/blob/main/services.yaml) (entries `cat-weight`). What runs right now,
its health, and code here that is not deployed yet: `python scripts/status.py` in the Infra repo.
<!-- /where-it-runs -->
