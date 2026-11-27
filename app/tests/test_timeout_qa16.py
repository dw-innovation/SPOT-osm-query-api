"""QA16: a query that runs out of time is a 504, not a 408.

A 408 says the client was too slow to send its request; some clients and proxies repeat such a
request at once, which runs the same slow query again. The answer also says what to do.
"""

from tests.test_db_queries import CAFE, PHARMACY, run


def test_db_a_timeout_is_a_504(db_client, monkeypatch):
    monkeypatch.setenv("TIMEOUT", "1")
    edges = [{"source": 0, "target": 1, "type": "distance", "value": "5 km"}]
    # the statement timeout is 1 ms; pg_sleep is not needed, the planning alone takes longer
    answer = run(db_client, [CAFE, PHARMACY], edges)
    body = answer.get_json()
    assert answer.status_code == 504, body
    assert body["errorType"] == "queryTimeout" and body["message"].startswith("queryTimeout: ")
