# DIFFERENCES.md

Where the Python port had to diverge from
[PowerShell moves Data around](https://github.com/andreasjordan/PowerShell-moves-Data-around), and why.

This is the record of the design decisions, including the alternatives that were tried and rejected.
The demo notebooks show what works; they deliberately do not show what failed. This file does.

Scope, so that it does not become a fourth dumping ground:

- **How a function behaves** belongs in `lib/README.md`.
- **Rules for working in this repository** belong in `AGENTS.md`.
- **The story told to an audience** belongs in the notebooks.
- **A decision and its evidence** belongs here. One entry per decision, appended when it is made.

Measurements were taken on the repository's own containers, against SQL Server 2025 in Docker on
WSL2, with the `dba.meta` StackExchange data. They are indicative, not benchmarks.

---

## Reading files

### The byte order mark

**The sibling:** `Get-Content` removes a BOM without mentioning it, so `$line -like '<?xml*'` matches
the first line of the StackExchange files and the format detection works.

**Python:** `open(path, encoding="utf-8")` keeps it. The first line arrives as
`'﻿<?xml version="1.0"...'`, so `line.startswith("<?xml")` is `False`.

**Decision:** `import_sql_table` takes `encoding="utf-8-sig"` as its default. `utf-8-sig` also reads
files without a BOM correctly, so it is safe as a default rather than a special case.

**Why it matters:** the failure is silent. The format is never detected, the loop parses nothing, and
the import reports zero rows without an error.

### A value that is not there

**The sibling:** `$row.AboutMe` on an `XmlElement` without that attribute returns `$null`. The import
loop is built on this — it walks the *target* columns and writes whatever `$rowObject.$sourceColumnName`
gives it.

**Python:** `row["AboutMe"]` raises `KeyError`. The dictionary from `ElementTree.attrib` only contains
the attributes that are actually in the line.

**Evidence:** in `Users.xml`, of 12220 rows — `Location` on 6813, `AboutMe` on 5824, `WebsiteUrl` on
3927. Two further columns of `dbo.Users`, `Age` and `EmailHash`, never appear in the file at all.

**Decision:** iterate the target columns and ask with `.get()`, so a missing value becomes `NULL`. Same
shape as the sibling, different mechanism.

**Note:** pandas is a third behaviour again — `DataFrame` collects every key it sees and fills the gaps
with `NaN`, and `NaN` is not `None`. That matters below.

---

## Writing to a database

### Converting strings to column types

The largest single difference in the port.

**The sibling:** builds a `DataTable` whose columns are typed from `GetSchemaTable()`, adds the strings
from the XML, and lets ADO.NET convert on the way into `SqlBulkCopy`. Nothing in the script mentions a
type.

**Python:** pyodbc has no equivalent. With `fast_executemany` it binds a value by its Python type, so a
string never arrives in an `INT` or `DATETIME` column.

**Evidence** — `Users.xml`, 12220 rows, into `dbo.Users`:

| Approach | Result |
| --- | --- |
| strings, `fast_executemany` | fails, `22018 Invalid character value for cast specification` |
| strings, no `fast_executemany` | works, **51.4 s** |
| convert from `cursor.description` | works, **0.97 s** |
| DataFrame of strings → `write_sql_table` | fails, `22003 Numeric value out of range` |
| same, with `NaN` turned into `None` | fails, `22003` again |
| convert first, then DataFrame → `write_sql_table` | works, **1.17 s** |

**Decision:** convert in Python, choosing a converter per column from the type in `cursor.description`.
That call is the counterpart of `GetSchemaTable()`. The converter table in `import_sql_table` has no
counterpart in the sibling at all.

**Rejected:** letting the driver convert, which mirrors ADO.NET most closely. It either fails outright
or costs 53×. Also rejected: building the DataFrame first — the types have to be correct *before* the
frame exists, and turning `NaN` into `None` does not rescue it.

### Matching a column name to a value

**The sibling:** never has to think about it. PowerShell property access is case insensitive, so
`$rowObject.aboutme` finds the `AboutMe` attribute and the same import loop works against SQL Server
and PostgreSQL unchanged.

**Python:** dictionary lookup is case sensitive, and the two databases do not agree on case.
SQL Server stores the identifiers as written, `CreationDate`. PostgreSQL folds unquoted identifiers to
lower case, and the tables of this repository are created unquoted, so the catalog holds
`creationdate`.

**Evidence:** for the PostgreSQL `Users` table, of fourteen columns, **zero** match an attribute of
`Users.xml` by exact name. Twelve match case insensitively.

**Decision:** both `import_sql_table` and `import_pg_table` lower case the keys of a row, the column
names and the entries of `column_map` before matching. `write_pg_table` matches its DataFrame columns
the same way, and the PostgreSQL quoting helper lower cases the identifier as well.

**Why it matters:** exact matching does not fail loudly here. It fills every column with `NULL`,
reports the correct number of rows, and returns success.

### Bulk loading

**The sibling:** `SqlBulkCopy` with `TableLock` and `UseInternalTransaction`, and `NotifyAfter` driving
a `Write-Progress` handler.

**Python:** `cursor.executemany` with `cursor.fast_executemany = True`. Batching, committing and
progress reporting are all written out by hand.

**Evidence:** roughly 10 000 rows/sec for `Users.xml` and 19 000 rows/sec for `Badges.xml` at
`batch_size=5000`.

**Consequence:** the loop is visible. That is more code than the sibling needs, but on a projector the
batching is on screen rather than hidden behind a .NET class.

### Loading into PostgreSQL: COPY

**The sibling:** `Write-PgTable` and `Import-PgTable` also use `COPY`, through Npgsql's
`BeginTextImport`.

**Python:** psycopg exposes `COPY` directly through `cursor.copy()`, and the text format takes the
values as text and lets PostgreSQL parse them into the column types.

**Evidence** — `Users.xml`, 12220 rows, into the PostgreSQL `Users` table:

| Approach | Result |
| --- | --- |
| `executemany`, converted values | 1.27 s |
| `executemany`, raw strings | 0.95 s |
| `COPY`, converted values | 0.30 s |
| `COPY`, raw strings | **0.14 s** |

All four produce identical data. Escaping was checked separately on the `Text` column of
`Comments.xml`: of 4512 rows, 24 contain a tab, a newline or a backslash, and all of them round-trip
byte-exact through `copy.write_row`.

**Decision:** `write_pg_table` and `import_pg_table` use `COPY`. `import_pg_table` passes the raw
strings, so it needs no converter table at all — the whole `_CONVERTERS` mechanism that SQL Server
forced on `import_sql_table` is absent here.

Two things the PowerShell side has to handle and this one never does, because psycopg's
`copy.write_row` does its own adaptation rather than being handed a string:

- **A `bytea` value has to be written as `\\x…`, not `\x…`.** `\x` is an escape of the copy format
  itself, so a single backslash makes PostgreSQL decode the hex into raw bytes rather than pass the
  text to the `bytea` parser — and a `0x00` in there then fails as `invalid byte sequence for
  encoding "UTF8"`.
- **A `DateTime` needs an explicit format.** PowerShell renders numbers culture invariantly but a
  `DateTime` without its milliseconds, so `Write-PgTable` formats those with `ToString('o')`.

**Why it matters:** the same problem produced opposite answers on the two databases. On SQL Server,
passing raw strings fails outright and the fastest path needs the most code. On PostgreSQL, passing
raw strings is both the fastest path and the least code.

### COPY in binary: measured, and not taken

**The alternative:** `COPY` has a binary format next to the text one. psycopg reaches it with
`(FORMAT BINARY)` and `copy.set_types()`, Npgsql with `BeginBinaryImport`. Neither repository uses it.

**Evidence** — the transfer of notebook 02, `dbo.Users` on SQL Server into `Import_Users`, 12220 rows,
and the 24 photos of scenario 4, 43.5 MB, into a `BYTEA` column. The median of five rounds, with the
lowest and the highest round in brackets:

| | Text | Binary |
| --- | --- | --- |
| Python, the rows | 270 ms (241 to 278) | 193 ms (176 to 290) |
| Python, the photos | 2402 ms (2058 to 2600) | 2249 ms (1913 to 2301) |
| The sibling, the rows | 5808 ms (4578 to 6792) | 3486 ms (2891 to 4040) |
| The sibling, the photos | 16683 ms (15313 to 17773) | 1639 ms (1447 to 2616) |

What lands is identical every time, by MD5 over all rows and byte for byte per photo. The Python
ranges overlap, and a second run gave 292 ms against 251 for the rows: binary is ahead there, and not
by much. In the sibling it is clearly ahead.

**What binary costs:** the type of every target column has to be declared. Without that, psycopg sends
an `int` as the smallest integer type that holds it, and an `id` of 1 does not fit an `INT` column. And
every value has to be of a fitting Python type: text is refused, and so is a float for a `NUMERIC`.
`import_pg_table` hands the text of a file straight to `COPY`, so it could not follow without a
converter per column — the mechanism the section above is glad not to need.

**Decision:** text stays, in both repositories. The gain is under a tenth of a second where the demos
are on this side, and the two functions that load PostgreSQL would otherwise use two formats.

**The whole comparison** is in `COPY-TEXT-OR-BINARY.md`: the code of both formats in both languages,
every case that failed with its message, and how it was measured. It is a page of its own so that
somebody who needs binary finds it without reading this file. `measure/copy_text_or_binary.py` is the
script that produced the numbers, and the sibling has its counterpart.

### Three lines the sibling needs for SQL Server, and this side does not

**The sibling:** three places where a value changed silently on its way into SQL Server, each of which
now has a line in `lib/` to prevent it.

- **A text was converted in the culture of the machine.** The typed `DataTable` in front of
  `SqlBulkCopy` and `OracleBulkCopy` reads a text in `DataTable.Locale`, so under de-DE the text
  `9876.54` landed as `987654`. It is set to the invariant culture now.
- **A `Double` is not the `Decimal` it prints as.** On PowerShell 7.7, which runs on .NET 11, `25.9`
  converts to `25.899999999999998578914528480`, and `SqlBulkCopy` cuts that off at the scale of the
  column where an `INSERT` would round. The replay of demo 06 stored a wrong price for 5219 of 6230
  order lines. `Write-SqlTable` and `Import-SqlTable` hand such a value over as its text.
- **A `DateTime` parameter was bound as the old `DATETIME`**, which counts in 1/300 of a second. The
  incremental update of demo 06 stored a different `updated_at` than the event carried for 186 of 205
  payments. `Invoke-SqlQuery`, `Read-SqlQuery` and `Get-SqlDataReader` name `DATETIME2` now.

**Python:** none of the three exists here, and the second and third were measured rather than argued,
against the lab on 2026-12-05.

| What | Sent | Stored |
| --- | --- | --- |
| Three floats through `write_sql_table` into a `NUMERIC(7, 2)` | `25.9`, `12.95`, `12.34` | `25.90`, `12.95`, `12.34` |
| Three `datetime` parameters through `invoke_sql_query` into a `DATETIME2` | `…49.052`, `…05.001`, `…59.999` | the same three |
| The `UPDATE` of notebook 06, replayed for 134 payments | `updated_at` as text | 0 of 134 differ |

The first one cannot happen by construction: `float`, `decimal.Decimal` and `datetime.fromisoformat`
do not ask a locale. The third is doubly safe in the notebook, because `json.loads` leaves a timestamp
as text and SQL Server parses that itself, where `ConvertFrom-Json` hands the sibling a `DateTime`.

**Decision:** no code on this side. The entry is here so that the three lines are not ported for the
sake of symmetry — the rule that a guard clause in the sibling is a finding here does not apply to a
guard against something this driver does not do.

### Three lines the sibling needs for Oracle, and this side does not

**The sibling:** ODP.NET disposes a data reader that nobody disposed from the thread of the garbage
collector, whenever that runs. A large CLOB that the same connection is reading at that moment
arrives with the right length and the wrong content: later parts of the text stand where earlier ones
belong. Nothing fails. And the driver leaves such a reader behind by itself, in two places:

- **`OracleBulkCopy`, whenever it has no column mappings.** One per bulk copy, whether it is handed a
  `DataTable`, its rows, its reader or an `OracleDataReader`. With mappings: none.
- **`OracleDataAdapter`, when a query fails on a row that carries a CLOB or BLOB.** Not when the query
  succeeds, not without a LOB in the row, and not when it fails before the first row.

So `Write-OraTable` and `Import-OraTable` map every column by name, although the `DataTable` they
hand over has the columns of the target already, and `Invoke-OraQuery` calls the garbage collector in
its `catch` block and waits for it.

The sibling keeps a page of its own for the defect, `ODP-NET-DEFECT.md`, written for somebody who
knows the driver and not the repositories. It has a script that reproduces everything below with
nothing but the driver, and the same result for driver 23.26.401.

**Evidence** — Oracle.ManagedDataAccess 23.26.300 against Oracle 26ai, on 2026-12-05. It began as a
CLOB that came back wrong after a query had failed, on Express Edition as well as on 26ai. One
connection, one failure per round, then three reads of generated texts of 90,000, 450,000 and
1,350,000 characters, 30 rounds where the table does not say 12:

| The failing query went through | Rounds with a wrong read |
| --- | --- |
| `Invoke-OraQuery`, CLOB in the row | 6, 8 and 11 of 30 |
| `Invoke-OraQuery`, `1/0` and no LOB | 0 of 12 |
| a data reader by hand that is disposed | 0 of 30 |
| the same reader, not disposed | 15 and 17 of 30 |
| a reader left open after a query that **succeeded** | 14 and 15 of 30 |
| `Invoke-OraQuery`, on another connection than the reads | 0 of 30 |
| `Invoke-OraQuery`, and a forced collection before the reads | 0 of 30 |

The text of 90,000 characters never came back wrong. The driver's own trace says the rest:
`OracleConfiguration.TraceLevel = 1` writes `OracleDataReader.Dispose()` on the calling thread after
a query that worked, nothing after one that failed on a row with a CLOB, and later, on another thread,
`OracleDataReader Destructor invoked by GC`. Counting that line per call is what found the bulk copy:
`Import-OraTable` and `Write-OraTable -Data` left one reader each, on every call, and so did a failed
`Invoke-OraQuery` with a LOB in the row. Nothing else in `lib/` left any.

The sibling's `verify/lib_grid.ps1` reads a CLOB of 1,988,894 characters 60 times after a
`Write-OraTable` or an `Import-OraTable`, and 60 times after a query that failed:

| | Reads that differ |
| --- | --- |
| all three functions as they are now | 0 of 60 and 0 of 60 |
| `Import-OraTable` without the mappings | 30 of 60, in both of two runs |
| `Write-OraTable` without the mappings | 29 of 60, in both of two runs |
| `Invoke-OraQuery` without the collection | 23 and 24 of 60 |

**Tried in `Invoke-OraQuery` first, and not enough:** disposing the command and the data adapter (11
to 17 of 30 rounds still wrong), `InitialLOBFetchSize = -1` so that the LOB travels with the row (8
and 12 of 30), and the three newer drivers 23.26.301, 23.26.400 and 23.26.401 (11 to 16 of 30).

**Rejected although it worked:** a data reader of our own in `Invoke-OraQuery`, disposed in a
`finally`, with `DataSet.Load` in place of the data adapter (0 of 60 rounds wrong). `Load` is not
`Fill`: for a `VARCHAR2(10) NOT NULL` it sets `AllowDBNull` to false and `MaxLength` to 10 on the
column, where `Fill` leaves them at true and unlimited. So every query that works today would have
gone down a different path to cure the ones that fail. The collection changes nothing for a query
that succeeds, and costs about a tenth of a second for one that fails.

**Python:** the same text of 1,988,894 characters through the shipped functions, python-oracledb
4.0.2 in thin mode:

| Read after | Reads that differ |
| --- | --- |
| a `write_ora_table` or an `import_ora_table` | 0 of 60 |
| a query that failed in `invoke_ora_query`, with the CLOB in the row | 0 of 60 |
| a cursor that nobody closed — one that failed, one with rows left | 0 of 60 |

CPython frees an object when the last reference to it goes, on the thread that let go of it. There is
no second thread that could meet a read half way.

**Decision:** no code on this side, and no block in `lib_grid.py`. The entry is here so that the
three lines are not ported for the sake of symmetry.

**Not established:** what the late dispose does to the read. The evidence is that the two happen
together and that the damage is gone when the reader is; a mechanism is not written down anywhere.

**Why it matters:** the first explanation that fitted was "after a failed query", and the fix for it
passed its own check. The check that was then written for the sibling failed on its first fact,
before any query had failed in it, because a bulk load in the block before had left a reader behind
as well. And a first version of that check
would have hidden the bulk load again: the collection after each failed query cleared away what the
bulk copy had left, at a moment when nothing was read. It counts the collections now, and says so
when there were none.

### Loading into Oracle: two converters, not eight

**The sibling:** `Import-OraTable` fills a `DataTable` typed from `GetSchemaTable()` and hands it to
`OracleBulkCopy`, the same shape as its SQL Server counterpart.

**Python:** Oracle has no `COPY`, so this looks like the SQL Server version — `executemany` with
batches — and the question is again which values have to be converted first. The answer is neither of
the two earlier answers.

**Evidence** — `Users.xml`, 12220 rows, into `Import_Users`:

| Approach | Result |
| --- | --- |
| raw strings | fails, `ORA-01843: not a valid month` |
| raw strings, CLOB declared with `setinputsizes` | fails, `ORA-01843` again |
| only the numbers converted | fails, `ORA-01843` again |
| only the timestamps converted | works, **0.27 s** |
| every value converted | works, 0.45 s |
| every value converted, CLOB declared with `setinputsizes` | works, **13.84 s** |

**Decision:** convert the `TIMESTAMP` and `DATE` columns and nothing else. Oracle converts the
numbers out of their strings on its own; it will not take an ISO timestamp, because that is not what
`NLS_TIMESTAMP_FORMAT` describes. So `_CONVERTERS` in `import_ora_table` has two entries where the
SQL Server version needs eight, and a column type that is *not* in the table keeps its string — the
inverse of `import_sql_table`, where a missing entry has to be an error.

**Rejected:** declaring the CLOB column with `setinputsizes`. It is the thing that looks careful, and
it costs 30×. Undeclared, a 5440 character `AboutMe` reaches the CLOB perfectly well.

**Also rejected:** `ALTER SESSION SET NLS_TIMESTAMP_FORMAT = 'YYYY-MM-DD"T"HH24:MI:SS.FF'`, which
makes raw strings work for every column, is exactly as fast (0.37 s), and would have removed the
converter table entirely. It was rejected because `write_ora_table` cannot use it: its input is a
DataFrame or a data reader, which hold `datetime` objects rather than text. Choosing it for the import
would have left the two Oracle functions solving one problem two different ways.

**Why it matters:** the same question has produced three different answers on three databases —
convert everything, convert nothing, convert two columns — and in each case the shortest code and the
fastest code were the same thing.

### The timestamp that arrived without its milliseconds

Every check short of comparing the values said it had worked.

**The sibling:** never encounters it. The `DataTable` column is typed `DateTime` from
`GetSchemaTable()`, and `OracleBulkCopy` puts it into a `TIMESTAMP(3)` with its fraction intact.

**Python:** converting the string to a `datetime` is **not enough**. oracledb binds a Python
`datetime` as `DB_TYPE_DATE`, and an Oracle `DATE` holds whole seconds. The fractional part is
dropped on the way in — with no error, no warning, and the correct number of rows reported.

**Evidence** — `Users.xml`, the `LastAccessDate` column:

| | |
| --- | --- |
| the file says | `2011-01-03T17:13:19.040` |
| `datetime.fromisoformat` gives | `datetime(2011, 1, 3, 17, 13, 19, 40000)` — correct |
| Oracle stored | `2011-01-03 17:13:19.000` — the fraction is gone |

**12179 of 12220 rows** were affected. The other 41 have a `.000` fraction in the file. `CreationDate`
matched on all 12220 rows and hid the problem completely, because those values all end in `.000`.

**Decision:** `cursor.setinputsizes(...)` declaring the `TIMESTAMP` columns as `DB_TYPE_TIMESTAMP`,
in `import_ora_table` **and** in `write_ora_table`. With it, all 12220 rows are exact, and it is
slightly *faster* than not declaring them (0.32 s against 0.34 s). Verified on every path that carries
a timestamp into Oracle: from the file, from Oracle, from PostgreSQL, and from a pandas DataFrame
whose column is `datetime64[us]`.

**Why it matters:** the first measurement of this path reported `OK - 12220 rows in 0.27 s` and was
believed. It was only caught by joining the result against the source file and comparing values, and
the comparison had to be per column — checking `CreationDate` alone would have confirmed the bug as
correct.

### A CLOB is a handle, and it prints like a string

**The sibling:** an `AboutMe` read through `OracleDataReader` is a `string`, whatever is set. What
the sibling has to set is when that text travels: left alone, ODP.NET fetches every CLOB and BLOB in
a round trip of its own, at the moment the value is asked for. Since 2026-12-06 `Get-OraDataReader`,
`Read-OraQuery` and `Export-OraTable` set `InitialLOBFetchSize = -1` on their command, so that it
comes with its row. The numbers are at the end of this entry.

**Python:** by default `oracledb` returns a `CLOB` as a `LOB` object — a lazy handle that has to be
read separately. `oracledb.defaults.fetch_lobs = False` asks for strings instead, and that default is
read **when a connection is created**, not when a row is fetched.

**Evidence:**

| | |
| --- | --- |
| `type()` of the value | `oracledb.lob.LOB` |
| the same value in a printed DataFrame | `<p>Hi, I'm not really a person.</p>…` |
| streaming it into SQL Server | fails, `Unknown object type LOB during describe` |
| full table fetch, LOB handles never read | 0.20 s |
| full table fetch, `fetch_lobs = False` | 0.27 s |
| full table fetch, then `.read()` on each LOB | **4.68 s** |

**Decision:** `connect_ora_instance` sets `oracledb.defaults.fetch_lobs = False`. A `lib/` function
writing to a driver-wide default is not pretty, but the default is consulted at connect time, so
that is the only place it can go.

**Rejected:** a per-cursor output type handler. It works and is marginally faster (0.25 s), but it has
to be repeated in `invoke_ora_query` and `get_ora_data_reader` and silently breaks whichever one it is
forgotten in.

**Why it matters:** a DataFrame full of LOB handles *looks* right on a projector, because a LOB
renders as its own content. It displays perfectly and then fails the moment the data leaves Python for
another database — which is the entire point of this demo.

**The sibling's side of it, measured on 2026-12-05 and 2026-12-06:** the 12220 rows of `Users`, of
which 5458 hold a text in `AboutMe`, read by a data reader of Oracle.ManagedDataAccess 23.26.401
from Oracle 26ai. The round trips are the server's own count for the reading session,
`SQL*Net roundtrips to/from client` in `v$sesstat`, and they were the same in every round:

| | Round trips |
| --- | --- |
| `InitialLOBFetchSize` left at 0, the default | 5542 — 84 for the rows, and one for every text |
| `InitialLOBFetchSize = -1` | 84 |
| `InitialLOBFetchSize = 32767` | 1529 — a size counts into the row, so fewer rows come per fetch |
| `OracleDataAdapter.Fill`, with the default | 84 — which is why `Invoke-OraQuery` has no such line |
| `get_ora_data_reader` here, at an `arraysize` of 100 | 123 to 125 |

A round trip costs 1 to 2 milliseconds in the lab. The transfer of these rows into PostgreSQL, which
both demos show, took 15.7 and 14.0 seconds in the sibling before the line and 5.9 and 4.9 seconds
with it, where the same rows from SQL Server took 5.1 and 4.6. What lands is the same as before, by
MD5 over all rows. `COPY-TEXT-OR-BINARY.md` has these numbers next to the ones of this side.

**What stays different** is where the line lives and what it decides. Here it is one line for the
whole driver, and it decides which type arrives: without it the transfer fails, with the message in
the table above. In the sibling it is one line per command, in three functions, because ODP.NET has
the setting nowhere else — and it decides only the time. Without it nothing fails and every value is
the same. So the sibling's `verify/lib_grid.ps1` asks the server for the round trips, through a
second connection as SYSDBA, and `lib_grid.py` has no such block.

### A read opens a transaction nobody asked for

**The sibling:** an ADO.NET or Npgsql command without an explicit transaction commits itself. There is
no state left behind after a `SELECT`.

**Python:** DB-API connections start in manual-commit mode. psycopg opens a transaction for a `SELECT`
too, and it stays open until it is ended. A connection sitting **idle in transaction** keeps the
`AccessShareLock` on everything it read.

**Evidence:** after stepping through `demo/02_stackexchange.ipynb` and leaving the kernel open, its
connection sat idle in transaction holding a lock on `badges`. The next `TRUNCATE TABLE` — from a
second run of the same notebook — blocked, and so did the run behind it. `pg_blocking_pids` showed the
chain. Nothing timed out; they would have waited forever.

**Decision:** `invoke_pg_query` and `invoke_sql_query` end the transaction after a read, not only after
a non-query. SQL Server releases read locks at the end of the statement, so it hurts far less there,
but the open transaction is the same and the two functions stay siblings.

**Rejected:** making the connections autocommit, which is what ADO.NET effectively does. It would fix
this class of problem outright, but `import_pg_table` truncates and copies in one transaction so that a
failed load does not leave the table empty, and autocommit would give that up.

**Still true:** a data reader keeps its transaction open until it is closed, because it has to. Whoever
opens a source connection for streaming should close it. `write_sql_table` closes the cursor it was
handed — that is the documented ownership — but closing a cursor is not ending a transaction, so every
transfer leaves the *source* connection `INTRANS`, and a later
`can't change 'isolation_level' now: connection in transaction status INTRANS` is the result.
`demo/04_photoservice.ipynb` ends the source transaction explicitly and says so in the narration.
Nothing in `lib/` changed for it — `write_*_table` must not commit a connection it does not own, which
is the whole point of `commit=False`.

**Why it matters:** the failure is a hang, not an error, and it happens in exactly the situation this
repository is built for — a notebook left open after stepping through it.

### A failed statement poisons the whole connection

The other half of the same problem.

**The sibling:** an Npgsql command without an explicit transaction commits or fails on its own. A failed
statement is over when it has failed, and the next one runs normally.

**Python:** PostgreSQL aborts the **entire transaction** when any statement in it fails. The connection
then answers every further statement with
`current transaction is aborted, commands ignored until end of transaction block` — until somebody
rolls back.

**Evidence:** a `DROP TABLE` for a table that did not exist yet — the ordinary way to make a script
re-runnable. It failed as expected, and then the `CREATE TABLE` after it failed too, and so did
everything else on that connection. The reported error named the aborted transaction, not the `DROP`
that caused it.

**Decision:** roll back in the failure path of `invoke_pg_query`, and in `invoke_sql_query` and
`invoke_ora_query` as well. Only PostgreSQL needs it, but a failed statement should not leave anything
behind on any of them, and the three functions stay siblings.

**Already correct elsewhere:** `import_pg_table` and `write_pg_table` have rolled back on failure from
the start. `invoke_pg_query` was the one that did not, which is what made it hard to spot.

**Why it matters:** in a notebook this is worse than a plain error. One mistyped query, and every cell
after it fails with a message that does not mention the mistake.

### A transaction has no object to pass around

**The sibling:** `$connection.BeginTransaction()` returns a transaction object, and every command it is
handed to belongs to that transaction. Nine functions take `-Transaction` for exactly that reason.

**Python:** DB-API has no transaction object. The transaction belongs to the **connection** — it is
opened by the first statement and it ends when the connection is committed or rolled back. There is
nothing to hand to a function, so `-Transaction` cannot be ported as a parameter at all.

**Evidence:** worse than missing, the parameter was impossible. Every function in `lib/` committed
unconditionally: `write_sql_table` after each batch, `invoke_sql_query` even after a `SELECT` (see *A
read opens a transaction nobody asked for*). Two calls could therefore never make up one unit of work.

**Decision:** the six `invoke_*_query` and `write_*_table` functions take `commit=True`. With
`commit=False` a function neither commits nor rolls back, so several calls make up one unit of work and
the caller ends it. The notebook then shows the idiom each driver actually has: psycopg's
`with connection.transaction():` on the PostgreSQL side, a plain `connection.commit()` on the pyodbc
side.

The three `get_*_data_reader` functions get **nothing**, and that is not an omission. A Python cursor is
created on a connection and is already inside whatever transaction that connection has open.

**Rejected:** a `transaction=` parameter taking a psycopg `Transaction` or a marker object, to keep the
sibling's name. It would have invented an object Python does not have, and hidden the one thing worth
showing — that the transaction is a property of the connection, not of the statement. **Also
rejected:** leaving the transaction sections out of the demo, which would have dropped a key takeaway
the sibling names explicitly.

**Why it matters:** it is the clearest example in the port of a parameter that cannot be translated,
only replaced.

### Named parameters

**The sibling:** ADO.NET has real named parameters, and `Invoke-SqlQuery` also exposes
`-ParameterTypes` to pin a `SqlDbType` per parameter.

**Python:** the two drivers disagree. pyodbc supports positional `?` only. psycopg has real named
parameters, written `%(name)s`.

**Decision:** both functions accept the same dict and the same `:name` / `@name` syntax in the query,
so the call sites stay identical across providers. What they do with it differs — `invoke_sql_query`
rewrites to `?` and collects the values in order of appearance, `invoke_pg_query` only renames to
`%(name)s` and passes the dict through untouched.

**Limitation, accepted:** the rewrite is a regular expression that does not know about string literals,
so a `:` inside a quoted string in the query would be mangled. There is no equivalent of
`-ParameterTypes` in either.

**And a limitation that was not accepted.** Both SQL Server and PostgreSQL use a doubled colon as an
operator — `geometry::STGeomFromText(...)`, `value::numeric` — and the rewrite read the second colon as
the start of a parameter name:

| Query | Before |
| --- | --- |
| `geometry::STGeomFromText(@wkt, 4326)` | `KeyError: "Named parameter 'STGeomFromText' not provided"` |
| `SELECT laenge::numeric … WHERE x = :abschnitt` | `KeyError: "Named parameter 'numeric' not provided"` |

The very first statement of `demo/03_geodata.ipynb` is the first one in that table. **Fix:** a `(?<!:)`
in front of the colon, in all three functions. Checked against `:a::text`, where a parameter and a cast
sit next to each other, and against every query the notebooks use. The ADO.NET side cannot have this
bug at all, because it never rewrites anything.

---

### Streaming from one table into another

**The sibling:** `Get-SqlDataReader` returns a `DbDataReader` and `Write-SqlTable` hands it straight to
`SqlBulkCopy.WriteToServer($reader)`, a single call that does the whole transfer.

**Python:** a cursor after `execute()` already is that reader, so `get_sql_data_reader` returns the
cursor as it is. There is no `WriteToServer` equivalent, so the writer loops: `fetchmany(batch_size)`,
build the tuples, `executemany` or `COPY`, repeat.

**Consequence, and arguably an improvement:** the loop is on screen. The .NET version hides the
transfer inside one method call; here the audience sees the batch being fetched, mapped and written.

**Decision:** the writer closes the reader it was handed, mirroring the sibling. The alternative — the
caller closes it — was rejected only because it would diverge from the sibling for no gain.

**Where the two differ in how:** here it is one `finally` around the whole function, so there is no
way out that skips it. The sibling's `Write-*Table` is a sequence of steps that each `return` on
failure, and each of those needs its own `Dispose()`. On 2026-12-05 `Write-SqlTable` turned out to
have missed four of them and `Write-OraTable` one. A reader from Oracle, handed to each writer and
asked afterwards whether it is closed:

| The writer gives up because | `Write-SqlTable` before | all three in the sibling now | all three here |
| --- | --- | --- | --- |
| the target is not there | closed | closed | closed |
| the target lacks a column of the source | **open** | closed | closed |
| the target cannot be truncated | **open** | closed | closed |
| the bulk copy cannot be set up, with a `-BatchSize` of -1 | **open** | closed, and `Write-PgTable` has no such failure | no such step |
| a row is refused | closed | closed | closed |

The fifth place, in both `Write-SqlTable` and `Write-OraTable`, is taken when the source cannot
describe its own columns. No real reader does that, so it was shown with an object that only has the
two methods. A reader from Oracle that stays open is not harmless in the sibling — see *Three lines
the sibling needs for Oracle, and this side does not*.

**Evidence**, 12220 rows. The first four were measured together, the Oracle five in a later run, so
compare within a block rather than across them:

| From | To | Result |
| --- | --- | --- |
| SQL Server | SQL Server | 1.00 s |
| PostgreSQL | SQL Server | 0.88 s |
| SQL Server | PostgreSQL | 0.31 s |
| PostgreSQL | PostgreSQL | 0.16 s |
| Oracle | Oracle | 0.89 s |
| SQL Server | Oracle | 0.61 s |
| PostgreSQL | Oracle | 0.48 s |
| Oracle | SQL Server | 1.03 s |
| Oracle | PostgreSQL | 0.50 s |

Nothing had to be converted between the systems: psycopg hands out Python objects, pyodbc takes Python
objects, and the dates, integers and `NULL`s survive unchanged. The two targets that are PostgreSQL are
the fast ones, for the same reason the file import was — `COPY`.

**With one exception, and it is Oracle on both sides of it.** Writing *into* Oracle needs the
`TIMESTAMP` columns declared or the milliseconds are lost, and reading *out of* Oracle needs
`fetch_lobs = False` or pyodbc is handed a LOB object it cannot describe. Once those two lines are in
place, all nine directions carry the data through unchanged.

**Known limitation:** psycopg's normal cursor fetches the whole result before the first `fetchmany`
returns, so `get_pg_data_reader` streams from the writer's point of view but not from the server's. A
server-side cursor would change that. `Get-PgDataReader` does stream, so this is a real difference and
not just an implementation detail. The next entry says what the server-side cursor was measured at,
and why it was not taken.

### A server-side cursor: measured, and not taken

**The sibling:** `Get-PgDataReader` returns an `NpgsqlDataReader`, which takes the rows from the server
as the writer asks for them.

**Python:** `connection.cursor()` is a client-side cursor in psycopg. `execute()` returns when the whole
result has arrived, and `fetchmany` hands it out from memory. A server-side cursor,
`connection.cursor(name="reader")`, leaves the rows on the server and fetches them batch by batch. It
would be one argument in `get_pg_data_reader` and one in `read_pg_query`.

**Evidence** — the 24 photos of scenario 4, 43.5 MB, read with `fetchmany(5)` on 2026-12-05 with
psycopg 3.3.4. Milliseconds from the call of `execute()`, the median of five rounds taking turns, with
the lowest and the highest round in brackets:

| | Client-side, as shipped | Server-side |
| --- | --- | --- |
| `execute()` returns | 427 (387 to 544) | 5 (3 to 5) |
| The first five rows are in hand | 460 (414 to 565) | 97 (68 to 121) |
| All 24 rows are read | 569 (542 to 664) | 573 (498 to 645) |

A second run gave 733 against 621 for the whole read, and the ranges overlap both times: the total
does not differ. What differs is when the data arrives — all of it before the first row, or five rows
at a time. Time was measured, memory was not.

**What a server-side cursor costs**, each case reproduced against the lab:

- **Two readers that are open at the same time need two names.** A second `cursor(name="reader")` on
  the same connection fails with `DuplicateCursor: cursor "reader" already exists`. No notebook does
  that today — each reader is closed by its writer before the next one is opened — so one fixed name
  would work until somebody opens a second reader.
- **A commit on the source connection ends the reader.** The next `fetchmany` fails with
  `InvalidCursorName: cursor "reader" does not exist`. The client-side cursor reads on across a commit,
  because it already holds its rows. `invoke_pg_query` commits after every `SELECT`, so one such call
  between two batches would be enough.
- **Reading during a `COPY` on the same connection does not fail, it hangs.** That is a transfer from
  PostgreSQL to PostgreSQL over one connection: `write_pg_table` calls `fetchmany` inside its `COPY`,
  the connection is busy with the `COPY`, and the fetch never returns. The probe was stopped after 20
  seconds, and the first version of it, which had no such limit, sat for five minutes. With the
  client-side cursor the same transfer works. No notebook reads and writes PostgreSQL over one
  connection, so this too is a trap for the next change and not for a demo.

**Decision:** the client-side cursor stays. No table in the lab is too large for memory, and the gain
is the first rows a third of a second earlier. The third cost is a notebook cell that never finishes,
with no message — the failure this repository has met before under *A read opens a transaction nobody
asked for*, and the hardest kind to explain in front of an audience.

**When it is the right choice:** a source that does not fit in memory, read over a connection that
does nothing else until the reader is closed. Then it is the one argument, with a name per reader.

---

### A streamed query is a generator, so it has not run yet

**The sibling:** `Read-SqlQuery` writes one `[PSCustomObject]` per row to the pipeline inside its
`while ($reader.Read())` loop. PowerShell streams that into whatever comes next, and the function has
already started running by the time the caller sees anything.

**Python:** the counterpart of writing to the pipeline is `yield`, so `read_sql_query`,
`read_ora_query` and `read_pg_query` are generators. That is the natural translation and it is not a
free one — three things about the call site change:

- **Calling the function runs nothing.** No cursor is opened and no SQL is sent until the caller
  iterates. `read_sql_query(...)` on a line by itself is inert; `list(read_sql_query(...))` is the query.
- **A failure arrives on the first `next()`**, not on the call. With `enable_exception=True` that is
  where the exception is raised, which means a `try` around the *call* catches nothing.
- **The `return None` of the error contract becomes "stop yielding".** It is the same statement and it
  has the same effect — the caller's loop ends rather than running on as if the query had worked — but
  it returns no value to anybody, because a generator's return value is not what the caller sees.

**Decision:** generators, and no `as_type`. `Read-*Query` has no `-As` either — it emits objects and
nothing else — so there was nothing to select between.

**And one consequence that is not cosmetic.** `invoke_*_query` commits right after `fetchall()`, because
by then the read is over. A generator's read is over only when the last row has been handed over, so the
commit is after the loop — and **a caller that abandons the generator half way leaves the transaction
open.** On PostgreSQL that is the failure described in *A read opens a transaction nobody asked for*: an
idle-in-transaction connection keeps its locks and the next `TRUNCATE` anywhere waits forever. The
sibling cannot have this problem, because an ADO.NET command without an explicit transaction commits
itself.

**Rejected:** returning a list and calling it streamed, which is what a careless port does and would
have made the function identical to `invoke_*_query` with a different name. **Also rejected:** a
`batch_size` parameter to control `fetchmany`. The sibling reads row by row and has no such parameter,
and the drivers already read ahead — oracledb in `arraysize` chunks — so it would have been a knob over
something already being done.

**Verified** against live containers on all three providers: the streamed rows equal what
`invoke_*_query` returns row for row, including milliseconds and non-ASCII text; a bad query raises on
the first `next()` with `enable_exception=True` and yields nothing without it; and the connection is
still usable afterwards, which on PostgreSQL is what the rollback in the `except` block buys.

### Table to file, and the three types JSON refuses

**The sibling:** `Export-SqlTable` pipes each row's ordered hashtable through `ConvertTo-Json -Compress`
into a `StreamWriter`. .NET converts every value on the way, so the function says nothing about types.

**Python:** `json.dumps` refuses a `datetime`, a `Decimal` and a `UUID` outright, and the tables here
hold all three. So `export_*_table` needs a `default=` hook where the sibling needs nothing.

**Decision:** `str()` for those three, which is the decision `write_kfk_topic` already made for the same
reason — and it is the one that reads back, because `str(datetime)` is exactly the format
`datetime.fromisoformat` accepts. So an export can be loaded again by `import_*_table`, and the file
format is deliberately the same one-JSON-object-per-line that `import_*_table` already detects.

**Where it stops:** a binary column **raises**. `str(b"\x89PNG")` would write `"b'\\x89PNG'"` — a string
that looks like a value and is not one, and that no importer would ever turn back into bytes. That is the
same choice `import_sql_table` makes when it has no converter for a column type: fail rather than pass
something through. `ConvertTo-Json` does better here, writing a `byte[]` as an array of numbers, so this
is a place where the sibling is genuinely ahead. Nothing needs to export a `VARBINARY`, `bytea` or `BLOB`
today, and when something does, this stops first instead of writing rubbish.

**A smaller difference, and it costs nothing:** .NET's `Encoding.UTF8` emits a byte order mark, so the
sibling's exports start with one and these do not. `import_*_table` defaults to `utf-8-sig`, whose decoder
reads a file without a BOM perfectly well, so the round trip works either way.

**Verified:** export then `import_*_table` into a second table, compared column by column against the
source on SQL Server, PostgreSQL and Oracle — five rows including a `NULL` row, `ypercubeᵀᴹ`, a
`NUMERIC`, and four timestamps whose milliseconds are all different and none of them zero. All three
providers round-trip every value. The `NULL` row comes back as `null` in the JSON rather than the string
`"None"`, which is the mistake this check exists to catch.

### The same question in three units, and a column that is not a column

**The sibling:** `Get-SqlTableInformation` returns `Table` / `Pages` / `Rows`, the Oracle one returns
`Blocks`, the PostgreSQL one returns `Bytes`. Three names for the same idea, because
`sys.allocation_units`, `user_segments` and `pg_relation_size` count in three different things.

**Decision:** keep all three names and all three units. Normalising them to bytes would mean multiplying
by a page size this code does not know, and it would hide the most interesting thing about the family —
that "how big is this table" has three different answers depending on who you ask.

**Python:** a DataFrame rather than one object per table, because that is the canonical shape for data in
flight here and it is what a notebook renders without being asked.

**Three things came out of writing these that were not obvious:**

- **`as_type="single_value"` is not `As = 'SingleValue'`.** The sibling uses `SingleValue` for both "the
  count" and "the whole column of table names", because PowerShell expands the column into an array.
  `single_value` returns the first value of the first row and nothing else, so the list of names is read
  with `as_type="list"`. These are the first callers to hit that, and a careless port would have listed
  exactly one table and looked like it worked.
- **The sibling's `LIKE 'BASE_TABLE'` found `'BASE TABLE'` only because `_` is a single-character
  wildcard in `LIKE`.** Measured on the lab: `table_type = 'BASE TABLE'` and `table_type LIKE
  'BASE_TABLE'` both return 19 tables, `table_type = 'BASE_TABLE'` returns 0. It read like a typo that
  happened to work, so the Python version spelled the value out — and the sibling does so now as well.
- **Identifier folding is per provider**, `.lower()` for PostgreSQL and `.upper()` for Oracle, and the
  sibling folds the same way. Without it the size query looks for a segment called `users`, finds none
  and reports `Blocks = 0` — a wrong answer that reads like a real one. Measured on the sibling's
  Oracle function before it folded: `Blocks = 0` for `Verify_LibGrid` and for `verify_libgrid`, and
  `Blocks = 8` for `VERIFY_LIBGRID`, over the same five rows.

### The second kind of import between lib/ files

**The sibling:** `Get-SqlTableInformation` is three `Invoke-SqlQuery` calls. Everything in `lib/` is
dot-sourced into one session, so calling one library function from another costs nothing and is
invisible.

**Python:** it costs an import line, and this is the first time a `lib/` file imports a **public**
function from another `lib/` file. That is a different thing from the `_prepare_query_and_params`
exception recorded under *The first `_` helper that is used outside its own file*: that one shares a
private helper, this one calls the public surface.

**Decision:** import it. The alternative was to reimplement the three queries against a raw cursor,
which would have hidden the one thing the two files most obviously have in common — that this function
*is* three queries and nothing else.

**Rejected:** a shared `_query` helper module for the three, which would have added a file that exists
only to avoid an import, and broken the one-public-function-per-file rule to do it.

### `@queryParams` and `**query_params`

**The sibling:** the three `Get-*TableInformation` functions put the arguments their queries share —
`Connection`, `As = 'SingleValue'`, `EnableException = $true` — into `$queryParams` once and splat them
into every `Invoke-*Query` call with `@queryParams`.

**Python:** `**` on a dictionary is the same thing, and the three functions here now do the same with
`query_params`. They are the only place in `lib/` where a call is not written with one keyword argument
per line, and they are that place because their counterparts are.

**Decision:** the size query and the row count take `**query_params`. The call that lists the tables
does not, and is written out in full: it needs `as_type="list"` where the dictionary says
`"single_value"`, which is the difference recorded under *The same question in three units*.

**What it saved, measured rather than hoped:** 6 code lines in the SQL Server function and 2 each in
the other two. The 120 columns of `ruff.toml` are why it is not more — the sibling's size query for
Oracle is one line of 182 characters, and here it still wraps.

**Rejected:** overriding one key for the listing call, `**{**query_params, "as_type": "list"}`. It
makes the one call that differs look like the two that do not.

### Three parameters that were not ported, and what each would have cost

**The sibling:** `-ParameterTypes` and `-QueryTimeout` on `Invoke-*Query`, `Read-*Query` and
`Get-*DataReader`; `-Last` on `Read-MdbCollection`.

**Decision: none of the three, and each for its own reason.** They were looked at together, deliberately,
because "the grid is full but three parameters are missing" is the kind of gap that gets rediscovered.

| Parameter | What Python would need | Why not |
| --- | --- | --- |
| `-ParameterTypes` | `cursor.setinputsizes` on oracledb and pyodbc; **nothing at all on psycopg**, which infers the type from the Python object and offers no per-parameter override | One cell of the row would stay empty whatever was built, and no demo passes it. `invoke_ora_query` already uses `setinputsizes` internally for the >4000-character CLOB guard, which is the one case that actually came up. |
| `-QueryTimeout` | three unrelated mechanisms: `Connection.timeout` in pyodbc, `SET statement_timeout` in PostgreSQL, `Connection.call_timeout` in oracledb | All three live on the **connection**, not on the statement, so a per-call parameter would have to set and restore one — a defensive layer around something no demo uses. `invoke_sql_query` carried a commented-out `cursor.timeout` and a `# TODO` saying pyodbc has no timeout of its own; both are gone, because pyodbc *does* have one and it is `Connection.timeout`. |
| `-Last` | reverse the sort and limit | Only means anything alongside a sort, pymongo has no equivalent, and no demo uses it. |

**Rejected:** adding all three for grid symmetry. The prime directive is readability on a projector, and
three parameters across seven functions that nothing calls is surface, not teaching. **Also rejected:**
saying nothing and leaving them as apparent oversights, which is what this file exists to prevent.

**A finding on the other side, fixed in the same turn.** Porting `Read-*Query` meant reading it, and
`-ParameterTypes` in `Read-PgQuery` and `Read-OraQuery` set `$parameter.SqlDbType` — a property that
exists only on `SqlParameter`. Checked against the DLLs the repository downloads:

```
NpgsqlParameter:  DbType, NpgsqlDbType
OracleParameter:  DbType, OracleDbType, OracleDbTypeEx
SqlParameter:     DbType, SqlDbType
$p.SqlDbType = 'Int'  ->  The property 'SqlDbType' cannot be found on this object.
```

All three `Read-*Query.ps1` files were a copy of the SQL Server one with the connection type changed, so
`Read-OraQuery` was also missing the `BindByName = $true` and the CLOB guard that `Invoke-OraQuery` and
`Get-OraDataReader` both carry — without `BindByName`, Oracle binds named parameters by **position**,
which is the quiet kind of wrong. `Invoke-*Query` and `Get-*DataReader` were correct all along. Nothing
calls `-ParameterTypes`, which is why none of it had ever been noticed.

## Geodata

### The namespace nobody mentions

**The sibling:** `Import-GpxFile` reads `([xml]$content).gpx`, then `$gpx.trk`, `$track.trkseg`,
`$segment.trkpt`. PowerShell's XML adapter resolves those names without caring which namespace the
document declares.

**Python:** `ElementTree` puts the namespace into every tag. A `<trk>` in a document that declares
`xmlns="http://www.topografix.com/GPX/1/1"` arrives as `{http://www.topografix.com/GPX/1/1}trk`, and
`root.findall("trk")` finds nothing.

**Evidence, and this is the part that matters:** the twenty sample files do not agree on the namespace.
Fourteen declare GPX **1/1**, six declare GPX **1/0** — both berlin.de downloads, from the same
archive. So a port that pins the namespace to the version it happened to test against would silently
return **zero rows for six of the twenty files**.

**Decision:** match with the `{*}` wildcard — `root.findall("{*}trk")` — which accepts any namespace and
is the closest thing Python has to `$gpx.trk`.

**Rejected:** registering the namespace, or stripping it from the document before parsing. Both work
for one version and quietly fail for the other.

**A place where Python is shorter, for once:** a GPX name is often a CDATA section, and the sibling has
to check `$name.'#cdata-section'` and fall back. `ElementTree` hands over the text of a CDATA section
like any other text, so `_name_of` is two lines with no special case.

### A bind parameter over 4000 characters

**The sibling:** `Invoke-OraQuery` carries a guard that looks like an afterthought and is not:

```powershell
} elseif ($ParameterValues[$parameterName].Length -gt 4000) {
    $parameter.OracleDbType = 'CLOB'
}
```

**Python:** `invoke_ora_query` was written without it, because nothing in the StackExchange scenario
passes a long parameter. The GeoJSON import does: a country geometry serialised as JSON runs from 125
characters to 1573724, and 190 of the 258 features are over 4000.

**Evidence** — `countries.geojson` into `SDO_UTIL.FROM_GEOJSON(:geometry)`:

| | Result |
| --- | --- |
| without the guard | **187 of 258 rows**, 71 failures with `ORA-01461: can bind a LONG value only for insert into a LONG column` |
| with the guard | **258 of 258 rows**, including Canada at 1.5 MB |

**Decision:** the same guard, the same limit — declare any string parameter longer than 4000
characters as `oracledb.DB_TYPE_CLOB` via `setinputsizes`. It is in **all three Oracle functions that
bind parameters**: `invoke_ora_query`, `read_ora_query` and `get_ora_data_reader`, matching
`Invoke-OraQuery`, `Read-OraQuery` and `Get-OraDataReader`. Three inline copies rather than a shared
helper, which is what the sibling does too.

**The part worth pausing on:** this is the exact opposite of the Oracle bulk-load decision above. There,
declaring a CLOB column costs 30× and is avoided; here, declaring it is the only way the value arrives
at all. The difference is where the value is going — `executemany` into a `CLOB` *column* works
undeclared, while a single `execute` binding into a *function argument* does not, because oracledb
sends it as a LONG and Oracle only accepts a LONG bind for a LONG column.

**Why it matters:** the failure is loud, but it is also partial — 187 rows landed and looked fine.

**A correction to the threshold, measured when `get_ora_data_reader` was the last function still missing
the guard.** The 4000 limit comes from the sibling and is the right place to put it, but **oracledb in
thin mode does not fail at 4001** and it does not raise `ORA-01461` either. Unguarded, with the value
bound into `SDO_UTIL.FROM_GEOJSON(:geometry)` and into a plain `LENGTH(:big)`:

| Parameter length | Unguarded | Guarded |
| --- | --- | --- |
| 4001 | OK | OK |
| 25000 | OK | OK |
| 255306 | **`ORA-01460: unimplemented or unreasonable conversion requested`** | OK |
| 1276416 | **`ORA-01460`** | OK |

So the error is `ORA-01460` rather than the `ORA-01461` the .NET provider raises, and it starts somewhere
between 25000 and 255306 characters rather than at 4000. **Do not narrow the guard to that measured
range** — where exactly thin mode gives up is not established, the 4000 boundary is the documented one
for a `VARCHAR2` bind, and 190 of the 258 GeoJSON features are over it. The point of writing this down is
that a check built around `ORA-01461` at 4001 characters would find nothing and read as green.

**Measured again on Oracle 26ai, with more lengths** (2026-12-05, oracledb 4.0.2, into `LENGTH(:big)`):
unguarded it is OK up to **32767** characters and answers `ORA-01460` from **32768**; guarded it is OK
at every length up to 1276416. So the range has an edge on this release, and the advice does not change
— the guard stays at 4000.

**Caution, from the time the lab ran Express Edition 21c:** the obvious probe,
`SDO_UTIL.TO_WKTGEOMETRY(...)`, was **non-deterministic** there — see *The Oracle round trip that was
not symmetrical, until the image changed*. The same 25556 character value passed on one run and answered
`ORA-13199` on the next, which looked exactly like a bind failure and was not one. A non-spatial
expression such as `LENGTH(:big)` measures the bind and nothing else, on any release.

### json.dumps needs separators, or Indonesia does not fit

**The sibling:** `$feature.geometry | ConvertTo-Json -Depth 4 -Compress`. The `-Compress` removes every
space.

**Python:** `json.dumps(feature["geometry"], separators=(",", ":"))`. Without the `separators` argument
json.dumps writes `", "` and `": "`, which on a large coordinate array adds about a third to the
length.

**Evidence, measured by leaving the argument out:** 257 of the 258 features still land in Oracle, and
**Indonesia** fails with

```
ORA-40441: JSON syntax error
ORA-06512: at "MDSYS.SDO_UTIL", line 7474
```

PostGIS accepts the spaced form for all 258, so the failure is Oracle's alone and shows up in exactly
one country. Canada is the largest geometry in the file at 1.5 MB and is *not* the one that breaks.

**Oracle 26ai did not change this.** Measured on 2026-12-05 by leaving the argument out again: 257 of
258 land, and Indonesia fails with the same `ORA-40441`, now raised at line 9903 of `MDSYS.SDO_UTIL`.

**Decision:** keep `separators=(",", ":")`. It is not cosmetic and it is not a style choice, and
`verify/03_geodata.py` carries the same comment so that the next person to tidy it up finds the reason
first. The 4000-character CLOB guard is a separate thing and does not cover this — Indonesia is far
over 4000 either way, so the CLOB is bound in both cases.

### Selecting a geometry column, three answers

**The sibling:** notes in the demo that `SELECT * FROM dbo.berlin_tours` does not work and records the
error — `DataReader.GetFieldType(2) returned null` — then selects `geometry.STAsText()` instead.

**Python:** the same statement fails, with a different message, and the three providers disagree about
what a geometry column even is over the wire:

| | `SELECT *` on the geometry column |
| --- | --- |
| SQL Server | fails: `ODBC SQL type -151 is not yet supported. column-index=2 type=-151` |
| PostgreSQL | succeeds, and returns a `str` — the hex EWKB, `0102000020E6100000…` |
| Oracle | an `SDO_GEOMETRY` object, which is why the demo asks for WKT instead |

**Decision:** the demo reads geometry back as WKT everywhere — `geometry.STAsText()`,
`SDO_UTIL.TO_WKTGEOMETRY(...)` — exactly as the sibling does. WKT is the common currency between all
three, in both directions.

**Consequence:** the lesson survives the port and gets slightly better. Here you can also see that
"cannot represent it" and "hands you something unusable" are different failures, and only one of them
tells you so.

### The Oracle round trip that was not symmetrical, until the image changed

**The sibling:** had one line in `03_geodata.ps1` with a comment — `SDO_UTIL.TO_WKTGEOMETRY` fails
with `ORA-13199: wk buffer merge failure` — and a link to a Stack Overflow question about it.

**Python:** the same, and looking closer made it worse rather than better. It was not that the call
failed; it failed for *some* rows, a different set in every session, and one failing row took the whole
statement with it. The notebook ended in a dead end with four rejected explanations written out, and
`verify/03_geodata` printed a failure count on both sides that nobody could assert.

**What it was, as far as it can be seen from outside:** a defect in the native WKT and WKB writer of
Oracle Express Edition 21.3.0.0.0, in the step that merges its work buffers. Measured on 2026-12-05 over
one import that was kept, so every row of the table is about the same stored rows — and the two releases
store the same geometry, 258 of 258 by a fingerprint of their ordinates:

| | Express Edition 21.3 | 26ai Free 23.26.4 |
| --- | --- | --- |
| one session, five passes over the 258 rows | 53, 72, 73, 72, 73 failures | 0 in every pass |
| a fresh session per pass, through `Invoke-OraQuery` | 73, 42, 64, 64, 42, 64, 64, 73 | 0 in 8 passes |
| inside the database, one PL/SQL block per session | 8 to 71 in 30 sessions, twelve different sets of rows | 0 in 30 sessions |
| through python-oracledb | 31 to 77 in 24 passes | 0 in 8 passes |
| `Get_WKT`, `TO_WKBGEOMETRY`, `Get_WKB` | fail the same way, 12 to 65 a pass | 0 |
| `TO_GEOJSON`, `TO_GMLGEOMETRY`, `TO_KMLGEOMETRY` | never failed | not run |
| the 19 Berlin tracks, 684 calls | 56 failed | 0 |
| generated line strings of 600 and 1000 points, 480 calls | 175 failed | 0 |
| rows whose WKT is shorter than 8305 characters | never failed, in any run | nothing fails at any length |
| Togo, thirty times in a row, in 8 sessions | 30 of 30 in seven; in the eighth, 1 and then 29 failures | 240 of 240 |
| process memory of one session for one pass | 288 to 1835 MB | 27 to 29 MB |
| `SDO_UTIL.TO_WKTGEOMETRY_J`, in the same package | 258 of 258 in every pass, byte-identical | 258 of 258 |

**The step has a name, and it is Oracle's.** One run pushed the Express Edition instance over
`PGA_AGGREGATE_LIMIT`. The incident trace shows `SDO_UTIL.TO_WKTGEOMETRY_INT` line 857 — the line in
every `ORA-13199` stack — calling the C function `mdtbufMerge`, in a process holding 1926 MB.

**Explanations checked on Express Edition, none of them right:**

- **Not size alone.** Nothing under 8305 characters failed, but above that the largest rows were not
  the likeliest to fail, and Canada converted in about half of the sessions.
- **Not validity.** `SDO_GEOM.VALIDATE_GEOMETRY_WITH_CONTEXT` returned the same
  `13367 [Element <1>] [Ring <1>]` for rows that converted and rows that did not.
- **Not a missing `RECTIFY_GEOMETRY`.** Rectifying on the way out rescued 10 of 57 in one run. And the
  GPX geometries *were* rectified on the way in, and still failed.
- **Not the import.** Two imports of the same file stored identical geometries.
- **Not the driver.** .NET, python-oracledb and pure PL/SQL all showed it.
- **Not memory pressure.** 887 failures happened while the container never touched its 3 GB limit, and
  a single failing call used 4 to 12 MB.
- **Not `spatial_vector_acceleration`.** 26 to 52 failures a pass with it on, and the same with it off.
- **Not the countries file.** Line strings generated inside the database failed too.
- **Not random per call.** Identical calls repeated their result until the session converted something
  else; a single Canada conversion turned 29 failures in a row into successes. The outcome followed what
  the database session had done before, not the geometry.

**Not established, and no longer worth establishing:** what the merge step read wrongly, and which
session states set it off. Oracle bug 33561708 is named in a comment on the Stack Overflow question and
was not verified.

**The text did not change, only whether it arrives.** For 255 of the 258 countries the WKT from 26ai
is byte-identical to what `TO_WKTGEOMETRY_J` returned on Express Edition. Brazil, the United Kingdom
and Ecuador differ in one number each, and only in how it is written: `0.000092` from 26ai where the
Java variant writes `9.2E-5`.

**Decision:** move the lab to 26ai — see *Oracle 26ai Free instead of Express Edition 21c* — and take
the dead end out of both demos. The notebook reads the 258 countries back in one cell, as the sibling
does in one line, and `verify/03_geodata` asserts it on both sides: 258 of 258, and all 1096944 numbers
in them equal to the numbers that were sent. The `BERLIN_TOURS` cell still reads a `COUNT(*)`; the
reason it was written that way is gone, and a count is enough there.

**What went with it, knowingly:** the dead end made a point that had nothing to do with Oracle — that
a demo which shows only the parts that worked teaches the wrong lesson about how this kind of work goes.
The notebook no longer makes it. This entry is where it went.

**Rejected:** staying on Express Edition and calling `SDO_UTIL.TO_WKTGEOMETRY_J` instead. It is in the
package specification and it converted every row every time, but it is undocumented, it takes 45
seconds for the 258 countries where the native call takes 9, and it is not what anyone who looks the
function up would write.

**The real consequence:** on all three systems, WKT goes in and comes back out. For as long as Oracle
did not, that was a defect of one release — not a property of Oracle Spatial, not of the data, and not
of the port.

## PhotoService

### The application that generates the data

**The sibling:** `docker/photoservice-app.ps1` runs in a PowerShell container and is the shop itself —
it invents customers and orders, pays and ships them, and writes into PostgreSQL, MongoDB and Kafka. It
dot-sources `lib/` out of the repository, mounted into the container.

**Python:** the file came over verbatim with `docker/` and could never have run here — this repository
has no PowerShell `lib/` to dot-source.

**Decision: ported to `docker/photoservice-app.py`.** It is not decoration. Without it, `customer`,
`order_header` and `order_detail` are empty, and the entire second half of scenario 4 — transferring
only what is new while the source keeps writing — has nothing to transfer, and scenario 6 has no events
to read. It runs on a stock `python:3.13-slim` image, mounts the same `lib/` the notebook imports, and
installs its drivers when the container starts, which keeps the repository free of a Dockerfile.

Four things changed on the way over:

- **`Remove-MdbCollection` was one inline line at first.** pymongo drops a collection in one call, so
  that was the line — rather than a `remove_mdb_collection` in `lib/` with one caller.
  `remove_kfk_topic` next to it was a function from the start, because emptying a topic is an admin
  client, a delete and a wait. The collection drop has since become a function too — see *A
  collection to drop has to be named*.
- **`$PSDefaultParameterValues` has no counterpart.** Every call in the Python app passes
  `enable_exception=True` itself.
- **`commit=False` where the sibling uses `-Transaction`.** The order header and its details are one
  unit of work in both versions; see *A transaction has no object to pass around*.
- **The prices had to be converted.** See *A NUMERIC does not fit in a BSON document*.

**Rejected:** leaving it as PowerShell and copying the sibling's `lib/*-Pg*.ps1` and `*-Mdb*.ps1` into
this repository, which would have been quickest and would have put PowerShell back into a repository
that deliberately has none. **Also rejected:** dropping the application and seeding a fixed set of
customers and orders in `05_sample_data_setup.py`, which turns "transfer what changed while you were
reading" into a story the audience has to take on trust.

### Binary data needed no code at all

The one data shape the port had not touched, and the expectation was that it would be the expensive
one. It was not.

**The sibling:** `Get-Content -AsByteStream -Raw` produces a `[byte[]]`, and Npgsql binds it to a
`bytea`.

**Python:** `Path.read_bytes()` produces `bytes`, and psycopg binds it to a `bytea`. Reading it back
gives `bytes` again — not a `memoryview`, which was the thing worth checking.

**Measured against the running containers**, driving the real `lib/` functions:

- All 24 photos into the `bytea` column through `invoke_pg_query` with a parameter value: **2.9 s**,
  largest file 4,045,546 bytes. Every one **byte for byte identical** to the file on disk.
- Streamed from PostgreSQL into SQL Server `VARBINARY(MAX)` with `get_pg_data_reader` and
  `write_sql_table`: **2.3 s**, and every column of every row matched the source.
- `uuid.UUID` reaches a `UNIQUEIDENTIFIER` through pyodbc unchanged, and a `TIMESTAMP(3)` reaches a
  `DATETIME2` unchanged.

**Decision:** nothing was added to `lib/`. No converter, no `setinputsizes`, no branch — which is worth
saying out loud, because the Oracle `TIMESTAMP` and `CLOB` entries above are exactly the cases where a
type *did* need declaring. The only thing the notebook changes is `batch_size`, down from 1000 to 5:
`fast_executemany` sizes its bind buffer from the longest value in the batch, so a thousand
four-megabyte rows would multiply out into gigabytes of buffer for twenty-four rows' worth of data.

**A check that failed for the wrong reason**, worth recording next to the ones that pass for the wrong
reason: the first run reported the milliseconds as lost — source `…14.006533`, target `…14.007000`. The
comparison was against the original Python `datetime`, truncated to milliseconds. But PostgreSQL
**rounds** a `TIMESTAMP(3)`, it does not truncate. Comparing the two *databases* instead of the database
against Python showed the value arriving unchanged.

### The first `_` helper that is used outside its own file

**The sibling:** `Get-SqlDataReader`, `Get-OraDataReader` and `Get-PgDataReader` all take
`-ParameterValues`, and each one builds its parameters with the same few lines the `Invoke-*Query`
functions use.

**Python:** the three reader functions were written without it, because no demo passed parameters to a
reader. **The PhotoService scenario passes them in six cells** — "everything after the id the target
already has" is the entire incremental-transfer technique, and the id is a parameter.

**Decision:** each reader imports `_prepare_query_and_params` from its own `invoke_*_query` module.
`lib/` already carries three copies of that regex; three more would have made six.

This bends the rule in `AGENTS.md` that a `_` helper lives in the same file as its caller, and it is the
only place that happens. It is defensible on the terms the rule exists for: the modules are flat files on
`sys.path`, so the import is one readable line, and on a slide
`from invoke_pg_query import _prepare_query_and_params` says something true and useful.

**Rejected:** copying the helper three times; and promoting it to a `lib/_parameters.py` shared module,
which would have been the tidy answer in a package and is exactly the kind of indirection this
repository does not want.

**Caught by:** stepping through the notebook. `get_pg_data_reader() got an unexpected keyword argument
'parameter_values'` — static checks were green, because a wrong keyword argument is only an error when
the call runs.

### A NUMERIC does not fit in a BSON document

**The sibling:** Npgsql hands back a `[decimal]`, and Mdbc converts it while building the document.
Nothing in `photoservice-app.ps1` mentions types.

**Python:** psycopg maps `NUMERIC` to `decimal.Decimal`, and **BSON cannot encode one**. pymongo raises
`InvalidDocument` rather than guessing, because the lossless BSON type is `Decimal128` and the lossy one
is a double, and it will not choose for you.

**Decision:** the application converts a photo price to `float` when it builds the order document, and
leaves it a `Decimal` everywhere it goes into a `NUMERIC` column. `Decimal128` would have put a BSON
type into a document the notebook then has to read back.

**Why it matters:** the driver that refuses to guess costs you one line, and the driver that guesses
costs you a day of looking for the missing digits.

## ProjectStatus

### A missing cell is a float

**The sibling:** `Import-Excel` hands back `$null` for an empty cell, and `$null` is what ADO.NET
wants for a `NULL`.

**Python:** pandas has no null. A missing value in a frame is `NaN`, which is a **float**, and binding
a float into a `VARCHAR` column is not what anybody meant. The `HR System Upgrade` row has no
`Milestone` and no `MilestoneDate`, so this is one of the eight rows.

**Decision:** the notebook's `import_projectstatus_row` converts as it builds the parameters:
`None if pd.isna(value) else value`. One line, in the open, where the audience can see why it is there.

**Already handled in `lib/`:** all three `write_*_table` functions do this. This entry exists because the
row-by-row path is written in the notebook rather than in `lib/`.

**Why it matters:** `$null` and `NaN` look like the same idea until one of them reaches a driver.

### The bulk load fails, but not in the same place

**The sibling:** `Write-SqlTable` never reaches the database. It fills a `DataTable` typed from the
target schema, and the fill throws: *"The string 'Late july 2026' was not recognized as a valid
DateTime."* A client-side type conversion, naming the value that caused it.

**Python:** `write_sql_table` binds with `fast_executemany`, which sizes its buffer from the target
column and hands the values to the driver. It fails with
`('String data, right truncation: length 158 buffer 100', 'HY000')` — the 79-character `Status`
against a `VARCHAR(50)`, both counted in UTF-16 bytes, and naming neither the column nor the row.

**Decision:** nothing changed. Both versions do the thing the demo is about — refuse the whole batch,
import nothing, and report one problem out of four — and they pick a *different* one of the four to
complain about, which is worth showing rather than smoothing over. The notebook says so.

### `-DataOnly` is a switch, `dropna` is a decision

**The sibling:** `Import-Excel -DataOnly` drops the blank rows on the way in.

**Python:** `pd.read_excel` returns them, three rows of `NaN`, because the managers left a gap between
the sections of the form. `dropna(how="all")` is the counterpart, and it is a line in the notebook
rather than a parameter.

**Consequence, and it is the useful half:** the sibling needs two guards in its import loop, one for
`Title -eq ""` and one for `NEW PROJECTS:`. After `dropna(how="all")` only the second guard is left.

## Kafka

### Why there is a Kafka scenario at all

Both repositories have one now, so this is a difference in *origin* rather than in content.

MinIO was dropped for two good reasons, and the cost was that the PhotoService demo lost its
*"Transfer data from logging (or kafka)"* section — the one that replays the application's own events
into a target instead of comparing two databases. Losing it was collateral damage from a decision made
about *object storage*, and the sibling's own section title says what the answer always was.

**Decision:** a `kfk` column in `lib/`, a Redpanda container, and `demo/06_eventstreaming.ipynb`.
Redpanda rather than Apache Kafka because it speaks the Kafka protocol — so every client call and every
word on the slide is Kafka — while being one container with no JVM, which matters next to the five
already there and an Oracle image that wants 3 GB.

**What stayed a port:** the events keep the shape of the sibling's logging events, and the replay loop
is a translation of the loop in `demo/04_photoservice.ps1`. Only the transport underneath changed, from
files in a bucket to messages on a topic.

**Rejected:** keeping MinIO, which would have restored the lost sections most cheaply but answers the
storage question rather than the streaming one. **Also rejected:** stopping at the `order_event` outbox
table, which needs no new infrastructure and is now the *opening* of the demo rather than the whole of
it — it makes the case for a log by running into the three problems a log solves.

### What the .NET client forced

Both sides wrap **librdkafka** — `confluent-kafka` here, `Confluent.Kafka` there — so the two demos
are near-identical in shape. Four things still came out differently, and all four are the wrapper
rather than the language:

- **Loading the driver is real work over there.** `pip install confluent-kafka` brings a wheel with
  the native library inside it. `Import-KfkLibrary` has to fetch *two* nuget packages and put the
  native one beside the managed assembly, pick a different build per platform, and cope with `lib/`
  being shared by Windows, WSL2 and the container at once.
- **The plain Linux `librdkafka.so` is unusable on Ubuntu.** It links `libsasl2.so.3` where Ubuntu
  ships `libsasl2.so.2`; the sibling takes the `centos8` build, which has everything linked in. The
  manylinux wheel here hides all of that.
- **There is no `producer.list_topics()`.** Metadata belongs to the admin client in .NET, so both
  sibling connect functions build a dependent admin client purely to prove the broker answers, where
  `connect_kfk_producer` just calls `list_topics`.
- **`read_kfk_topic` has an `as_type` and `Read-KfkTopic` does not.** Here the choice is DataFrame or
  dict; there `ConvertFrom-Json` already produces the `[PSCustomObject]` that is the canonical shape.
  Language, this one, not the wrapper.

**And two things the sender does differently.** `json.dumps(..., default=str)` renders a `datetime` and
a `UUID` as plain strings; PowerShell's `ConvertTo-Json` renders a `[datetime]` as an ISO string but
expands a `[guid]` into an *object* with `value` and `Guid` properties, which is why the sibling's
replay reads `.PaymentUuid.Guid`. Coming back, `json.loads` leaves a timestamp a string while
`ConvertFrom-Json` turns it into a `[datetime]` by itself. Same lesson on both sides — JSON has no date,
no decimal and no GUID, so the sender decides — reached by opposite routes.

### A topic has no end

**Every other read function in `lib/`** asks a question and gets an answer. `invoke_sql_query` returns
when the rows run out; even `read_mdb_collection`, which streams, streams something finite.

**`read_kfk_topic` cannot.** A topic is a log that the producer is still writing to, so "read it" has
no natural end and the function needs a stopping rule instead: `first` messages, or `timeout` seconds
with nothing new.

**Decision:** both, as explicit parameters, and the notebook says why rather than treating it as an
awkwardness. It is the clearest illustration in the repository of the difference between querying a
state and reading a history.

**And the related trap, which is worse:** `from_beginning` sets `auto.offset.reset`, which applies
**only to a consumer group with no committed offset**. Passing it to a group that has read before does
nothing whatsoever. There is deliberately no "start again" parameter, because Kafka has no such thing —
starting again means a new `group_id`. In a stepped-through notebook, where cells are re-run constantly,
this shows up as "the cell returned nothing the second time" rather than as an error.

### The topic is emptied at application start

**Both sides.** The applications truncate their tables at startup, and they empty the topic in the same
place.

**Evidence for why.** The application restarts its ids at 1 every time it starts, so a topic that
outlives the tables holds one `Added customer` with `id = 1` per application start. Measured after
three starts against one topic: 2060 messages, 76 `Added customer` events, **16 customer ids appearing
more than once**, and the replay dying on

```
Violation of PRIMARY KEY constraint 'customer_pk'.
Cannot insert duplicate key in object 'dbo.customer'. The duplicate key value is (1).
```

The incremental section was unreachable for the same reason: 2060 messages of backlog against a
measured production rate of **3.50 events/sec** means 60 messages per press only gains ground if the
press comes more often than every 17 seconds, which is not how a demo is read aloud.

**The distinction that matters.** *History across readers* — a new group id replays everything, offsets
are per group, reading is not taking — is what demo 6 teaches, and emptying the topic at application
start does not touch it. *History across application starts* is what broke the replay, and nothing in
either demo uses it.

**Decision:** `remove_kfk_topic` / `Remove-KfkTopic`, called next to the collection drop, so the reset
is complete rather than half done. Verified on both sides: the topic starts at offset 0 with exactly
one customer id 1, and a whole-topic replay lands 30 customers, 107 order headers and 1539 detail lines
with **0 differences on every column** against PostgreSQL.

### Timestamps are truncated to milliseconds before they are stored

**Both sides.** `datetime.now()` carries microseconds and .NET's `[datetime]::Now` carries hundreds of
nanoseconds. Every column that receives one is `TIMESTAMP(3)`, which keeps three digits and rounds.

**Evidence.** The value that went on the topic and the value that went into PostgreSQL were the same
object, but the column truncated it and the JSON did not:

```
created_at   topic=[2026-08-16T09:46:49.0523691]   PostgreSQL=[2026-08-16 09:46:49.052]
```

So a replay through demo 6 landed a different value in SQL Server than the direct transfer in demo 4
did — measured over 241 order headers: **241 of 241** `created_at` and **215 of 241** `updated_at`
differed, every one of them by less than a millisecond. The four non-timestamp columns agreed exactly.

**Decision:** hand over what the column can actually store. `get_local_timestamp()` here and
`Get-LocalTimestamp` in the sibling both truncate. Re-measured afterwards, with no tolerance: 0
differences on all six columns of `order_header`, with 81 payment and 55 shipment uuids and 81
non-NULL `updated_at` values actually compared.

**One thing deliberately not aligned:** the two topics still *render* the timestamp differently.
`write_kfk_topic` serialises with `default=str`, so Python writes `2026-08-16 12:12:43.199000` — a
space and six digits — while the .NET `ConvertTo-Json` writes `2026-08-16T12:05:20.955`. The values
denote the same millisecond and no consumer reads both topics, so this is rendering rather than
content.

## MongoDB

### A connection that is not a connection

**The sibling:** `Connect-MdbInstance` returns a `PSCustomObject` with three fields — `Client`,
`Database` and `Collection` — because the Mdbc module needs all three, and it takes a `-Collection`
parameter to fill the third.

**Python:** pymongo has the same three objects, and `Database` is the one everything else hangs off:
`connection["Users"]` is the collection.

**Decision:** return the `Database`. The write and read functions take the collection by name, which
keeps their call sites looking like the other four providers', and `-Collection` on the connect
function disappears because it has nothing left to do.

**Rejected:** a dict of the three handles, mirroring the sibling exactly. It would have made every
function start by unpacking it, for no gain. Also rejected: returning the `MongoClient`, which is the
closest thing to what the other four return, but then every call would need the database name as well
as the collection name.

**The cost, and it is real:** a `Database` has no `close()`. The client behind it does, so the notebook
and `06_test_connections.py` both end with `connection.client.close()`. That is the one place where
this decision leaks, and it is commented at both call sites.

### The connection that was never made

**The sibling:** `Connect-Mdbc` contacts the server, so a wrong password or a stopped container fails
inside `Connect-MdbInstance`, like every other connect function in the library.

**Python:** `MongoClient(...)` does not talk to the server at all. It resolves the topology lazily, on
the first operation.

**Evidence:** with no ping, `connect_mdb_instance` against port 27099 — where nothing listens — returned
a `Database` and printed `Returning database object`. `06_test_connections.py`, whose whole purpose is
to prove the databases are reachable, would have passed.

**Decision:** `connect_mdb_instance` runs `client[database].command("ping")` before returning. Verified
both ways: a dead port and a wrong password now both fail during the connect, exactly as the other four
do.

**Why it matters:** this is the only connect function in `lib/` where "it returned an object" does not
mean "it worked".

### Nothing to ask about the types

**The sibling:** builds the documents by hand — `_id = [int]$row.Id`, `CreationDate =
[datetime]$row.CreationDate` — because there is no schema to convert against.

**Python:** the same, and for once the port is *shorter* rather than different. The XML rows are
already dicts, so the `[PSCustomObject]@{ … }` block becomes a dict literal and nothing else changes.

**The interesting part is what is absent.** Each of the three table writers in `lib/` starts by asking
the target for its columns. That is where the converters come from for SQL Server, where the two
`TIMESTAMP` declarations come from for Oracle, and what `COPY` makes unnecessary for PostgreSQL. A
collection has no columns, so `write_mdb_collection` has nothing to ask and no converter table.

**Decision:** the conversion lives in the notebook, in the open, where the sibling also keeps it.

**Rejected:** accepting a DataFrame like the three table writers and inserting
`to_dict("records")`. It would move the typing into pandas dtypes and then need `NaN` turned back into
`None` and `Id` renamed to `_id` inside the function — more machinery to hide a thing worth showing.

**Verified:** all 12220 documents round-trip with their types. `_id` and the counters come back as
`int`, the dates as `datetime` — and BSON stores a date to millisecond precision, which is exactly
what these files carry.

### A collection to drop has to be named

**The sibling:** `Remove-MdbCollection` takes `-Collection`, and it is **optional**. Without it the
function falls back to `$Connection.Collection`, because `Connect-MdbInstance` returns a
`PSCustomObject` that carries a client, a database *and* a collection — the Mdbc module needs all three.

**Python:** `connect_mdb_instance` returns a plain pymongo `Database`, for the reasons in *A connection
that is not a connection*. A `Database` has no default collection, so there is nothing to fall back to
and `collection` is required.

**Decision:** required, and no `collection=None` branch. The parameter that would make it optional does
not exist on this side of the port; inventing a "current collection" to hold on the connection object
would have been building the sibling's `PSCustomObject` back for one function's benefit.

**Why it became a function at all.** It is one pymongo call, and for a long time
`docker/photoservice-app.py` simply made that call inline — recorded in `lib/README.md` as an omission
nobody had decided. What settles it is the line it sits next to: `remove_kfk_topic` is the same idea for
a topic and is thirty lines, because a topic needs an admin client, a delete and a wait for the broker.
Having one of the pair inline and one from `lib/` made the two look like different kinds of operation.
They are the same operation, and **the difference between them is length rather than principle** — which
is only visible when both are called the same way.

**Verified:** a collection with seven documents is gone from `list_collection_names()` afterwards, and
dropping a collection that never existed is quiet rather than an error — the same as the sibling.

## MinIO

### Not ported, and not pending either

**The sibling:** has `Connect-MioInstance` and four file functions. They hand-roll AWS request signing
as script methods on a `PSCustomObject`, with no SDK involved. It is **Signature Version 2**, not
SigV4 — HMAC-SHA1 over `verb \n content-md5 \n content-type \n date \n /bucket/key`, base64, into an
`Authorization: AWS <key>:<signature>` header. That matters for the paragraph below: SigV2 is four
lines, while SigV4 would be a canonical request plus four chained HMAC-SHA256 rounds.

**Decision: this is out of scope, not on the to-do list.** Two independent reasons, and either would
have been enough:

- **MinIO changed its licence.** Building a teaching repository on it is no longer something to
  recommend to an audience.
- **It is not what this repository is about.** Every other provider here answers the same question —
  how do rows get into and out of a database, and what has to happen to their types on the way. MinIO
  answers a different one: how does a *file* get uploaded and downloaded.

**What that costs, and it is worth being honest about it:** the sibling's hand-rolled signing is the
most interesting code in either repository, precisely because nothing hides it. Porting it would have
meant either signing requests by hand in Python or reaching for `boto3` or `minio`, which would have
been the first time a library hid the protocol being demonstrated — the same category of decision as
"no SQLAlchemy". It is not enough to keep a deprecated dependency for.

The sibling keeps its five `lib/*-Mio*.ps1` files with a worked example in its `lib/README.md`; only
the container and the call sites went. So the code stays readable over there, and this side has no
counterpart.

**Consequences here:**

- There is no `mio` column in the function grid, **by decision**. Nobody should read it as a gap.
- The `minio` service, its init script, its two policy files and its `.env` block are deleted, and
  nothing in the user-facing documentation mentions MinIO.
- `05_sample_data_setup.py` downloads the StackExchange files and stops there. The sibling's upload
  block has no counterpart and will not get one.
- **Two sections of the PhotoService demo went with it.** *Transfer data from logging (or kafka)*
  replayed the application's logging events out of MinIO into SQL Server, and *Bonus: Import Logging
  from files on MinIO* loaded the same archives into a `logging` table. The first has since come back
  with Kafka underneath it — see the Kafka section. The second is not coming back; it is a file-import
  demo and demo 2 already is one.

## Excel

### Writing a report

**The sibling:** one `Export-Excel` call takes the data, the layout, the table style and the chart
through `-ExcelChartDefinition`.

**Python:** `DataFrame.to_excel` writes the data, and the charts are built as openpyxl objects —
`PieChart`, `BarChart`, `Reference` — inside the same `ExcelWriter` block. Sizes are centimetres rather
than pixels.

**Decision:** keep it in the notebook rather than in a `lib/` function, exactly as the sibling does.

### A directory is not a file pattern

**The sibling:** the demo calls `Import-XlsTimesheet -Path ..\data\timesheets\Department*.xlsx`. The
parameter is a *file pattern*.

**Python:** the port turned that into a directory and globbed `*.xlsx` inside it. That reads better
until you notice that the last section of the same notebook writes `Report.xlsx` into exactly that
directory.

**Evidence:** `demo/01_timesheets.ipynb` failed on every second run with `KeyError: 'date'` — the
importer was trying to read the report it had produced itself.

**Decision:** `import_xls_timesheet` takes a pattern again, like the sibling.

**Why it matters:** this is a divergence that was not a decision. Nobody chose to change the meaning of
the parameter; it happened while translating, and it produced a bug the sibling cannot have. When a
parameter changes shape in the port, that is worth a second look.

### Reading a block back

**Python only.** Two result blocks of different length share one worksheet. Reading a column range
without `nrows` also reads the empty rows beside the longer block.

**Evidence:** 22 phantom `NaN` rows, and `ProjectMinutesWorked` silently changed from `int64` to
`float64` because of them.

**Decision:** pass `nrows`. The failure is quiet and produces a plausible-looking frame, which is the
dangerous kind.

---

## Drivers and environment

### Getting a driver

**The sibling:** `Import-OraLibrary`, `Import-PgLibrary` and `Import-KfkLibrary` download the drivers
from nuget.org into `lib/` on first use. The DLLs are gitignored and must never be committed.

**Python:** `pip install` in `03_python_setup.sh`. Those cells of the function grid disappear entirely.

**Measured, and the expectation held.** `oracledb` runs in **thin mode** by default and speaks the
Oracle network protocol itself. It connected to `127.0.0.1/XEPDB1` and reported
`Oracle Database 21c Express Edition Release 21.0.0.0.0` with **no Oracle Instant Client installed
anywhere**, on Windows or in WSL2. Since the lab moved to Oracle 26ai it connects to
`127.0.0.1/FREEPDB1` the same way, and `verify/` passes from Windows with nothing else installed.

**Decision:** `pip install oracledb` and nothing else. What it replaces is a DLL download, as for
PostgreSQL: the sibling installs no Oracle client either, because `Import-OraLibrary` downloads
`Oracle.ManagedDataAccess.Core`, a managed driver, and its setup installs nothing else for Oracle.

**Since 2026-12-06 the sibling pins its drivers, and Python does not.** Each `Import-*Library` names
the version it downloads, because the function takes its DLL from a folder named after a target
framework, and that folder can go with a new major: Microsoft.Extensions.Logging.Abstractions 11 has
no `lib/net9.0` since 2026-11-10, and Npgsql 11 has nothing but `lib/net10.0` since 2026-11-20. From
2026-11-10 on, the setup of a fresh clone of the sibling printed a warning and went on without the
PostgreSQL driver, while every machine that already had the DLLs worked on. pip cannot fail that way: it picks the wheel that fits the interpreter
and skips a release whose `Requires-Python` rules the interpreter out. So `requirements.txt` stays
unpinned, as decided under *The half of the setup nothing checked*, and `VERSIONS.md` records which
versions were tested instead.

### Where the runtime lives

**The sibling:** `Install-Module -Scope AllUsers` puts the modules in
`/usr/local/share/powershell/Modules`, readable by every account — which is also why the PhotoService
container can mount that path.

**Python:** the interpreter is per-user by default. pyenv installs into `$HOME/.pyenv`.

**Evidence:** three things had to be discovered on a clean Ubuntu 24.04 WSL2 —

- `/root` is `drwx------`, so an interpreter installed as root is invisible to the demo user. The setup
  steps that need Python must not run `--user root`.
- `~/.bashrc` starts with `[ -z "$PS1" ] && return`, so a script started non-interactively never sees
  anything appended to it. The pyenv initialisation lives in `~/.profile`, and the steps are started
  with `bash -lc`.
- Ubuntu 24.04 marks the system interpreter `EXTERNALLY-MANAGED`, so a plain `pip install` into it is
  refused. pyenv sidesteps this; it is not only about the version.

**Consequence:** the PowerShell setup is machine-wide almost by accident, and the Python setup is
per-user almost by accident. Neither is a decision either project made deliberately.

---

## Infrastructure

### The port got faster, and that broke it

**Symptom:** `06_test_connections.py` failed with
`08001 ... error was encountered during handshakes before login`, about four seconds after
`docker compose up`.

**Cause:** not a defect in anything ported. The sibling's `05_sample_data_setup.ps1` spent minutes
downloading sample data, which always gave SQL Server enough time to finish starting. The Python `05`
writes three Excel files and finishes in about two seconds. The sibling never needed a readiness wait
because it accidentally always had one.

**Decision:** `04_docker_compose.sh` does not return until the demo databases exist.

**Rejected:** waiting for the init script's `SQL Server configuration complete.` message in the
container log. `docker logs` keeps the output of previous runs, so on a restarted container the message
matches **immediately** — the check passed in one second while the server was still starting. It would
have looked like a fix and silently reintroduced the race. The wait queries `sys.databases` instead.

**Rejected:** a `healthcheck` per service in the compose file with
`depends_on: condition: service_healthy`. It is the idiomatic answer and it would move the waits out of
the shell script — but the thing being waited for is not "the server answers", it is "the init script
has finished creating the last demo database". Expressing that as a healthcheck means the same query in
a less visible place, and the setup step would stop being able to explain itself.

### A wait that cannot say why it failed

**Cause:** the probes send stderr to `/dev/null`, and they have to. For most of the wait, "the user
does not exist yet" and "the database is not there yet" *are* the normal answers. But that leaves the
give-up path with one line and no diagnosis, and it keeps probing for the full 5 or 15 minutes even
when the container has already exited — a container killed by its `mem_limit` is indistinguishable from
a slow one.

**Decision:** `wait_for` checks `docker compose ps --status running` on each round and stops early if
the container is gone, and the failure path prints `docker compose logs --tail 50` for that service.
The first argument is the **compose service name** rather than a display name, so the message names
exactly what you would type next.

**And the daemon itself is waited for.** `02_wsl2_setup.sh` starts docker, but `01_setup.ps1` runs
`wsl --shutdown` immediately afterwards, and `start_demo.ps1` runs after a reboot. In both cases the
daemon comes back only because systemd starts it, which is a race against `docker compose up` running
seconds after WSL2 boots. `04` runs `service docker start` and polls `docker info` first.

### The one password, in fifteen files

`Passw0rd!` appeared 22 times across 15 files in `docker/`, and `.env` feeds four container environment
variables. `sqlserver-init.sh` had it as a literal six times, in a container that already has
`MSSQL_SA_PASSWORD` in its environment, and `04_docker_compose.sh` had it three more times. Changing
`.env` would have broken the setup in places that look unrelated to it.

**Decision:** `sqlserver-init.sh` uses `$MSSQL_SA_PASSWORD`, and `04_docker_compose.sh` sources
`docker/.env` — which is valid shell as well as a Compose env file — for its probes.

**Not changed, deliberately:** the `CREATE USER` statements in `sqlserver-*.sql`, `oracle-*.sql`,
`postgres-*.sql` and `mongo-init.js`. Making those interpolate means an entrypoint that rewrites SQL
before running it, and the visible password is part of the teaching. `README.md` states which files
still hold the literal instead of implying there is one place. On 2026-12-06 `docker/` holds it 17
times in 14 files.

### The half of the setup nothing checked

`01_setup.ps1` shelled into WSL2 for every step, including `06_test_connections.py`. The notebooks run
on the **Windows** interpreter, whose packages came from a prose list in `README.md` that had to be
kept in sync by hand — and had drifted twice, for `pymongo` and for `confluent-kafka`. So the setup
could finish completely green while the machine that runs the demo had no driver at all.

**Decision:** `01_setup.ps1` runs `06_test_connections.py` a second time on Windows. The same script,
both sides.

**Consequence, and it was not free:** adding a dependency then meant editing two install lines in two
files and two languages, plus two prose lists. That is what produced `requirements.txt`:

- `requirements.txt` is the shared list.
- `requirements-windows.txt` is `-r requirements.txt` plus `notebook`. Two files rather than one,
  because nothing inside WSL2 ever opens a notebook. The `-r` include means the shared list physically
  cannot drift — which was the whole complaint.

**Rejected:** one file installed on both sides, which puts a notebook server inside WSL2 that nothing
runs. Also rejected: pinned versions and a virtual environment, which `README.md` deliberately does
without.

### Two loopbacks, and only one of them is the demo's

**Symptom:** `DPY-6005` / `WinError 10061` connecting to Oracle from Windows, while `06` had just
passed inside WSL2 and `wait_for oracle` had confirmed the demo user exists.

**Cause:** `127.0.0.1:1521` does not mean the same thing on the two sides of WSL2. Inside WSL2 it is
docker's published port. On Windows it is a `wslrelay` listener that Windows creates a moment after
docker binds the port inside the VM — and those moments are not the same for every port. Four of the
five forwards were up; 1521 was not yet. Verified afterwards with the containers still running: every
port had a relay listener, every one accepted a connection, and the Windows `06` passed with exit 0.

Ruled out on the way: no `.wslconfig`, no firewall rule for either port, no Hyper-V excluded-port range
covering 1433 or 1521, and no Windows process holding 1521.

**Decision:** `01_setup.ps1` waits until the four database ports and Redpanda accept a connection
*from Windows* before it runs `06` there. Same idea as the waits in `04`, one boundary further out.
Silent, and 0.1 s when the forwards are already up.

**Rejected:** retrying `06` a few times instead. It would have worked, but each attempt prints a full
traceback, so a genuinely broken driver would bury its own diagnosis under three copies of a stack. The
wait is silent until it gives up, and then it names the port rather than the database.

**Not established:** *why* one port lags the others. Do not invent a mechanism for it.

**Recorded here although it is not a Python difference at all:** it is the one place where the *shape*
of this repository — WSL2 for the infrastructure, Windows for the demos — produces a failure the
sibling produces identically, and the error names Oracle while meaning the network.

### Oracle 26ai Free instead of Express Edition 21c

**What it was:** both repositories ran `container-registry.oracle.com/database/express:21.3.0-xe`, a
release of August 2021 with no patch applied to it.

**Why it moved:** the Geodata scenario — see *The Oracle round trip that was not symmetrical, until
the image changed* — and what that investigation found on the way: one session converting the 258
countries to WKT used up to 1835 MB of process memory, in a container limited to 3 GB.

**Decision:** `container-registry.oracle.com/database/free:23.26.4.0` in both repositories, since
2026-12-05. The service name is `FREEPDB1` where it was `XEPDB1`, and nothing else about a connection
changes.

**Measured, in the layout the lab already had** — the volume at `/opt/oracle`, the same environment,
the same 3 GB limit, and the same two init scripts with only the service name changed:

| | |
| --- | --- |
| both init scripts on the first start | no `ORA-` line, and `stackexchange` gets its 18 tables |
| container start to `DATABASE IS READY TO USE!` | 70 s in the sibling's stack, 75 s in this one |
| the whole of `04_docker_compose.sh`, on the run that created the volume | 148 s there, 129 s here |
| the image | 6.72 GB, where Express Edition was 15.2 GB |
| `verify/` in both repositories | every fact passes, with no change to `lib/` on either side |

**The volume is called `oracle26ai`, and the name is load-bearing.** It is mounted at `/opt/oracle`,
which holds the software of the release next to the database — 3.5 GB of the 8.5 — and docker fills a
named volume from the image only while it is empty. Under the old name, a machine that already had the
lab would have started the 26ai image on a volume full of Express Edition. The new name gives every
machine a fresh volume and leaves the old one alone: about 11 GB that `README.md` says how to remove.
The next image gets a new name for the same reason.

**The tag is pinned**, like every other image in the compose file. `latest` named the same image on
the day of the move — the two digests are equal — and will not for long.

**What it made simpler:** `DROP TABLE IF EXISTS` exists from release 23 on. The two places in
`verify/` that asked `user_tables` first, or swallowed the exception in PL/SQL, are one statement now,
here and in the sibling.

**What it did not change**, each measured rather than assumed: Indonesia still needs
`separators=(",", ":")`, and a long bind parameter still needs its `CLOB` declaration — both entries
above carry the new numbers.

**Rejected:** mounting only `/opt/oracle/oradata`, which is the layout the image documents and would
make the volume independent of the release. It is a second change on top of the first, and the layout
the lab had is the one that was measured.

---

## The demos themselves

### Stepping through

**The sibling:** every demo script starts with a bare `break`, and is executed section by section with
F8 in VS Code.

**Python:** a notebook, executed cell by cell.

**Consequence, and it was decided twice.** A notebook *can* carry its outputs, and a `.ps1` cannot, so
for most of the port they were committed. That had a cost — they go stale, and an unrelated change to a
`print()` invalidates a cell's output.

**The outputs are cleared.** Three reasons: the two repositories are shown side by side and the sibling
has never had output to read, so committing it here made the halves unequal; the files are much
smaller, 560 KB down to 169 KB for the six; and every session starts from the same empty state. The
cost is what the old decision was buying — a GitHub reader sees code and narration but no results, and
has to run it. Output must never be written by hand.

### Progress and logging

**The sibling:** `Write-PSFMessage` from PSFramework, with `Write-Progress -Id 1` for long operations.
PSFramework gives three things at once: a level per message so `-Level Verbose` is hidden by default,
log files on disk, and an in-memory message log — which is how demo 02 runs
`Get-PSFMessage | Where-Object Message -like Finished*Milliseconds` afterwards to compare the timings
of three imports.

**Python:** `print()` with a level tag had none of the three. Every `[VERBOSE]` line was on screen
always, nothing was kept, and nothing could be queried. Measured on a clean install:
`06_test_connections.py` printed about a hundred lines where the sibling's printed nine.

**Decision: the stdlib `logging` module**, which happens to model all three. `logger.debug` for the
commentary, `logger.info` for bulk-load progress — the counterpart of `Write-Progress`, which the
audience does see — and `logger.error` for the failure path of the `enable_exception` contract.
`demo/configure_logging.py` is the counterpart of `Import-Module PSFramework`: console at INFO, file
at DEBUG, and a `MessageLog` handler whose records become a DataFrame. So the side-by-side is

```powershell
Get-PSFMessage | Where-Object Message -like Finished*Milliseconds | Select-Object -Last 3
```
```python
pd.DataFrame(messages.records).query("message.str.startswith('Finished')").tail(3)
```

and the message log lands in the shape this repository moves everything else around in.

**Rejected:** `loguru`, which has the nicer API but adds a dependency and hides the mechanism; and a
hand-rolled `VERBOSE = False` flag, which reinvents level filtering badly and gives neither the file
nor the query.

**Four things the port forced, none of them obvious:**

- **`logging.getLogger("lib." + __name__)`, not `getLogger(__name__)`.** There is no package here, so
  `__name__` is bare — `write_sql_table`, not `lib.write_sql_table` — and there is no common parent
  to configure. Without the prefix the only handle is the *root* logger, which also captures psycopg,
  pymongo and confluent-kafka logging their own internals into the same file.
- **`StreamHandler` writes to stderr by default, and Jupyter paints stderr on a red background.** Every
  progress line would look like an error on a projector. `configure_logging` passes `sys.stdout`.
- **`logging.basicConfig` does nothing when a handler already exists**, which in Jupyter it may. It
  fails by silently doing nothing, which reads as "logging is broken". The handlers are assigned
  explicitly instead.
- **Assigning `logger.handlers` rather than calling `addHandler`.** A notebook cell gets re-run, and
  `addHandler` would attach a second copy each time — every message twice, then three times.

**What it fixed on the way:** `import_sql_table` used to end with its own `Imported N rows in X
seconds` because there was no message log to query afterwards. There is one now.

### Non-ASCII output

**Python only.** `demo/import_xls_timesheet.py` prints `📄` and `↳`. That is fine in Jupyter, which is
UTF-8.

**Evidence:** the same code raised `UnicodeEncodeError: 'charmap' codec can't encode characters` when
run from a `cp1252` Windows console.

**Decision:** no emoji in `lib/`. The notebooks may use them, because they only ever run in Jupyter.
