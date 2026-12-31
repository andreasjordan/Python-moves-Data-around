# verify/

The known-good numbers of `AGENTS.md`, made runnable.

**This is not a test suite.** No pytest, no framework, no CI, no fixtures and no mocking, and
`01_setup.ps1` does not call any of it. These are plain scripts that drive the shipped `lib/`
functions against the live containers and print `PASS` or `FAIL` per fact. The sibling repository has
the same folder with the same six scenarios and the same `lib_grid`, so a number that changes on one
side can be checked on the other.

## Why this folder exists

`AGENTS.md` says *"Reproduce these rather than inventing a new check"* and then gives the numbers as
prose. Three things follow from that, and all three have happened:

- **The checks get rewritten every session, differently.** Whether a run is comparable to the last one
  becomes a matter of reading two transcripts.
- **The checks have bugs, and a throwaway check takes its bugs with it.** The bugs found while building
  this folder each read as a defect in the repository for a few minutes.
- **A recorded number can stop being true without anyone noticing.** Prose cannot fail; a script can.

## Running it

Everything needs the containers up — `start_demo.ps1`, or `04_docker_compose.sh` if you are an agent
and must not sit in an interactive shell.

```
python verify/invoke_verify.py                          # everything, about three minutes
python verify/invoke_verify.py --only 06                # one scenario
python verify/invoke_verify.py --report-folder C:\tmp\v # a report file per script
```

A single script runs on its own and takes the same option:

```
python verify/02_stackexchange.py --report-path C:\tmp\stackexchange.txt
```

**Set `PYTHONIOENCODING=utf-8` if you redirect the output.** The console is `cp1252` and the sample
data is not ASCII — a StackExchange display name is `ypercubeᵀᴹ`. These scripts do not configure
logging, so the `lib/` messages are dropped and a run prints only its own `PASS`/`FAIL` lines. Call
`configure_logging` from `demo/` if you need to see what a function did.

**Why a report file exists at all:** a caller that redirects stdout may see nothing until the process
exits. `--report-path` writes with `buffering=1`, which matters when a run is watched from another window.

## What each script covers

