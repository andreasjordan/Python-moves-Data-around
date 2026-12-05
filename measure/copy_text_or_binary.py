"""Measures COPY into PostgreSQL in its text format against its binary format.

This is the script behind COPY-TEXT-OR-BINARY.md in the repository root. Read that page first: it says
what the two formats are and what the numbers below mean. Run this to get the numbers for your own
machine.

Text is the shipped write_pg_table. Binary is write_pg_table_binary below, which is the copy part of
that function with three lines changed - the three lines the page shows as a diff. It lives here and
not in lib/, because the repository decided against it.

This is not a verify script. It asserts nothing and it is not part of verify/invoke_verify.py: it
prints times, and a time is not a fact. What it does check is that both formats land the same
content, by printing an MD5 over all rows next to every time.

Needs SQL Server, Oracle and PostgreSQL running. It loads Users.xml into the shipped Users tables of
SQL Server and Oracle, as verify/02_stackexchange.py does, and truncates them at the end. It creates
Measure_* tables in PostgreSQL and drops them again. Takes about a minute.

Every timed variant runs five times, and the line to read is the median with the lowest and the highest
round behind it. One round of something that takes a third of a second says very little: with three
rounds, two runs of this script disagreed about whether binary was faster at all.

    python measure/copy_text_or_binary.py
"""

import statistics
import sys
import time
from datetime import datetime
from decimal import Decimal
from pathlib import Path

root = Path(__file__).resolve().parent.parent
sys.path.append(str(root / "lib"))

import pandas as pd  # noqa: E402
import psycopg  # noqa: E402
from connect_ora_instance import connect_ora_instance  # noqa: E402
from connect_pg_instance import connect_pg_instance  # noqa: E402
from connect_sql_instance import connect_sql_instance  # noqa: E402
from get_ora_data_reader import get_ora_data_reader  # noqa: E402
from get_sql_data_reader import get_sql_data_reader  # noqa: E402
from import_ora_table import import_ora_table  # noqa: E402
from import_sql_table import import_sql_table  # noqa: E402
from invoke_ora_query import invoke_ora_query  # noqa: E402
from invoke_pg_query import invoke_pg_query  # noqa: E402
from invoke_sql_query import invoke_sql_query  # noqa: E402
from write_pg_table import write_pg_table  # noqa: E402


def write_pg_table_binary(connection, table, data=None, data_reader=None, declare_types=True):
    """The copy part of write_pg_table, in the binary format.

    None of this follows the lib/ function contract - no enable_exception, no logging, no progress.
    It is the shipped function with everything taken out that is not about the format, so that the
    difference is easy to see. The three lines that differ are marked.
    """
    cursor = connection.cursor()
    try:
        cursor.execute(f"SELECT * FROM {table} WHERE 1=0")
        columns = [column.name for column in cursor.description]
        types = [column.type_code for column in cursor.description]                         # binary

        cursor.execute(f"TRUNCATE TABLE {table}")

        copy_sql = f"COPY {table} ({', '.join(columns)}) FROM STDIN (FORMAT BINARY)"         # binary

        if data is not None:
            position_of = {str(column).lower(): index for index, column in enumerate(data.columns)}
            positions = [position_of.get(column.lower()) for column in columns]

            with cursor.copy(copy_sql) as copy:
                if declare_types:
                    copy.set_types(types)                                                   # binary
                for row in data.itertuples(index=False, name=None):
                    copy.write_row(tuple(
                        None if position is None or pd.isna(row[position]) else row[position]
                        for position in positions
                    ))

        else:
            source_columns = [column[0] for column in data_reader.description]
            position_of = {name.lower(): index for index, name in enumerate(source_columns)}
            positions = [position_of.get(column.lower()) for column in columns]

            with cursor.copy(copy_sql) as copy:
                if declare_types:
                    copy.set_types(types)                                                   # binary
                while True:
                    rows = data_reader.fetchmany(1000)
                    if not rows:
                        break
                    for row in rows:
                        copy.write_row(tuple(
                            None if position is None else row[position]
                            for position in positions
                        ))

        connection.commit()

    finally:
        cursor.close()
        if data_reader is not None:
            data_reader.close()


ROUNDS = 5


def content_of(connection, table):
    """The number of rows, and an MD5 over every row as text in a fixed order: two runs that print
    the same hash landed the same content."""
    rows = invoke_pg_query(connection=connection, query=f"SELECT COUNT(*) FROM {table}",
                           as_type="single_value", enable_exception=True)
    digest = invoke_pg_query(connection=connection,
                             query=f"SELECT md5(string_agg(t::text, '|' ORDER BY id)) FROM {table} t",
                             as_type="single_value", enable_exception=True)
    return f"{rows:>6} rows  md5 {digest}"


