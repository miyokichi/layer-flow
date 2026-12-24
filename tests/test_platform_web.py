"""REST endpoints share the same registry, permissions and single runner."""

from fastapi.testclient import TestClient

from layerflow.web import create_app


def client_for(engine, **kwargs):
    return TestClient(
        create_app(engine, monitor=False, **kwargs),
        base_url="http://localhost",
        headers={"X-LayerFlow": "1"},
    )


def test_registered_function_via_gui(engine):
    path = engine.ws.plugins / "example.py"
    path.write_text(
        """from layerflow import tool
@tool(name="乗算",schedulable=False)
def multiply(value:int, count:int=2):
    return value * count
""",
        encoding="utf-8",
    )
    data = {"tool_id": "multiply", "arguments": {"value": 9}}
    with client_for(engine) as client:
        info = client.get("/api/snapshot").json()
        assert "multiply" not in {s["id"] for s in info["scripts"]}
        item = next(t for t in info["tools"] if t["id"] == "multiply")
        assert not item["registered"]
        assert client.post("/api/tools/run", json=data).status_code == 404
        approval = {"registered": True, "checksum": item["checksum"]}
        assert client.post("/api/plugins/multiply", json=approval).is_success
        assert (
            client.post("/api/rules", json={"name": "無効", "script_id": "multiply"}).status_code == 409
        )
        assert client.post(
            "/api/tools/preview", json={**data, "arguments": {"value": True}}
        ).is_client_error
        preview = client.post("/api/tools/preview", json=data).json()
        assert preview["arguments"] == {"value": 9, "count": 2}
        run = client.post("/api/tools/run", json={**data, "revision": preview["revision"]})
        assert run.status_code == 202
        engine.thread.join(timeout=10)
        assert client.get("/api/runs/" + run.json()["id"]).json()["result"] == 18
        job = client.post("/api/jobs", json={**data, "name": "2倍"}).json()
        assert (
            client.post("/api/schedules", json={"job_id": job["id"], "frequency": "daily"}).status_code
            == 403
        )
        path.write_text(path.read_text("utf-8") + "\n", encoding="utf-8")
        assert client.get("/api/jobs").json()[0]["problem"]
        assert client.post("/api/jobs/" + job["id"] + "/run").is_client_error
        assert client.post("/api/plugins/multiply", json=approval).status_code == 409
    with client_for(engine, preview_host="preview.invalid") as client:
        assert client.post("/api/plugins/multiply", json=approval).status_code == 403


def test_worker_cancel_failure_and_recovery(engine, register):
    register(
        """from layerflow import tool
@tool(name="処理テスト")
def wait_for_it(fail:bool=False):
    import time
    if fail:
        raise ValueError("入力エラー")
    time.sleep(30)
""",
        key="wait_for_it",
    )
    data = {"tool_id": "wait_for_it"}
    with client_for(engine) as client:
        key = client.post("/api/tools/run", json=data).json()["id"]
        assert client.post("/api/tools/run", json=data).status_code == 409
        assert client.post("/api/runs", json={"rule_id": "texts"}).status_code == 409
        assert client.post("/api/runs/" + key + "/cancel").is_success
        engine.thread.join(timeout=10)
        assert engine.db.run(key)["status"] == "cancelled"
        key = client.post("/api/tools/run", json={**data, "arguments": {"fail": True}}).json()["id"]
        engine.thread.join(timeout=10)
        row = engine.db.run(key)
        assert row["failed"] == 1 and row["status"] == "failed" and "入力エラー" in row["message"]
        assert row["result"] is None
