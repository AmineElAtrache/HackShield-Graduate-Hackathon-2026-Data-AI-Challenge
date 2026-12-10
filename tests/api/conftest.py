import pytest

from src.vericlaim import api


@pytest.fixture(autouse=True)
def isolate_runtime(monkeypatch, tmp_path):
    monkeypatch.setattr(api, "DB_PATH", tmp_path / "claims.sqlite3")
    monkeypatch.setattr(api, "VAULT_ROOT", tmp_path / "vault")
