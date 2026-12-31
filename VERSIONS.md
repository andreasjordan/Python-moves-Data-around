# Versions

Everything in this lab that has a version number: where that version is decided, which one was
tested, what is newer upstream, and what was decided about the difference. It is the plan for the
next upgrade, refreshed by hand now and then — **a dated snapshot, not an install list.** What
installs stays where it is: `requirements.txt`, `docker/docker-compose.yaml` and the setup scripts.
When one of those changes a version, this page changes in the same commit.

**Last refreshed: 2026-12-06**, on the owner's machine, Windows 11 with WSL2. On that day `verify/`
passed in both repositories, run from Windows against the lab. It does not run inside WSL2, so for
that side *Tested* means installed; the setup's `06_test_connections` checks it at its next run.

## How to read it

- **Set in** is where the version is decided. **Pinned** means a file names the exact version.
  Everything else floats, and the entry says how: **with apt** moves on every run of the setup,
  **first install** takes the newest on the day it is installed and then stays, **yours** is whatever
  the machine has. A fresh clone gets a floating version that nobody has tested.
- **Tested** is what was installed on the date above unless the row gives a later date.
- **Newest in line** keeps the major version — a patch or a CU, usually cheap. **Newest** is the newest
  release there is, which is what an upgrade weekend is for.
- **Decision** is *stays* with the reason, *update*, or *open* while nobody has decided. Where a
  floating version will move by itself, it says when.

## Infrastructure — the same in both repositories

This section is the same text in the sibling's `VERSIONS.md`. The two stacks run the same images on
one WSL2 and are compared side by side, so refresh it in a session that has both repositories open.

