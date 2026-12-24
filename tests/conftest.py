from pathlib import Path

import pytest

from layerflow.engine import Engine, Workspace

ROOT = Path(__file__).parents[1]


@pytest.fixture
def engine(tmp_path):
    return Engine(Workspace.open(tmp_path / "資料ワークスペース"))


@pytest.fixture
def source(engine):
    def add(path="営業部/打ち合わせ.txt", text="最初の議事録"):
        target = engine.ws.bronze / path
        target.parent.mkdir(exist_ok=True, parents=True)
        if isinstance(text, bytes):
            target.write_bytes(text)
        else:
            target.write_text(text, encoding="utf-8")
        return target

    return add


@pytest.fixture
def register(engine):
    def approve(code, key="to_text"):
        file = engine.ws.plugins / "example.py"
        file.write_text(code, encoding="utf-8")
        scripts, issues = engine.db.scripts()
        assert not issues
        engine.db.approve(key, scripts[key].checksum, True)
        return file

    return approve
