from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from app import main


client = TestClient(main.app)
proxy = {"x-askrepo-proxy-token": "test-only"}
alice = {**proxy, "x-askrepo-user": "google:123"}
bob = {**proxy, "x-askrepo-user": "github:123"}


@patch.object(main, "proxy_token", "test-only")
def test_guest_cannot_mutate_or_access_private_data():
    for path in ("/ask", "/ask/stream", "/repos", "/workspace"):
        assert client.post(path, headers=proxy, json={}).status_code == 401
    assert client.get("/workspace", headers=proxy).status_code == 401
    assert client.get("/jobs/1", headers=proxy).status_code == 401
    assert client.delete("/repos/1", headers=proxy).status_code == 401
    assert client.get("/workspace", headers={"x-askrepo-user": "google:123"}).status_code == 401
    assert client.get("/workspace", headers={**proxy, "x-askrepo-user": "invalid"}).status_code == 401


@patch.object(main, "proxy_token", "")
def test_missing_proxy_secret_fails_closed():
    assert client.get("/workspace", headers=alice).status_code == 401


@patch.object(main, "proxy_token", "test-only")
@patch.object(main.psycopg, "connect")
def test_private_workspace_and_revision_guard(connect):
    conn = connect.return_value.__enter__.return_value
    rows = {}

    def execute(sql, args):
        result = MagicMock()
        if sql.startswith("SELECT revision"):
            assert "WHERE subject = %s" in sql
            result.fetchone.return_value = rows.get(args[0])
        elif sql.startswith("UPDATE"):
            assert "WHERE subject = %s AND revision = %s" in sql
            history, user, rev = args
            if rows.get(user, {}).get("revision", 0) == rev:
                rows[user] = {"revision": rev + 1, "history": history.obj}
                result.fetchone.return_value = (rev + 1,)
            else:
                result.fetchone.return_value = None
        return result

    conn.execute.side_effect = execute
    data = {"revision": 0, "history": {"5": {"activeId": "a", "chats": []}}}
    assert client.post("/workspace", headers=alice, json=data).json() == {"revision": 1}
    assert client.get("/workspace", headers=bob).json()["history"] == {}
    assert client.get("/workspace", headers=alice).json()["history"] == data["history"]
    assert client.post("/workspace", headers=alice, json=data).status_code == 409
    assert client.post("/workspace", headers=alice, json={"revision": 1, "history": {}}).status_code == 200
