from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from app import main


client = TestClient(main.app)
proxy = {"x-askrepo-proxy-token": "test-only"}
alice = {**proxy, "x-askrepo-user": "google:123"}
bob = {**proxy, "x-askrepo-user": "github:123"}


@patch.object(main, "proxy_token", "test-only")
def test_guest_cannot_mutate_or_access_private_data():
    for path in ("/ask", "/ask/stream", "/repos", "/workspace", "/connect"):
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
        if sql.startswith("SELECT google_subject"):
            result.fetchone.return_value = None
        elif sql.startswith("SELECT revision"):
            assert "WHERE subject = %s" in sql
            row = rows.get(args[0])
            result.fetchone.return_value = (row["revision"], row["history"]) if row else None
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


def test_merge_keeps_pins_threads_and_conflicting_ids():
    from app.workspaces import merge_history

    chat = {"id": "a", "pins": ["pin"], "turns": ["first"]}
    other = {**chat, "turns": ["second"]}
    first = {"1": {"activeId": "a", "chats": [chat]}}
    second = {"1": {"activeId": "a", "chats": [chat, other]}, "2": {"chats": [chat]}}
    merged = merge_history(first, second)
    assert merged["1"]["activeId"] == "a"
    assert merged["2"] == second["2"]
    original, imported = merged["1"]["chats"]
    assert original == chat and imported["id"] != "a"
    assert imported["turns"] == ["second"] and imported["pins"] == ["pin"]


def test_connection_uses_new_revision_and_rejects_relink():
    from app.workspaces import connect_workspaces
    from fastapi import HTTPException
    import pytest

    conn = MagicMock()
    conn.execute.return_value.fetchall.return_value = [
        ("google:1", 2, {"1": {"chats": []}}), ("github:2", 5, {"2": {"chats": []}}),
    ]
    with patch("app.workspaces.resolve", side_effect=[("google:1", False), ("github:2", False)]):
        connect_workspaces(conn, "google:1", "github:2")
    subject, revision, history = conn.execute.call_args_list[1].args[1]
    assert subject == "google:1" and revision == 6 and set(history.obj) == {"1", "2"}
    conn.reset_mock()
    with patch("app.workspaces.resolve", side_effect=[("google:1", True), ("google:1", True)]):
        connect_workspaces(conn, "google:1", "github:2")
    conn.execute.assert_not_called()
    with patch("app.workspaces.resolve", side_effect=[("google:3", False), ("google:1", True)]):
        with pytest.raises(HTTPException) as error:
            connect_workspaces(conn, "google:3", "github:2")
        assert error.value.status_code == 409
    conn.execute.assert_not_called()


@patch.object(main, "proxy_token", "test-only")
@patch.object(main.psycopg, "connect")
@patch.dict(main.app.dependency_overrides, {main.limit_questions: lambda: None})
def test_repo_access_is_account_scoped(connect):
    conn = connect.return_value.__enter__.return_value
    conn.execute.return_value.fetchone.return_value = None
    conn.execute.return_value.fetchall.return_value = []
    assert client.get("/repos", headers=proxy).json() == []
    assert client.get("/repos/77/files", headers=proxy).status_code == 401
    assert client.get("/repos", headers=bob).json() == []
    assert client.get("/account/repos", headers=proxy).status_code == 401
    assert client.get("/account/repos", headers=bob).json() == []
    assert conn.execute.call_args.args[1] == ("github:123",)
    assert client.get("/jobs/55", headers=bob).status_code == 404
    assert conn.execute.call_args.args[1] == (55, "github:123")
    for path in ("/repos/77/files", "/repos/77/versions", "/search?repo_id=77&q=hello"):
        assert client.get(path, headers=bob).status_code == 404
        assert conn.execute.call_args.args[1] == ("github:123", 77)
    for path in ("/ask", "/ask/stream"):
        response = client.post(path, headers=bob, json={"repo_id": 77, "question": "What changed?"})
        assert response.status_code == 404
        assert conn.execute.call_args.args[1] == ("github:123", 77)
    assert client.delete("/repos/77", headers=bob).status_code == 204
    assert "DELETE FROM workspace_jobs" in conn.execute.call_args.args[0]
    assert conn.execute.call_args.args[1] == ("github:123", 77)
