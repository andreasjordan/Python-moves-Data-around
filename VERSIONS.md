# Versions

Everything in this lab that has a version number: where that version is decided, which one was
tested, what is newer upstream, and what was decided about the difference. It is the plan for the
next upgrade, refreshed by hand now and then — **a dated snapshot, not an install list.** What
installs stays where it is: `requirements.txt`, `docker/docker-compose.yaml` and the setup scripts.
When one of those changes a version, this page changes in the same commit.

## Verification on 2026-12-31

Both labs ran in turn on Windows 11 against containers in the same Ubuntu distribution.
Each Windows run covered all seven scripts in [verify/](verify/README.md). The additional WSL2
runs used the same databases. The event streaming scripts call `wsl` from Windows to control
the shop.

| Repository | Full run on Windows | Additional checks in WSL2 |
| --- | --- | --- |
| PowerShell | 7.6.11 · 249/249 | 7.7.1 · 211/211 in scenarios 01–05 and `lib_grid.ps1` |
| Python | 3.15.3 · 204/204 | 3.14.11 · 166/166 in scenarios 01–05 and `lib_grid.py` |

Both connection checks passed on Windows and in WSL2. The counts cover the verification
scripts. The interactive demos were not run.

## How to read it

- **Set in** identifies the source. A pin selects a release or release line. **With apt** uses
  Ubuntu's configured repositories. **First install** keeps the existing installation on a
  rerun. **Yours** means the setup expects it on the host.
- **Tested** records the environment used for the runs above. Where a package and a loaded
  library differ, the notes give both versions.
- **Newest in line** follows the selected release line or package channel. **Newest** includes
  later stable lines (LTS for Ubuntu). These columns record availability on 2026-12-31.
- **Decision** records what to keep or change. Open upgrades and the checks they need are
  described below.

## Infrastructure — the same in both repositories

The stacks share the services below. Each repository has its own volumes and photoservice.
Stop one stack before starting the other because they publish the same ports.

