"""The testers' "distances to large objects": a distance to a river is measured from its
centre line. With DISTANCE_TO_EDGE=on it is measured from the river's edge (half its width
added), by its `width` tag or the default width of its kind. Off, the default, is today's.
"""

import pytest

from lib.edge_distance import default_widths
from tests.test_db_queries import CAFE, PHARMACY, found, leaf, node, run

SCHOOL = node(0, "school", leaf("amenity", "school"))
RIVER = node(1, "river", leaf("waterway", "river"))
ALONG = [{"source": 0, "target": 1, "type": "distance", "value": "50 m"}]


def test_db_off_measures_from_the_centre_line(db_client, monkeypatch):
    monkeypatch.delenv("DISTANCE_TO_EDGE", raising=False)
    assert found(run(db_client, [SCHOOL, RIVER], ALONG)) == {}


def test_db_on_measures_from_the_edge(db_client, monkeypatch):
    monkeypatch.setenv("DISTANCE_TO_EDGE", "on")
    monkeypatch.delenv("DISTANCE_EDGE_WIDTHS", raising=False)
    # 605: 80 m from a 100 m wide river (its tag); 606: 56 m from a river of the default 50 m
    assert found(run(db_client, [SCHOOL, RIVER], ALONG)) == {
        "school": {"node/605", "node/606"}, "river": {"way/705", "way/706"}}


def test_db_on_without_default_widths_uses_the_tag_only(db_client, monkeypatch):
    monkeypatch.setenv("DISTANCE_TO_EDGE", "on")
    monkeypatch.setenv("DISTANCE_EDGE_WIDTHS", "")
    assert found(run(db_client, [SCHOOL, RIVER], ALONG)) == {"school": {"node/605"}, "river": {"way/705"}}


def test_db_on_leaves_points_and_clusters_alone(db_client, monkeypatch):
    monkeypatch.setenv("DISTANCE_TO_EDGE", "on")
    edges = [{"source": 0, "target": 1, "type": "distance", "value": "200 m"}]
    assert found(run(db_client, [CAFE, PHARMACY], edges)) == {"cafe": {"node/101"}, "pharmacy": {"node/201"}}
    benches = node(1, "bench", leaf("amenity", "bench"), kind="cluster", minPoints=3, maxDistance="50 m")
    edges = [{"source": 0, "target": 1, "type": "distance", "value": "2 km"}]
    assert run(db_client, [SCHOOL, benches], edges).status_code == 200


def test_default_widths(monkeypatch):
    monkeypatch.delenv("DISTANCE_EDGE_WIDTHS", raising=False)
    assert default_widths() == {"river": 50.0, "canal": 20.0}
    monkeypatch.setenv("DISTANCE_EDGE_WIDTHS", "River=80, stream=3")
    assert default_widths() == {"river": 80.0, "stream": 3.0}
    monkeypatch.setenv("DISTANCE_EDGE_WIDTHS", "river")
    with pytest.raises(ValueError):
        default_widths()
