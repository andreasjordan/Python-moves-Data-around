"""Check the 258 features in countries.geojson and the large geometry used for the Oracle bind.
PostGIS converts all 258 with 0 invalid, and Oracle returns every coordinate as WKT.

The Oracle read-back was printed and not asserted for as long as the lab ran Express Edition 21c:
its SDO_UTIL.TO_WKTGEOMETRY failed with ORA-13199 for a different subset of the same rows in every
session. Oracle 26ai does not, so it is a fact like the others now. DIFFERENCES.md has the numbers
of both.

Needs SQL Server, PostgreSQL and Oracle running. Creates Verify_* tables and drops them again.

Takes about a minute: 258 geometries into Oracle one at a time, and Canada alone is 1.5 MB of JSON.
Pass --report-path to watch it while it runs.
"""

import argparse
import json
import re

from verify_common import add_repository_paths, complete_verify, fact, line, start_verify

root = add_repository_paths()

from connect_ora_instance import connect_ora_instance  # noqa: E402
from connect_pg_instance import connect_pg_instance  # noqa: E402
from connect_sql_instance import connect_sql_instance  # noqa: E402
from import_gpx_file import import_gpx_file  # noqa: E402
from invoke_ora_query import invoke_ora_query  # noqa: E402
from invoke_pg_query import invoke_pg_query  # noqa: E402
from invoke_sql_query import invoke_sql_query  # noqa: E402

parser = argparse.ArgumentParser()
parser.add_argument("--report-path")
args = parser.parse_args()

start_verify("Geodata", args.report_path)

sql_connection = connect_sql_instance(instance="127.0.0.1", database="Geodata",
                                      username="Geodata", password="Passw0rd!",
                                      enable_exception=True)
pg_connection = connect_pg_instance(instance="127.0.0.1", database="geodata",
                                    username="geodata", password="Passw0rd!",
                                    enable_exception=True)
ora_connection = connect_ora_instance(instance="127.0.0.1/FREEPDB1", username="geodata",
                                      password="Passw0rd!", enable_exception=True)

###############################################################################
# GPX into SQL Server, through WKT
###############################################################################

tracks = import_gpx_file(str(root / "data" / "geodata" / "radrouten-berlin" / "*.gpx"))
fact("the Berlin GPX files parse into tracks", len(tracks) > 0, f"{len(tracks)} rows")

# A track with an empty WKT would satisfy every count below without carrying any geometry
with_wkt = int((tracks["wkt"].str.len() > 20).sum())
fact("every parsed track carries a WKT string", with_wkt == len(tracks), f"{with_wkt} of {len(tracks)}")

invoke_sql_query(connection=sql_connection, query="DROP TABLE IF EXISTS dbo.Verify_berlin_tours",
                 enable_exception=True)
invoke_sql_query(connection=sql_connection, enable_exception=True, query=(
    "CREATE TABLE dbo.Verify_berlin_tours (type VARCHAR(10), name VARCHAR(250), geometry GEOMETRY)"))

try:
    for _, row in tracks.iterrows():
        invoke_sql_query(
            connection=sql_connection, enable_exception=True,
            query="INSERT INTO dbo.Verify_berlin_tours "
                  "VALUES (:type, :name, geometry::STGeomFromText(:wkt, 4326).MakeValid())",
            parameter_values={"type": row["type"], "name": row["name"], "wkt": row["wkt"]}
        )

    loaded = invoke_sql_query(
        connection=sql_connection, as_type="dict", enable_exception=True,
        query="SELECT name, geometry.STNumPoints() AS points FROM dbo.Verify_berlin_tours")
    fact("every track lands in SQL Server", len(loaded) == len(tracks),
         f"{len(loaded)} of {len(tracks)} rows")

    empty = [r for r in loaded if int(r["points"]) == 0]
    fact("no geometry landed empty", len(empty) == 0, f"{len(empty)} with 0 points")

    # Point counts against the source WKT, so that a geometry silently truncated on the way in is
    # caught. A row count would not notice it.
    source_points = {row["name"]: row["wkt"].count(",") + 1 for _, row in tracks.iterrows()}
    points_differ = sum(1 for r in loaded if int(r["points"]) != source_points[r["name"]])
    fact("point counts match the source WKT", points_differ == 0,
         f"{points_differ} of {len(loaded)} differ")
