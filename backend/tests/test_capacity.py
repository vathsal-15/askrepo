from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient
from psycopg.rows import dict_row, tuple_row
from psycopg_pool import PoolTimeout

from app import db, main, rate_limit


def test_pool_resets_row_type_on_failure():
    pool = MagicMock()
    conn = pool.connection.return_value.__enter__.return_value
    with patch.object(db, "_pool", pool):
        try:
            with db.connection(row_factory=dict_row) as borrowed:
                assert borrowed.row_factory == dict_row
                raise ValueError("simulate failed query")
        except ValueError:
            pass
        assert conn.row_factory == tuple_row
        assert pool.connection.return_value.__exit__.call_args.args[0] is ValueError


def test_pool_exhaustion_signals_retry():
    with patch.object(main, "proxy_token", "fixture"), patch.object(db, "_pool") as pool:
        pool.connection.side_effect = PoolTimeout("busy")
        response = TestClient(main.app).get("/workspace", headers={
            "x-askrepo-proxy-token": "fixture", "x-askrepo-user": "google:1",
        })
        assert response.status_code == 503
        assert response.headers["retry-after"] == "3"


def test_signed_in_limit_is_stable_across_networks():
    with patch.object(rate_limit, "connection") as connect, patch.object(rate_limit.time, "time", return_value=61):
        conn = connect.return_value.__enter__.return_value

        def key(subject, ip):
            request = SimpleNamespace(client=None, state=SimpleNamespace(subject=subject, proxy_client=ip))
            rate_limit.limit(request, "questions", 30)
            return conn.execute.call_args.args[1][0]

        assert key("google:1", "192.0.2.1") == key("google:1", "192.0.2.2")
        assert key("google:1", "192.0.2.1") != key("google:2", "192.0.2.1")