| What | Set in | Tested | Newest in line | Newest | Decision |
| --- | --- | --- | --- | --- | --- |
| WSL | yours | 3.0.5.0, kernel 6.18.58.1 | 3.0.5 | the same | keep the tested host version |
| Ubuntu in WSL2 | yours, `00_check_host.ps1` suggests 24.04 | 24.04.5 LTS | 24.04.5 | 26.04.1 LTS | keep 24.04 pending a separate setup test |
| Docker Engine | with apt, `02_wsl2_setup.sh` | 29.10.2 | 29.10.2 | the same | follow the Docker apt repository |
| Docker Compose | with apt, `02_wsl2_setup.sh` | 5.8.1 | 5.8.1 | the same | follow the Docker apt repository |
| Docker Buildx | with apt, explicitly installed by the PowerShell setup | 0.39.1 | 0.39.1 | the same | needed to build the PowerShell shop |
| 7-Zip in WSL2 | with apt, `p7zip-full` provides `7za` via `7zip` | 23.01 | 23.01 | 26.07 | keep Ubuntu's package for sample extraction |
| SQL Server | pinned, `2025-CU11-GDR1-ubuntu-24.04` | 17.0.5075.4, CU11 + GDR | 17.0.5075.4 | the same | updated 2026-12-31 ([KB5133577](https://learn.microsoft.com/en-us/troubleshoot/sql/releases/sqlserver-2025/build-versions)) |
| Oracle AI Database Free | pinned, `23.26.4.0` | 23.26.4.0 | 23.26.4.0 | 23.26.4.0 | stays: the newest, moved from Express Edition 21c on 2026-12-05 |
| PostgreSQL with PostGIS | `postgis/postgis:18-3.7` pins both release lines, patch versions float | PostgreSQL 18.7, PostGIS 3.7.0 | PostgreSQL 18.7, PostGIS 3.7.0 | PostgreSQL 19.0, as `19-3.7` | stay on PostgreSQL 18, updated 2026-12-31 |
| pgAdmin | pinned, `9.20.0` | 9.20.0 | 9.20.0 | the same | updated 2026-12-31 |
| MongoDB | pinned, `8.0.40` | 8.0.40 | 8.0.40 | 9.0.9 | updated 2026-12-31 with a fresh `mongo8` volume and feature compatibility version 8.0 |
| Redpanda | pinned, `v26.3.2` | 26.3.2 | 26.3.2 | the same | updated 2026-12-31 |
| Redpanda Console | pinned, `v3.15.0` | 3.15.0 | 3.15.0 | the same | updated 2026-12-31 |

### Open upgrades

- **Ubuntu 26.04 LTS** needs a separate distribution to check both setups, the Microsoft
  packages and Docker without disturbing the shared 24.04 installation.
- **PostgreSQL 19** needs a fresh volume. Check the initialization scripts and geometry
  round trips with PostGIS before moving both labs.
- **MongoDB 9.0** needs a compatibility check for the .NET driver bundled with Mdbc
  and for PyMongo before changing both labs.

### Before changing the infrastructure

- **Change an image in both compose files at once.** Both stacks publish the same ports and create the
  same databases, and the move to Oracle 26ai went into both repositories on the same day.
- **A new major version of a database gets a fresh volume.** A data directory belongs to the release
  that created it: PostgreSQL refuses to start on the files of an earlier major, and Oracle's volume
  holds the software of its release as well — which is why it is called `oracle26ai`, and why the next
  Oracle image gets a new volume name too. Rebuilding the lab takes about two minutes, but
  `docker compose down -v` takes unsaved state with it, so ask first.
- **MongoDB.** Follow the [volume and rollback instructions](README.md#switching-from-mongodb-70-to-80).
  Check both users after initialization and a restart, then run the
  [MongoDB checks](verify/README.md#mongodb-checks). On this WSL2 host, 8.0 logged
  recommendations for XFS, the open file limit, swappiness and
  [transparent huge pages](https://www.mongodb.com/docs/manual/administration/tcmalloc-performance/).
  We kept the shared WSL2 settings unchanged for the comparison with 7.0.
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
| pip | yours on Windows, upgraded by `03_python_setup.sh` in WSL2, bundled in the shop image | 26.3 on Windows, 26.3.1 in WSL2, 26.2.2 in the shop | 26.3.1 | the same | checked 2026-12-31 |
| Microsoft ODBC Driver 18 for SQL Server | with apt in WSL2, `02_wsl2_setup.sh`; yours on Windows | 18.7.1.1 on Windows, 18.7.2.1 in WSL2 | 18.7.1.1 on Windows, 18.7.2.1 on Linux | the same | checked 2026-12-31 |
| ruff | yours; the static check in `AGENTS.md`, not installed by the setup | 0.17.8 | 0.17.8 | the same | checked 2026-12-31 |

### Python packages

The [requirements](requirements.txt) are deliberately unpinned. Windows uses
[requirements-windows.txt](requirements-windows.txt), which adds Notebook. The WSL2 setup
installs missing requirements into the selected pyenv interpreter. The shop runs pip on
each start without `--upgrade`, so a restart can retain older packages.

The first three version columns record imports on Windows and in WSL2 and the package
inventory of the running shop. A dash means the environment does not use that package.
All three environments passed `python -m pip check`.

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

Windows and WSL2 both used the binary implementation of psycopg and Thin mode in oracledb.
On both hosts `confluent_kafka.version()` reported 2.16.2 and `confluent_kafka.libversion()`
reported native librdkafka 2.16.0.

### Oracle CLOB regression

The comparison used Python 3.13.17 on Windows against the same containers. Only the driver
changed between the two runs. These are separate from the Python 3.15.3 run above.

| Named strings over 4,000 characters | oracledb 4.0.2 | oracledb 26.2.0 |
| --- | --- | --- |
| Geometries imported with the earlier `setinputsizes()` approach | 258/258 | 187/258 |
| Geometries imported with temporary CLOBs | 258/258 | 258/258 |
| Full verification with temporary CLOBs | 194/194 | 194/194 |

Keep the [temporary CLOB handling](DIFFERENCES.md#a-bind-parameter-over-4000-characters)
in `invoke_ora_query`, `read_ora_query` and `get_ora_data_reader`. The 71 failures with
`ORA-01461` occurred with the earlier approach. [lib_grid.py](verify/lib_grid.py) checks
the bind types at 4,000 and 4,001 characters and all three functions at 32,768 characters.
Both drivers passed, so this regression gives no reason to pin oracledb to 4.0.2.

### Notebook coverage and open upgrades

The Windows server listed all six notebooks. All six passed format validation. A separate
test cell checked the project interpreter, the seven shared imports and ODBC driver discovery.
The demo cells were not executed.

- **Python 3.15 in WSL2** needs a separate pyenv build and package installation on Ubuntu.
  The Windows run covered 3.15.3. Keep the verified 3.14 line for the Linux setup for now.
- **The shop** stays on 3.13 until a fresh image has installed all four packages and produced
  orders, payments and shipments on a newer interpreter.

### Before changing the Python side

- **Python in WSL2:** pyenv compiles it from source, which takes several minutes, and a pyenv knows
  only the Python versions that existed when it was released — a newer Python can need a newer pyenv
  first.
- **The photoservice container** gets new packages only when it is created again, not from
  `docker compose restart photoservice`.
- **oracledb:** repeat the [CLOB checks](#oracle-clob-regression) on a driver change.
  Keep the historical bulk-load timings in `DIFFERENCES.md` separate from those checks.
- **psycopg:** `COPY-TEXT-OR-BINARY.md` was measured with 3.3.4, by `measure/copy_text_or_binary.py`.
- Then run `verify/` in full.

## How to refresh it

Open both repositories. Start one stack at a time to read the server versions and check each shop.

1. **Tested.** On Windows: `python --version` and `python -m pip list`; `00_check_host.ps1` prints the
   package versions as well. Check the kernel's `sys.executable` and compare the imported drivers
   with the package list. Inside WSL2, as the demo user with pyenv on the `PATH`: the same two and
   `pyenv --version`, then `dpkg-query -W` for what apt installed and `docker version`. From the
   containers: `SERVERPROPERTY('ProductVersion')`, `v$version`, `version()` with
   `postgis_lib_version()`, `db.version()`, `rpk version`, and `pip list` in the photoservice
   container. `docker image inspect` names the version of most images without starting them.
2. **Newest.** endoflife.date for the release lines and their support dates; the registries for the
   image tags — Docker Hub, `mcr.microsoft.com/v2/<repository>/tags/list`, container-registry.oracle.com;
   PyPI for the packages.
3. Run `verify/` on Windows for each stack. Record additional WSL2 checks separately. Update the
   dates, counts and shared infrastructure section in both files together.
4. Leave a decision that is not *open* alone, unless its reason has changed.
