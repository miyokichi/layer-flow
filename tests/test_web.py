from fastapi.testclient import TestClient

from layerflow.web import create_app


def test_local_only_cross_origin_and_api_guards(engine, source):
    source()
    with TestClient(create_app(engine, monitor=False), base_url="http://127.0.0.1") as client:
        assert client.get("/healthz").json()["name"] == "LayerFlow"
        assert client.get("/api/snapshot").status_code == 403
        assert client.get("/").status_code == 200
        assert "no-store" in client.get("/").headers["cache-control"]
        client.headers["X-LayerFlow"] = "1"
        assert (
            client.get("/api/snapshot", headers={"Origin": "https://other.invalid"}).status_code == 403
        )
        assert client.get("/api/snapshot", headers={"Host": "other.invalid"}).status_code == 400
        assert client.get("/api/snapshot", headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403
        assert client.get("/api/snapshot").status_code == 200
        assert (
            client.get(
                "/api/download", params={"layer": "silver", "path": "../plugins/file.py"}
            ).status_code
            == 400
        )
        assert client.post("/api/rules", json={"id": "test", "command": "invalid"}).status_code == 422
        assert client.post("/api/preview", json={"rule_id": "not_found"}).status_code == 404
        assert client.put("/api/settings", json={"interval": 1}).status_code == 422


def test_browser_routes(engine):
    with TestClient(
        create_app(engine, monitor=False), base_url="http://127.0.0.1", headers={"X-LayerFlow": "1"}
    ) as client:
        assert client.post("/api/folders", data={"path": "社内/研修"}).status_code == 200
        path = "社内/研修/研修資料.txt"
        info = {"data": {"path": path}, "files": {"file": ("sample.txt", "研修申し込み".encode())}}
        assert client.post("/api/bronze", **info).status_code == 200
        assert client.post("/api/bronze", **info).status_code == 409
        assert (
            client.post("/api/bronze", data={"path": "../outside.py"}, files=info["files"]).status_code
            == 400
        )
        assert (
            client.get("/api/download", params={"layer": "bronze", "path": path}).content
            == "研修申し込み".encode()
        )
        spec = {
            "name": "研修",
            "script_id": "normalize_text",
            "folder": "社内",
            "pattern": "*研修*",
            "destination": "整理",
            "extensions": ["txt"],
        }
        preview = client.post("/api/preview", json={"draft": spec}).json()
        assert preview["total"] == 1 and preview["items"][0]["source"] == path
        key = client.post("/api/rules", json=spec).json()["id"]
        job = client.post("/api/runs", json={"rule_id": key}).json()["id"]
        engine.thread.join(timeout=10)
        run = client.get("/api/runs/" + job).json()
        assert run["status"] == "success"
        assert client.get("/api/runs").json()[0]["id"] == job
        outputs = client.get("/api/snapshot").json()["silver"]
        result = outputs[0]["path"]
        assert client.get("/api/read", params={"path": result}).json()["text"] == "研修申し込み"
        assert client.get("/api/search", params={"query": "研修"}).json()[0]["path"] == result
        spec["name"] = "全社研修"
        assert client.put("/api/rules/" + key, json=spec).status_code == 200
        assert client.delete("/api/rules/" + key).status_code == 200
        assert (engine.ws.silver / result).is_file() and (engine.ws.bronze / path).is_file()
        assert "--allow-run" not in client.get("/api/mcp").text
        assert "--allow-run" in client.get("/api/mcp?allow_run=true").text