| Script | Reproduces | Notes |
| --- | --- | --- |
| `01_timesheets.py` | 94 rows from three `Department*.xlsx`, 3 departments, 4 people | Seconds. SQL Server only. |
| `02_stackexchange.py` | `Users.xml` 12220 rows, 12179 with real milliseconds, 0 of 12220 differing on either timestamp column on all three providers with no tolerance | Half a minute. Also covers `column_map` through Badges. |
| `03_geodata.py` | 258 distinctly named features, PostGIS 258/258 with 0 invalid, Oracle 258/258 back as WKT with every coordinate equal to what was sent | About a minute. Includes a large Oracle bind for Canada. |
| `04_photoservice.py` | 24 images, 43.5 MB, byte-identical by MD5 and length; the transfer's first pass carrying the backlog | Needs the shop running. |
| `05_projectstatus.py` | 9 rows → 8 after the heading → 4 rejected for 4 named reasons → 5 land after the colour retry → 3 handed back | Seconds. The only fully deterministic scenario. |
| `06_eventstreaming.py` | The five `kfk` functions, `auto.offset.reset` three ways, one application generation on the topic, whole-millisecond timestamps, and both the replay and [MongoDB orders](#mongodb-checks) compared to PostgreSQL | **Stops and starts the shop** — see below. |
| `lib_grid.py` | The ten `lib/` functions no scenario reaches: `read_*_query`, `export_*_table`, `get_*_table_information` and `remove_mdb_collection` | **Not numbered**, and not a scenario — see below. Seconds. Builds its own five-row fixture and checks a [MongoDB round trip](#mongodb-checks). |

**Geodata.** The source can change formatting between downloads. The check reads `countries.geojson`
as a GeoJSON FeatureCollection and expects 258 Features with 258 distinct, nonblank names. Each
geometry must be a Polygon or MultiPolygon with a nonempty coordinates array. A different set of
258 distinct names can still pass. Canada's geometry must exceed 1,000,000 characters when serialized
with `json.dumps(geometry, separators=(",", ":"))` so the demo still sends a large parameter to Oracle.

**`lib_grid.py` is the one file here that is not a scenario, and the missing number says so.** Every
other script pairs with a `demo/NN_<name>.ipynb`; a `07_` would promise a seventh notebook that does not
exist. `invoke_verify.py` therefore names it explicitly instead of globbing it, and it runs last.

It exists because those nine functions **have no caller in `demo/`** — and neither do their counterparts
in the sibling, which is why they were written: the two libraries are shown side by side and a hole in
one of them shows. Nothing else in this folder would ever notice if they broke.
`remove_mdb_collection` is the tenth for the mirror-image reason: its only caller is the photoservice
container, so a scenario run exercises it by accident rather than on purpose.

Run `python verify/invoke_verify.py --only lib` to check the Oracle bind regression. Each of
`invoke_ora_query`, `read_ora_query` and `get_ora_data_reader` sends two 32768-character strings
in one query against `dual`. Oracle measures the first and returns the second for an exact comparison.
The caller's dictionary must still contain the original strings. The reader also exposes the bind
types after execution, so the test can check VARCHAR at 4000 characters and CLOB at 4001 even when
both values would fit through the query as VARCHAR.

Two things about it worth knowing before changing it:

- **It builds its own fixture rather than using scenario data**, because the properties being checked
  have to be there deliberately: four different non-zero millisecond values, a `NULL` row, `ypercubeᵀᴹ`,
  an embedded quote, and a `NUMERIC` with a negative and a zero. Five rows, and it costs no time.
- **It is the one script whose output is not purely `PASS`/`FAIL` lines.** It exercises the
  `enable_exception=False` path on purpose, and that path logs at `ERROR`. With no handler configured,
  logging's `lastResort` puts anything at `WARNING` or above on stderr — so a `Query failed:` line
  appears mid-run. A `line()` immediately before it says so, because otherwise it reads like a failure.

## Four rules these scripts follow

**Drive the shipped function, do not reimplement it.** The point is to exercise `lib/`. Where a
notebook's own helper is re-expressed — the row import in 05, the transfer body in 04 — it is because
the original is narration in a cell rather than a function, and the comment says so.

**Assert the preconditions, or the comparison measures nothing.** Every value comparison here is
preceded by a check that there was something to compare: that 12179 of 12220 `LastAccessDate` values
really do carry milliseconds, that no photo is `None` before the MD5s are taken, that payment uuids
were actually compared so the fold was doing work. **Before adding a `fact()`, ask what it would print
if the thing under test were absent.**

**Fold the column names.** PostgreSQL folds unquoted names to lower case and Oracle to upper, so one
query text comes back with three key spellings. PowerShell hides this because its property access is
case-insensitive, and a Python dict does not. `02_stackexchange.py` has a `lower_keys` helper for
exactly this.

**Do not assert a number nobody measured.** One case in particular:

- **The PhotoService transfer timings depend on how long the shop has been running.** `04` asserts the
  shape and prints the milliseconds.

**A printed number can become a fact.** For as long as the lab ran Oracle Express Edition 21c,
`03_geodata.py` printed how many of the 258 rows `SDO_UTIL.TO_WKTGEOMETRY` failed for — a different
subset in every session — and asserted only that the failure was not total. On Oracle 26ai none fail,
so the read-back is asserted now, down to every coordinate. `DIFFERENCES.md` has the numbers of both.

## MongoDB checks

- [lib_grid.py](lib_grid.py) uses the `stackexchange` account. It reads a marker back
  before replacing the collection with seven documents through the library. It checks the
  IDs, Unicode text, numbers, booleans, an explicit null, an ordered array inside a nested
  document and UTC timestamps with milliseconds. The drop checks run on the same collection.
- [06_eventstreaming.py](06_eventstreaming.py) reads `photoservice.Orders` with the
  `photoservice` account while the shop is stopped for the replay. Every PostgreSQL order
  must have exactly one document. The check compares the customer, creation time, photos
  by ID, names, quantities and unit prices. The total must equal the sum of the line prices
  in PostgreSQL. MongoDB generates its own `_id`, so the comparison uses `OrderId`.

The shop passes the same naive timestamp to both drivers. PyMongo treats it as UTC,
so this comparison checks the stored clock values. The separate library check supplies
an explicit offset and checks the corresponding UTC instant.

The shop commits in PostgreSQL before publishing to Kafka and writing to MongoDB.
Stopping it between those steps can leave one order missing from both comparisons.
The test holds a PostgreSQL `SHARE` lock on `customer` and `order_header` until the shop
stops. Reads can continue. The single shop loop finishes publishing and blocks on its
next write. The test waits up to 15 seconds for that blocked write before asking Compose
to stop the shop. Run this check with the shop as the only writer to these tables.

## What they change

They create `Verify_*` tables and drop them again — `lib_grid.py` also creates and drops a
`Verify_LibGrid` MongoDB collection, and writes its export files to a `tempfile` directory rather than
anywhere in the repository. Beyond that:

- `02_stackexchange.py` uses the shipped `Users` and `Badges` tables rather than copies, because the
  `DATETIME2(3)` and `TIMESTAMP(3)` column types are part of what is being checked, and truncates them
  at the end.
- `04_photoservice.py` loads the images into the PostgreSQL `photo` table, which is what scenario 4's
  first section does.
- **`06_eventstreaming.py` stops the shop and starts it again.** Freezing the source is the only way
  to compare a replay against PostgreSQL without the two moving apart underneath. Starting it again
  truncates its tables and empties the topic, so scenarios 4 and 6 need their usual two minutes
  afterwards.

## Adding to it

One file per scenario, numbered to match `demo/NN_<name>.ipynb`. **A script that is not a scenario is
not numbered**, is named explicitly in `invoke_verify.py` rather than globbed, and says in its docstring
what it covers that no scenario does — `lib_grid.py` is the only one today.
`verify_common.py` holds the helpers and should stay the only shared module. Its `add_repository_paths()` resolves `lib/` and `demo/` from
`__file__` rather than from the working directory, which is the one deliberate difference from the
notebooks' `sys.path.append(str(Path("../lib").resolve()))` — a verify script may be started from
anywhere.

None of it follows the `lib/` function contract; that contract is for `lib/`, and these are runnable
scripts. `ruff` covers this folder like any other.
