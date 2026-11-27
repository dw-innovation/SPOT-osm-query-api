"""INF11: Flask 3 has no `before_first_request`; the connection pool is still opened once, before the
first request, and a failed start is tried again."""
import app as app_module


def test_the_pool_is_opened_once_before_the_first_request(monkeypatch):
    calls = []
    monkeypatch.setattr(app_module, "initialize_connection_pool", lambda config: calls.append(config))
    monkeypatch.setattr(app_module, "_pool_ready", False)
    client = app_module.app.test_client()
    client.get("/health")
    client.get("/health")
    assert len(calls) == 1


def test_a_failed_pool_start_is_tried_again_on_the_next_request(monkeypatch):
    attempts = []

    def flaky(config):
        attempts.append(1)
        if len(attempts) == 1:
            raise RuntimeError("database not up yet")

    monkeypatch.setattr(app_module, "initialize_connection_pool", flaky)
    monkeypatch.setattr(app_module, "_pool_ready", False)
    app_module.app.config["PROPAGATE_EXCEPTIONS"] = False
    client = app_module.app.test_client()
    client.get("/health")
    client.get("/health")
    assert len(attempts) == 2
