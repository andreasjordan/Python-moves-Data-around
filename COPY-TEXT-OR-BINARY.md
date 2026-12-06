# COPY into PostgreSQL: text or binary

PostgreSQL's `COPY` has two formats for the data that travels to the server, text and binary. psycopg
offers both, and so does Npgsql on the .NET side. **This repository and its
[PowerShell sibling](https://github.com/andreasjordan/PowerShell-moves-Data-around) both use text.**

This page shows the binary alternative next to the text one: the code in both languages, what was
measured, and why text stayed. It exists so that the choice is visible. If you load typed rows in
volume, binary is three lines away, and the page says what those three lines cost.

Both repositories carry the script that produced the numbers, so you can get them for your own
machine: `measure/copy_text_or_binary.py` here and `measure/copy_text_or_binary.ps1` in the sibling.

Everything here was measured on 2026-12-05 against the containers of the two repositories
(`postgis/postgis:18-3.6`), with psycopg 3.3.4 on Python 3.14.6 and Npgsql 10.0.3 on PowerShell 7.7.0.
The rows from Oracle came out of Oracle AI Database 26ai Free 23.26.4, through python-oracledb 4.0.2
and Oracle.ManagedDataAccess 23.26.401. That line of the table is from a later run than the other two,
made after the lab had moved to that release. Its two PowerShell cells are from 2026-12-06, after the
sibling had begun to fetch a CLOB with its row.
The numbers are indicative, not benchmarks.

## The short version

| | Python, text | Python, binary | PowerShell, text | PowerShell, binary |
| --- | --- | --- | --- | --- |
| 12220 rows from SQL Server | 270 ms (241 to 278) | 193 ms (176 to 290) | 5808 ms (4578 to 6792) | 3486 ms (2891 to 4040) |
| The same rows from Oracle | 626 ms (538 to 681) | 477 ms (451 to 547) | 5890 ms (4824 to 8407) | 3953 ms (3605 to 4121) |
| 24 photos, 43.5 MB, into a `BYTEA` column | 2402 ms (2058 to 2600) | 2249 ms (1913 to 2301) | 16683 ms (15313 to 17773) | 1639 ms (1447 to 2616) |

Each cell is the median of five rounds, with the lowest and the highest round in brackets.

- **In PowerShell binary is faster, and for binary data by far.** For the rows from SQL Server it
  takes 3.5 seconds against 5.8. Two later runs of the script gave 2.8 against 4.4 and 4.3 against
  5.7: between 1.4 and 2.3 seconds ahead every time, with ranges that overlapped in the two later runs.
  For the rows from Oracle it is the same picture: 4.0 seconds against 5.9 in the run shown, and 3.5
  against 4.9 in the next, where the ranges overlapped. Until 2026-12-06 the sibling's reader fetched
  every text of the long column in a round trip of its own. That transfer took 14 to 16 seconds in
  text then, and binary showed no gain to rely on: 15.9 seconds against 15.7, and 11.1 against 14.0.
  For the photos binary is ten times faster.
- **In Python the difference is small.** For the rows from SQL Server binary is ahead in the median, but
  the ranges overlap, and a second run of the script gave 251 ms against 292. Of two later runs one
  had text ahead, 287 ms against 321, and the other binary, 379 against 433. For the rows from Oracle
  binary was ahead in both runs that were made, by 150 and by 200 ms. For the photos there is no
  difference that stands out from the spread.
- **Binary needs the type of every target column**, and it needs every value to be of a type the
  driver can write as that column type. Text needs neither: the server parses each value.
- **A file cannot be loaded in binary without converting every value first.** What `import_pg_table`
  reads out of an XML file is text, and it hands that text straight to `COPY`.

Both repositories stay on text. The reasons are at the end.

## What the two formats are

**Text** is one line per row, with the values separated by tabs. PostgreSQL reads each value with the
input function of the column's type, which is the function that also reads a literal in an SQL
statement. So `'25.9'` becomes a `NUMERIC`, `'2026-03-04T05:06:07.089'` becomes a `TIMESTAMP`, and the
client does not need to know the type of any column.

**Binary** carries each value in the layout PostgreSQL uses internally for that type. The server does
not parse anything. It trusts that the bytes it gets are a value of the column's type, so the client
has to send exactly that type.

## The code in Python

This is the text format, as `lib/write_pg_table.py` uses it. The loop is shortened to its core:

```python
cursor.execute(f"SELECT * FROM {quoted_table} WHERE 1=0")
columns = [column.name for column in cursor.description]

copy_sql = f"COPY {quoted_table} ({quoted_columns}) FROM STDIN"

with cursor.copy(copy_sql) as copy:
    for row in rows:
        copy.write_row(row)
```

And this is all that changes for binary:

```diff
 cursor.execute(f"SELECT * FROM {quoted_table} WHERE 1=0")
 columns = [column.name for column in cursor.description]
+types = [column.type_code for column in cursor.description]

-copy_sql = f"COPY {quoted_table} ({quoted_columns}) FROM STDIN"
+copy_sql = f"COPY {quoted_table} ({quoted_columns}) FROM STDIN (FORMAT BINARY)"

 with cursor.copy(copy_sql) as copy:
+    copy.set_types(types)
     for row in rows:
         copy.write_row(row)
```

`set_types` is not optional in practice. The next section shows what happens without it.

## The code in PowerShell

Npgsql has two different writers for the two formats. This is the text one, as `Write-PgTable` in the
sibling uses it. A text writer takes a string, so every value is turned into the text format by hand:

```powershell
$writer = $Connection.BeginTextImport("COPY $Table ($($copyColumnNames -join ', ')) FROM STDIN")

foreach ($row in $Data) {
    $values = foreach ($columnName in $copyColumnNames) {
        $value = $row.$columnName
        if ($null -eq $value -or $value -is [DBNull]) {
            '\N'
        } elseif ($value -is [datetime]) {
            $value.ToString('o')
        } elseif ($value -is [byte[]]) {
            '\\x' + [System.Convert]::ToHexString($value)
        } else {
            "$value".Replace('\', '\\').Replace("`t", '\t').Replace("`n", '\n').Replace("`r", '\r')
        }
    }
    $writer.Write(($values -join "`t") + "`n")
}
$writer.Dispose()
```

The binary writer takes the value itself, and the type to write it as. `$types` holds one
`NpgsqlDbType` per column, read from `ProviderType` in the schema table of the target:

```powershell
$writer = $Connection.BeginBinaryImport("COPY $Table ($($copyColumnNames -join ', ')) FROM STDIN (FORMAT BINARY)")