def compare(variants, connection, check):
    """Runs every variant ROUNDS times, taking turns, and prints the median of each at the end.

    variants maps a label to a function without arguments. check is called after the clock has
    stopped and returns what landed, as text.
    """
    times = {label: [] for label in variants}

    for round_number in range(1, ROUNDS + 1):
        for label, action in variants.items():
            started = time.perf_counter()
            try:
                action()
                milliseconds = (time.perf_counter() - started) * 1000
                times[label].append(milliseconds)
                print(f"round {round_number}  {label:<32} {milliseconds:7.0f} ms  {check()}", flush=True)
            except Exception as e:
                # A failed COPY leaves the transaction aborted, and the next variant should not
                # inherit that
                connection.rollback()
                print(f"round {round_number}  {label:<32} FAILED: {str(e).splitlines()[0]}", flush=True)

    for label, values in times.items():
        if values:
            print(f"median   {label:<32} {statistics.median(values):7.0f} ms  "
                  f"({min(values):.0f} to {max(values):.0f})", flush=True)


sql = connect_sql_instance(instance="127.0.0.1", database="StackExchange", username="StackExchange",
                           password="Passw0rd!", enable_exception=True)
ora = connect_ora_instance(instance="127.0.0.1/FREEPDB1", username="stackexchange", password="Passw0rd!",
                           enable_exception=True)
pg = connect_pg_instance(instance="127.0.0.1", database="stackexchange", username="stackexchange",
                         password="Passw0rd!", enable_exception=True)

print(f"psycopg {psycopg.__version__}, pandas {pd.__version__}, Python {sys.version.split()[0]}")