finally:
    invoke_sql_query(connection=sql_connection, query="DROP TABLE IF EXISTS dbo.Verify_berlin_tours",
                     enable_exception=True)

###############################################################################
# countries.geojson
###############################################################################

geojson_path = root / "data" / "geodata" / "countries.geojson"
geojson = json.loads(geojson_path.read_text(encoding="utf-8"))
fact("countries.geojson is a FeatureCollection",
     geojson.get("type") == "FeatureCollection", geojson.get("type"))

features = geojson["features"]
fact("countries.geojson holds 258 features, the whole world and not only the EU",
     len(features) == 258, f"{len(features)} features")

names = set()
incomplete = 0
canada_json = ""
for feature in features:
    name = feature["properties"].get("name")
    if name and name.strip():
        names.add(name.casefold())

    geometry = feature.get("geometry") or {}
    if (feature.get("type") != "Feature" or geometry.get("type") not in ("Polygon", "MultiPolygon")
            or not geometry.get("coordinates")):
        incomplete += 1

    # Keep the large Oracle bind in the demo even when the source file changes.
    if name == "Canada":
        canada_json = json.dumps(geometry, separators=(",", ":"))

fact("all 258 features have distinct names", len(names) == 258, f"{len(names)} distinct names")
fact("every feature has a polygon geometry with coordinates",
     incomplete == 0, f"{incomplete} incomplete features")
fact("Canada has a geometry larger than one million characters",
     len(canada_json) > 1_000_000, f"{len(canada_json)} characters")

###############################################################################
# PostGIS: 258 of 258, 0 invalid
###############################################################################

# separators=(",", ":") is not cosmetic, and the notebook passes it for the same reason.
# json.dumps defaults to ", " and ": ", which inflates a large coordinate array by about a
# third - and Oracle then rejects Indonesia with ORA-40441, a JSON syntax error raised inside
# SDO_UTIL.FROM_GEOJSON. Measured by leaving it out: 257 of 258 land and Indonesia does not.
# The compact form is what the sibling's ConvertTo-Json -Compress produces.

invoke_pg_query(connection=pg_connection, query="DROP TABLE IF EXISTS Verify_countries",
                enable_exception=True)
invoke_pg_query(connection=pg_connection, enable_exception=True, query=(
    "CREATE TABLE Verify_countries (name VARCHAR(50), iso CHAR(3), geometry GEOMETRY)"))

try:
    pg_failures = 0
    for feature in features:
        try:
            invoke_pg_query(
                connection=pg_connection, enable_exception=True,
                query="INSERT INTO Verify_countries VALUES (:name, :iso, "
                      "ST_MakeValid(ST_SetSRID(ST_GeomFromGeoJSON(:geometry), 4326)))",
                parameter_values={
                    "name": feature["properties"].get("name"),
                    "iso": feature["properties"].get("ISO3166-1-Alpha-3"),
                    "geometry": json.dumps(feature["geometry"], separators=(",", ":")),
                }
            )
        except Exception as e:
            pg_failures += 1
            line(f"      PostGIS refused [{feature['properties'].get('name')}]: {' '.join(str(e).split())}")

    fact("PostGIS converts 258 of 258", pg_failures == 0, f"{pg_failures} failed")

    pg_rows = invoke_pg_query(connection=pg_connection, as_type="single_value", enable_exception=True,
                              query="SELECT COUNT(*) FROM Verify_countries")
    fact("258 rows in PostGIS", pg_rows == 258, f"{pg_rows} rows")

    invalid = invoke_pg_query(connection=pg_connection, as_type="single_value", enable_exception=True,
                              query="SELECT COUNT(*) FROM Verify_countries WHERE NOT ST_IsValid(geometry)")
    fact("0 invalid geometries in PostGIS", invalid == 0, f"{invalid} invalid")

    # ST_IsValid is true for an empty geometry too, so without this the line above could pass over
    # 258 rows that hold nothing at all
    empty = invoke_pg_query(
        connection=pg_connection, as_type="single_value", enable_exception=True,
        query="SELECT COUNT(*) FROM Verify_countries WHERE ST_IsEmpty(geometry) OR ST_NPoints(geometry) = 0")
    fact("no PostGIS geometry is empty", empty == 0, f"{empty} empty")
