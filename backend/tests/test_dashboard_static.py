import re
import pytest
from fastapi.testclient import TestClient
from app.config import ROOT
from app.database import Base, make_engine
from app.main import create_app


def test_production_dashboard_and_assets(tmp_path):
    if not (ROOT / "frontend/dist/index.html").exists():
        pytest.skip("Build the frontend to test production static assets")
    db = make_engine("sqlite:///" + (tmp_path / "test.db").as_posix())
    Base.metadata.create_all(db)
    with TestClient(create_app(db)) as client:
        page = client.get("/")
        assert page.status_code == 200
        asset = re.search(r'src="(/assets/[^"]+)"', page.text)
        assert asset and client.get(asset.group(1)).status_code == 200
        assert client.get("/api/v1/health").json()["status"] == "ok"
    db.dispose()