| What | Set in | Tested | Newest in line | Newest | Decision |
| --- | --- | --- | --- | --- | --- |
| WSL | yours | 2.7.3.0, kernel 6.6.114.1 | 2.7.14 | 3.0.5 | open |
| Ubuntu in WSL2 | yours; `00_check_host.ps1` suggests 24.04 | 24.04.4 LTS | 24.04.5 | 26.04.1 LTS | open |
| Docker Engine | with apt, `02_wsl2_setup.sh` | 29.7.2 | 29.10.1 | 29.10.1 | moves with the next setup run |
| Docker Compose | with apt, `02_wsl2_setup.sh` | 5.4.0 | 5.8.1 | 5.8.1 | moves with the next setup run |
| 7-Zip in WSL2 | with apt, `02_wsl2_setup.sh` | 23.01 | 23.01 | 26.06 | follows Ubuntu, which ships 23.01 |
| SQL Server | pinned, `2025-CU11-GDR1-ubuntu-24.04` | 17.0.5075.4, CU11 + GDR | 17.0.5075.4 | the same | updated 2026-12-31 ([KB5133577](https://learn.microsoft.com/en-us/troubleshoot/sql/releases/sqlserver-2025/build-versions)) |
| Oracle AI Database Free | pinned, `23.26.4.0` | 23.26.4.0 | 23.26.4.0 | 23.26.4.0 | stays: the newest, moved from Express Edition 21c on 2026-12-05 |
| PostgreSQL with PostGIS | `postgis/postgis:18-3.7` pins both release lines, patch versions float | PostgreSQL 18.7, PostGIS 3.7.0 | PostgreSQL 18.7, PostGIS 3.7.0 | PostgreSQL 19.0, as `19-3.7` | stay on PostgreSQL 18, updated 2026-12-31 |
| pgAdmin | pinned, `9.20.0` | 9.20.0 | 9.20.0 | the same | updated 2026-12-31 |
| MongoDB | pinned, `7.0.50` | 7.0.50 | 7.0.50 | 9.0.9 | updated 2026-12-31 within 7.0, supported until 2027-08-31 |
| Redpanda | pinned, `v26.3.2` | 26.3.2 | 26.3.2 | the same | updated 2026-12-31 |
| Redpanda Console | pinned, `v3.15.0` | 3.15.0 | 3.15.0 | the same | updated 2026-12-31 |

### Before changing the infrastructure

- **Change an image in both compose files at once.** Both stacks publish the same ports and create the
  same databases, and the move to Oracle 26ai went into both repositories on the same day.
- **A new major version of a database gets a fresh volume.** A data directory belongs to the release
  that created it: PostgreSQL refuses to start on the files of an earlier major, and Oracle's volume
  holds the software of its release as well — which is why it is called `oracle26ai`, and why the next
  Oracle image gets a new volume name too. Rebuilding the lab takes about two minutes, but
  `docker compose down -v` takes unsaved state with it, so ask first.
- **A new Ubuntu release is a new distribution.** `02_wsl2_setup.sh` reads `lsb_release` to find the
  Microsoft package repository; run the whole setup.
- **PostGIS on existing volumes.** Back up the stopped PostgreSQL volume first. After starting
  `18-3.7`, connect as `postgres` to each database with PostGIS installed (here `postgres`,
  `template_postgis`, `geodata` and `photoservice`). Run
  [`SELECT postgis_extensions_upgrade();`](https://postgis.net/docs/manual-3.7/PostGIS_Extensions_Upgrade.html)
  once per database and check `SELECT postgis_full_version();` for pending upgrades.
  The image no longer includes the [Tiger geocoder](https://www.postgis.net/2026/06/PostGIS-Tiger-Geocoder-2025.1/).
  We left its existing 3.6.4 objects in `postgres` and `template_postgis`. The lab does not use them.
- **Redpanda.** Check the [upgrade path](https://docs.redpanda.com/streaming/current/upgrade/rolling-upgrade/)
  before switching images. The move from 26.2.1 to 26.3.2 spans one feature release.
  Back up the stopped broker volume first. Once the upgrade is finalized, switching the tag
  back cannot roll back the data.
- **Oracle:** `verify/03_geodata` asserts that all 258 geometries come back as WKT, which is the number
  that failed on Express Edition 21c. `DIFFERENCES.md` in the Python repository has the length limits
  of a bind parameter measured on 26ai, and those are the numbers to measure again.
- Then run `verify/` in both repositories.

## Python side — this repository

| What | Set in | Tested | Newest in line | Newest | Decision |
| --- | --- | --- | --- | --- | --- |
| Python on Windows | yours; `00_check_host.ps1` asks for any 3.x | 3.15.3 | 3.15.3 | the same | checked 2026-12-31 in the project virtual environment |
| Python in WSL2 | pinned, `02_wsl2_setup.sh`, compiled by pyenv | 3.14.11 | 3.14.11 | 3.15.3 | updated within 3.14 on 2026-12-31 |
| pyenv | first install, `02_wsl2_setup.sh` | 2.9.1 | 2.9.1 | the same | installed 2026-12-31 alongside PowerShell in Ubuntu 24.04 |
| Python in the photoservice container | pinned to the minor, `python:3.13-slim`; the patch moves when the image is pulled again | 3.13.18 | 3.13.18 | 3.15.3 | stay on 3.13, checked 2026-12-31 |
| pip | yours on Windows; upgraded by every run of `03_python_setup.sh` in WSL2 | 26.3 on Windows, 26.3.1 in WSL2 | 26.3.1 | the same | checked 2026-12-31 |
| Microsoft ODBC Driver 18 for SQL Server | with apt in WSL2, `02_wsl2_setup.sh`; yours on Windows | 18.7.1.1 on Windows, 18.7.2.1 in WSL2 | 18.7.1.1 on Windows, 18.7.2.1 on Linux | the same | checked 2026-12-31 |
| ruff | yours; the static check in `AGENTS.md`, not installed by the setup | 0.17.8 | 0.17.8 | the same | checked 2026-12-31 |

Nothing in `requirements.txt` is pinned, and that is deliberate — `DIFFERENCES.md` has the decision.
So for the packages *Tested* is the column that says something, and it differs between the three
places they are installed. On Windows they are yours, from `requirements-windows.txt`. In WSL2,
`03_python_setup.sh` installs them once and does not upgrade them. The photoservice container installs
its own four from the `command:` in `docker/docker-compose.yaml`, on every start but without
`--upgrade`, so it keeps what it got when the container was created. The table below records
the versions found on 2026-12-31. The Windows notebook kernel used the same Python 3.15.3
environment as the Windows verification scripts.

| Package | Windows | WSL2 | photoservice container | Newest | Decision |
| --- | --- | --- | --- | --- | --- |
| pandas | 3.1.2 | 3.1.2 | 3.1.2 | 3.1.2 | stays |
| openpyxl | 3.1.5 | 3.1.5 | — | 3.1.5 | stays |
| pyodbc | 5.5.0 | 5.5.0 | — | 5.5.0 | stays |
| psycopg | 3.3.11 | 3.3.11 | 3.3.11 | 3.3.11 | stays |
| oracledb | 26.2.0 | 26.2.0 | — | 26.2.0 | stays |
| pymongo | 4.20.3 | 4.20.3 | 4.20.3 | 4.20.3 | stays |
| confluent-kafka | 2.16.2 | 2.16.2 | 2.16.2 | 2.16.2 | stays |
| notebook | 7.7.0 | — | — | 7.7.0 | stays |

### Before changing the Python side

- **Python in WSL2:** pyenv compiles it from source, which takes several minutes, and a pyenv knows
  only the Python versions that existed when it was released — a newer Python can need a newer pyenv
  first.
- **The photoservice container** gets new packages only when it is created again, not from
  `docker compose restart photoservice`.
- **oracledb:** `DIFFERENCES.md` has measurements made with 4.0.2 — the damaged CLOB read and the long
  bind parameter that needs its `CLOB` declaration among them — and those are the numbers to measure
  again.
- **psycopg:** `COPY-TEXT-OR-BINARY.md` was measured with 3.3.4, by `measure/copy_text_or_binary.py`.
- Then run `verify/` in full.

## How to refresh it

In one session with both repositories open and the lab running, because the server versions are read
from the containers.

1. **Tested.** On Windows: `python --version` and `python -m pip list`; `00_check_host.ps1` prints the
   package versions as well. Inside WSL2, as the demo user with pyenv on the `PATH`: the same two and
   `pyenv --version`, then `dpkg-query -W` for what apt installed and `docker version`. From the
   containers: `SERVERPROPERTY('ProductVersion')`, `v$version`, `version()` with
   `postgis_lib_version()`, `db.version()`, `rpk version`, and `pip list` in the photoservice
   container. `docker image inspect` names the version of most images without starting them.
2. **Newest.** endoflife.date for the release lines and their support dates; the registries for the
   image tags — Docker Hub, `mcr.microsoft.com/v2/<repository>/tags/list`, container-registry.oracle.com;
   PyPI for the packages.
3. Run `verify/` in both repositories, so that *Tested* is true, and change the date at the top.
4. Leave a decision that is not *open* alone, unless its reason has changed.