finally:
    invoke_pg_query(connection=pg_connection, query="DROP TABLE IF EXISTS Verify_countries",
                    enable_exception=True)

###############################################################################
# Oracle: 258 of 258 on the way in, and the same coordinates on the way out
###############################################################################

invoke_ora_query(connection=ora_connection, query="DROP TABLE IF EXISTS Verify_countries",
                 enable_exception=True)
invoke_ora_query(connection=ora_connection, enable_exception=True, query=(
    "CREATE TABLE Verify_countries (name VARCHAR2(50), iso CHAR(3), geometry SDO_GEOMETRY)"))

try:
    line("      importing 258 geometries into Oracle, one at a time - this is the slow part")
    ora_failures = 0
    sent = {}
    for feature in features:
        name = feature["properties"].get("name")
        sent[name] = json.dumps(feature["geometry"], separators=(",", ":"))
        try:
            invoke_ora_query(
                connection=ora_connection, enable_exception=True,
                query="INSERT INTO Verify_countries VALUES (:name, :iso, SDO_UTIL.FROM_GEOJSON(:geometry))",
                parameter_values={
                    "name": name,
                    "iso": feature["properties"].get("ISO3166-1-Alpha-3"),
                    "geometry": sent[name],
                }
            )
        except Exception as e:
            ora_failures += 1
            line(f"      Oracle refused [{feature['properties'].get('name')}]: {' '.join(str(e).split())}")

    fact("Oracle accepts 258 of 258 on the way in", ora_failures == 0, f"{ora_failures} failed")

    ora_rows = invoke_ora_query(connection=ora_connection, as_type="single_value",
                                enable_exception=True,
                                query="SELECT COUNT(*) FROM Verify_countries")
    fact("258 rows in Oracle", ora_rows == 258, f"{ora_rows} rows")

    # The read-back in one statement for the whole table, the way the notebook does it
    ora_export = invoke_ora_query(
        connection=ora_connection, as_type="dict", enable_exception=True,
        query="SELECT name, SDO_UTIL.TO_WKTGEOMETRY(geometry) AS wkt FROM Verify_countries")
    with_wkt = [row for row in ora_export if row["WKT"]]
    fact("Oracle converts 258 of 258 back to WKT", len(with_wkt) == 258,
         f"{len(with_wkt)} of {len(ora_export)} rows carry a WKT")

    # A WKT that came back is not yet the geometry that went in. Every number of every row is
    # compared with the number that was sent - as a number, because the same coordinate is
    # 0.000092 in the WKT and 9.2e-05 in the JSON.
    number = re.compile(r"-?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?")
    numbers_sent = 0
    rows_differ = 0
    for row in with_wkt:
        source = [float(text) for text in number.findall(sent[row["NAME"]])]
        back = [float(text) for text in number.findall(row["WKT"])]
        numbers_sent += len(source)
        if source != back:
            rows_differ += 1

    fact("precondition - the rows that came back had coordinates to compare", numbers_sent > 0,
         f"{numbers_sent} numbers were sent for them")
    fact("every coordinate comes back from Oracle as the number that went in", rows_differ == 0,
         f"{rows_differ} of {len(with_wkt)} rows differ")
finally:
    invoke_ora_query(connection=ora_connection, query="DROP TABLE IF EXISTS Verify_countries",
                     enable_exception=True)

sql_connection.close()
pg_connection.close()
ora_connection.close()

complete_verify()