foreach ($row in $Data) {
    $writer.StartRow()
    for ($index = 0; $index -lt $copyColumnNames.Count; $index++) {
        $value = $row.$($copyColumnNames[$index])
        if ($null -eq $value -or $value -is [DBNull]) {
            $writer.WriteNull()
        } else {
            $writer.Write($value, $types[$index])
        }
    }
}
$null = $writer.Complete()
$writer.Dispose()
```

In PowerShell the binary version is the shorter one, because the escaping is gone. In Python the text
version is the shorter one, because psycopg does the escaping itself.

`Complete()` is not optional. A binary writer that is disposed without it stores nothing, and says
nothing: one row written, no `Complete()`, zero rows in the table.

## What binary needs, and text does not

### The type of every column

Without `set_types`, psycopg derives the PostgreSQL type from the Python value. For an `int` that is
the smallest integer type that holds the value. The server was asked directly, by copying one value
into columns of different types:

| Python value | Accepted by | Refused by |
| --- | --- | --- |
| `1` | `SMALLINT` | `INT`, `BIGINT`, `NUMERIC` |
| `100000` | `INT` | `SMALLINT`, `BIGINT`, `NUMERIC` |
| `10**10` | `BIGINT` | `SMALLINT`, `INT`, `NUMERIC` |
| `25.9` | `DOUBLE PRECISION` | `REAL`, `NUMERIC(10,2)` |
| `Decimal("12.34")` | `NUMERIC(10,2)` | `DOUBLE PRECISION` |

So an `id` of 1 does not fit an `INT` column. In Python every run without `set_types` failed,
including the one where each value already had the Python type that matches its column. The error is
`insufficient data left in message` or `incorrect binary data format`, and neither names a column.

Npgsql derives the type from the .NET type of the value. That worked for the rows from SQL Server. It
failed for the same rows from Oracle, whose driver hands out the integer columns as `Int64`.

With the types declared, the transfers from SQL Server and from Oracle work in both languages, and
what lands is identical to what the text format lands, by MD5 over all 12220 rows.

### Values the driver can write as that type

Declaring the types is not enough when the values are not of a fitting type. One row was written in
four shapes into a table with an `INT`, a `VARCHAR`, a `TIMESTAMP(3)` and a `NUMERIC(10,2)`. Binary
means binary with the types declared:

| The row holds | Python, text | Python, binary | PowerShell, text | PowerShell, binary |
| --- | --- | --- | --- | --- |
| Values of the type of each column | lands | lands | lands | lands |
| Only text, as from an XML file or a CSV | lands | **fails** | lands | **fails** |
| What a JSON parser hands out | lands | **fails** | lands | lands |
| A float for the `NUMERIC`, like a price | lands as `25.90` | **fails** | lands as `25.90` | lands as `25.90` |

The messages of the failures:

- Python, only text: `'str' object cannot be interpreted as an integer`
- Python, from JSON: `unsupported operand type(s) for -: 'str' and 'datetime.datetime'`. `json.loads`
  leaves a timestamp as text. PowerShell's `ConvertFrom-Json` turns it into a `DateTime`, which is why
  that row lands there.
- Python, a float: `class NumericBinaryDumper cannot dump float`
- PowerShell, only text: `Writing values of 'System.String' is not supported for parameters having
  NpgsqlDbType 'Integer'`

The second row is the one that matters most here. `import_pg_table` reads a file, every value in an
XML file is text, and the function passes that text on unchanged. That is why it needs no converter
per column, unlike `import_sql_table`. In binary it would need one.

### One mismatch that is not an error

Every mismatch above ended in an error. One more case did not. In the same test without `set_types`,
a `datetime` without a time zone was accepted by a `TIMESTAMPTZ` column and stored as
`2026-03-04 05:06:07.089+00`. The two types have the same layout, so the server has nothing to object
to. The Npgsql documentation warns that binary `COPY` can
store wrong data silently when the types do not match, and this is what that looks like.

## Why the photos behave differently in the two languages

In the text format a `BYTEA` value travels as hexadecimal text, which is twice the size of the bytes.
That suggests binary should win clearly for the photos.

In Python it does not: a little over 2 seconds either way. In PowerShell text takes about 17 seconds
and binary under 2. The server and the format are the same in both cases, so the format is not what costs
the time. That points at the client, where the text is built: `Write-PgTable` creates the hexadecimal
string and the line around it in script code, for 43.5 MB of photos.

No demo takes that path. The PhotoService scenario loads its photos with an `UPDATE` and a parameter,
in both repositories.

## Why text stayed

- **The gain is small in Python.** The transfer that notebook 02 shows takes about 0.27 seconds in text
  and 0.19 in binary. In the sibling the same transfer saves about two seconds of six, which is real,
  and was weighed against the next three points.
- **The importers cannot follow.** `import_pg_table` and `Import-PgTable` hand text from a file to
  `COPY`. With `write_pg_table` in binary, the two functions that load the same database would use two
  formats, and one of them would need the type handling that text makes unnecessary.
- **Text forgives what binary refuses.** A price that arrives as a float, a timestamp that arrives as
  text: the server sorts that out in text. In binary each of them is an error in Python.
- **The failure messages are poor.** `insufficient data left in message` does not say which column, or
  that a type is the problem.

Binary is the better choice when the rows already hold values of the right types and the volume is
large enough for the difference to matter. In .NET that is the case sooner than in Python, and for
binary data much sooner. Then it is the few lines shown above. The lines are few; the condition in
front of them is the cost.

## How this was measured

- **The data.** `Users` of the `dba.meta` StackExchange dump, 12220 rows and 14 columns, among them
  two `TIMESTAMP(3)` columns and one long text column. And the 24 JPEG files of the PhotoService
  scenario, 43.5 MB together.
- **The transfers.** A reader on SQL Server or Oracle, streamed into the PostgreSQL table
  `Import_Users`. This is what notebook 02 and the sibling's demo 02 do.
- **The functions.** Text is the shipped `write_pg_table` and `Write-PgTable`. Binary is a copy of the
  copy part of the same function, with the lines changed that this page shows. The copy is in the
  script and not in `lib/`.
- **The check.** After every round the script prints an MD5 over all rows of the table, and compares
  the photos with the files byte for byte. Text and binary landed the same content every time.
- **The numbers.** Every variant runs five times, taking turns with the others, and the script prints
  the median with the lowest and the highest round. Times move from run to run by more than the
  difference between the formats in Python, which is why the page gives the range and not only one
  number. The PowerShell script switches the log file of PSFramework off, because it adds time that has
  nothing to do with `COPY`.

To run it yourself, start the containers of the repository and then:

```
python measure/copy_text_or_binary.py          # here, about a minute
.\measure\copy_text_or_binary.ps1              # in the sibling, about four minutes
```

Both load `Users.xml` into the `Users` tables of SQL Server and Oracle first and empty them again at
the end. They create `Measure_*` tables in PostgreSQL and drop them.