try:
    users = str(root / "data" / "stackexchange" / "Users.xml")
    import_sql_table(connection=sql, path=users, table="dbo.Users", truncate_table=True, enable_exception=True)
    import_ora_table(connection=ora, path=users, table="Users", truncate_table=True, enable_exception=True)

    ###############################################################################
    # 1. Rows from SQL Server, which is what notebook 02 transfers
    ###############################################################################

    print()
    print("=== 1. dbo.Users on SQL Server into Import_Users, through a data reader ===")
    compare(connection=pg, check=lambda: content_of(pg, "Import_Users"), variants={
        "text, the shipped write_pg_table": lambda: write_pg_table(
            connection=pg, table="Import_Users", truncate_table=True, enable_exception=True,
            data_reader=get_sql_data_reader(connection=sql, table="dbo.Users", enable_exception=True)),
        "binary, types not declared": lambda: write_pg_table_binary(
            connection=pg, table="Import_Users", declare_types=False,
            data_reader=get_sql_data_reader(connection=sql, table="dbo.Users", enable_exception=True)),
        "binary, types declared": lambda: write_pg_table_binary(
            connection=pg, table="Import_Users",
            data_reader=get_sql_data_reader(connection=sql, table="dbo.Users", enable_exception=True)),
    })

    ###############################################################################
    # 2. The same rows from Oracle
    ###############################################################################

    print()
    print("=== 2. Users on Oracle into Import_Users, through a data reader ===")
    compare(connection=pg, check=lambda: content_of(pg, "Import_Users"), variants={
        "text, the shipped write_pg_table": lambda: write_pg_table(
            connection=pg, table="Import_Users", truncate_table=True, enable_exception=True,
            data_reader=get_ora_data_reader(connection=ora, table="Users", enable_exception=True)),
        "binary, types not declared": lambda: write_pg_table_binary(
            connection=pg, table="Import_Users", declare_types=False,
            data_reader=get_ora_data_reader(connection=ora, table="Users", enable_exception=True)),
        "binary, types declared": lambda: write_pg_table_binary(
            connection=pg, table="Import_Users",
            data_reader=get_ora_data_reader(connection=ora, table="Users", enable_exception=True)),
    })

    ###############################################################################
    # 3. One row in four shapes
    ###############################################################################

    # Text does not care what Python type a value has, because the server parses it. Binary does.
    # The second shape is what import_pg_table reads out of a file, and the fourth is a price that
    # arrives as a float.
    print()
    print("=== 3. One row in four shapes, into INT, VARCHAR, TIMESTAMP(3), NUMERIC(10,2) ===")
    invoke_pg_query(connection=pg, query="DROP TABLE IF EXISTS Measure_Shapes", enable_exception=True)
    invoke_pg_query(connection=pg, enable_exception=True,
                    query="CREATE TABLE Measure_Shapes (id INT NOT NULL, name VARCHAR(100) NULL, "
                          "ts TIMESTAMP(3) NULL, amount NUMERIC(10,2) NULL)")
    stamp = datetime(2026, 3, 4, 5, 6, 7, 89000)
    shapes = {
        "values of the type of each column": {"id": 1, "name": "typed", "ts": stamp, "amount": Decimal("12.34")},
        "only text, as from an XML file or a CSV": {"id": "1", "name": "text", "ts": "2026-03-04T05:06:07.089",
                                                    "amount": "12.34"},
        "what json.loads hands out": {"id": 1, "name": "json", "ts": "2026-03-04T05:06:07.089", "amount": 12.34},
        "a float for the NUMERIC, like a price": {"id": 1, "name": "float", "ts": stamp, "amount": 25.9},
    }
    for shape, row in shapes.items():
        # dtype=object, or pandas turns the values into its own types before COPY ever sees them
        frame = pd.DataFrame([row], dtype=object)
        for variant in ("text", "binary, types not declared", "binary, types declared"):
            try:
                if variant == "text":
                    write_pg_table(connection=pg, table="Measure_Shapes", data=frame, truncate_table=True,
                                   enable_exception=True)
                else:
                    write_pg_table_binary(connection=pg, table="Measure_Shapes", data=frame,
                                          declare_types=variant == "binary, types declared")
                landed = invoke_pg_query(
                    connection=pg, as_type="single_value", enable_exception=True,
                    query="SELECT id::text || ' | ' || name || ' | ' || ts::text || ' | ' || amount::text "
                          "FROM Measure_Shapes")
                print(f"{shape:<40} {variant:<27} landed: {landed}", flush=True)
            except Exception as e:
                pg.rollback()
                print(f"{shape:<40} {variant:<27} FAILED: {str(e).splitlines()[0]}", flush=True)

    ###############################################################################
    # 4. The photos of scenario 4, which is where binary should win
    ###############################################################################

    # In the text format a BYTEA value travels as hexadecimal text, twice the size of the bytes
    print()
    files = sorted((root / "data" / "photoservice").glob("*.jpg"))
    photos = pd.DataFrame({
        "id": list(range(1, len(files) + 1)),
        "name": [file.name for file in files],
        "image": [file.read_bytes() for file in files],
    })
    megabytes = sum(len(image) for image in photos["image"]) / 1024 / 1024
    print(f"=== 4. {len(photos)} photos, {megabytes:.1f} MB, into a BYTEA column ===")
    invoke_pg_query(connection=pg, query="DROP TABLE IF EXISTS Measure_Photos", enable_exception=True)
    invoke_pg_query(connection=pg, enable_exception=True,
                    query="CREATE TABLE Measure_Photos (id INT NOT NULL, name VARCHAR(50) NULL, image BYTEA NULL)")
    on_disk = dict(zip(photos["name"], photos["image"], strict=True))

    def photos_identical():
        # Compared byte for byte against the files
        stored = invoke_pg_query(connection=pg, query="SELECT name, image FROM Measure_Photos",
                                 as_type="dict", enable_exception=True)
        identical = sum(1 for row in stored if bytes(row["image"]) == on_disk.get(row["name"]))
        return f"{identical} of {len(photos)} photos identical to the file"

    compare(connection=pg, check=photos_identical, variants={
        "text, the shipped write_pg_table": lambda: write_pg_table(
            connection=pg, table="Measure_Photos", data=photos, truncate_table=True, enable_exception=True),
        "binary, types declared": lambda: write_pg_table_binary(
            connection=pg, table="Measure_Photos", data=photos),
    })

    ###############################################################################
    # 5. Which type psycopg sends when no type is declared
    ###############################################################################

    # Asked of the server rather than of the documentation: one value is copied into one column, and
    # the column either takes it or does not. This is where "an id of 1 does not fit an INT column"
    # on the page comes from - and the last line is the one case where a mismatch is not an error.
    print()
    print("=== 5. One value, no type declared: which column types accept it ===")
    probes = [
        ("the int 1", 1, ["SMALLINT", "INT", "BIGINT", "NUMERIC"]),
        ("the int 100000", 100000, ["SMALLINT", "INT", "BIGINT", "NUMERIC"]),
        ("the int 10**10", 10**10, ["SMALLINT", "INT", "BIGINT", "NUMERIC"]),
        ("the float 25.9", 25.9, ["REAL", "DOUBLE PRECISION", "NUMERIC(10,2)"]),
        ("Decimal('12.34')", Decimal("12.34"), ["NUMERIC(10,2)", "DOUBLE PRECISION"]),
        ("a datetime without a time zone", stamp, ["TIMESTAMP(3)", "TIMESTAMPTZ"]),
    ]
    cursor = pg.cursor()
    for label, value, column_types in probes:
        for column_type in column_types:
            cursor.execute("DROP TABLE IF EXISTS Measure_Probe")
            cursor.execute(f"CREATE TABLE Measure_Probe (v {column_type})")
            pg.commit()
            try:
                with cursor.copy("COPY Measure_Probe (v) FROM STDIN (FORMAT BINARY)") as copy:
                    copy.write_row((value,))
                pg.commit()
                cursor.execute("SELECT v::text FROM Measure_Probe")
                print(f"{label:<32} {column_type:<17} accepted, stored {cursor.fetchone()[0]}", flush=True)
            except Exception as e:
                pg.rollback()
                print(f"{label:<32} {column_type:<17} refused: {str(e).splitlines()[0]}", flush=True)
    cursor.close()

finally:
    pg.rollback()
    for table in ("Measure_Shapes", "Measure_Photos", "Measure_Probe"):
        invoke_pg_query(connection=pg, query=f"DROP TABLE IF EXISTS {table}")
    invoke_pg_query(connection=pg, query="TRUNCATE TABLE Import_Users")
    invoke_sql_query(connection=sql, query="TRUNCATE TABLE dbo.Users")
    invoke_ora_query(connection=ora, query="TRUNCATE TABLE Users")
    sql.close()
    ora.close()
    pg.close()
