"""CAP-routes: `RELATION_MEMBERS=relation` leaves out a way that is a member of a matching relation.

A river is one relation and many ways, each with the same tags, so "rivers" finds both. With the setting
`relation`, the ways whose relation matches the same filters are left out and the relation stays; a way
whose relation does not match (another tag, outside the area) stays. Default `both`: all of them, as before.
The relation's members come from the loader's `planet_members` table.
"""

import json

import psycopg2
import pytest

from tests import pg_fixture
from tests.test_db_queries import BBOX, found, leaf, node, run

LINE = "LINESTRING(7.001 50.001, 7.004 50.001)"
ROWS = [
    # a river relation and its two ways, a third way that belongs to no relation
    ("relation", 9001, {"type": "waterway", "waterway": "river", "name": "Testfluss"}, "MULTILINESTRING((7.001 50.001, 7.004 50.001))"),
    ("way", 9101, {"waterway": "river"}, LINE),
    ("way", 9102, {"waterway": "river"}, "LINESTRING(7.004 50.001, 7.006 50.002)"),
    ("way", 9103, {"waterway": "river"}, "LINESTRING(7.010 50.005, 7.012 50.005)"),
    # a bus route whose member way is only a road: the way never matched, the relation matches
    ("relation", 9002, {"type": "route", "route": "bus", "ref": "7"}, "MULTILINESTRING((7.001 50.003, 7.004 50.003))"),
    ("way", 9104, {"highway": "residential"}, "LINESTRING(7.001 50.003, 7.004 50.003)"),
]
MEMBERS = [(9001, 1, "way", 9101), (9001, 2, "way", 9102), (9002, 1, "way", 9104)]

RIVER = [node(0, "river", leaf("waterway", "river"))]
ROAD = [node(0, "road", leaf("highway", "residential"))]


@pytest.fixture
def members(test_database, db_client, monkeypatch):
    if pg_fixture.loaded_db():
        pytest.skip("makes its own tables")
    connection = psycopg2.connect(
        dbname=test_database["name"], user=test_database["user"], password=test_database["password"],
        host=test_database["host"], port=test_database["port"], connect_timeout=10)
    with connection, connection.cursor() as cursor:
        cursor.execute("CREATE TABLE rm_planet AS SELECT * FROM planet WITH NO DATA")
        for kind, node_id, tags, wkt in ROWS:
            cursor.execute("INSERT INTO rm_planet VALUES (%s, %s, %s, ST_GeomFromText(%s, 4326))",
                           (node_id, kind, json.dumps(tags), wkt))
        cursor.execute("CREATE TABLE planet_members (relation_id bigint, seq int, member_type text,"
                       " member_id bigint, role text)")
        for relation_id, seq, member_type, member_id in MEMBERS:
            cursor.execute("INSERT INTO planet_members VALUES (%s, %s, %s, %s, '')",
                           (relation_id, seq, member_type, member_id))
    monkeypatch.setenv("TABLE_VIEW", "rm_planet")
    yield
    with connection, connection.cursor() as cursor:
        cursor.execute("DROP TABLE rm_planet, planet_members")
    connection.close()


def test_db_both_is_the_default(db_client, members, monkeypatch):
    monkeypatch.delenv("RELATION_MEMBERS", raising=False)
    assert found(run(db_client, RIVER))["river"] == {"relation/9001", "way/9101", "way/9102", "way/9103"}


def test_db_relation_leaves_out_the_members_of_a_matching_relation(db_client, members, monkeypatch):
    monkeypatch.setenv("RELATION_MEMBERS", "relation")
    assert found(run(db_client, RIVER))["river"] == {"relation/9001", "way/9103"}


def test_db_a_way_whose_relation_does_not_match_stays(db_client, members, monkeypatch):
    monkeypatch.setenv("RELATION_MEMBERS", "relation")
    assert found(run(db_client, ROAD))["road"] == {"way/9104"}
