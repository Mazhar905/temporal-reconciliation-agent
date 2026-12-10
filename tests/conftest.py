import pytest

from recon import db
from recon.generate import generate


@pytest.fixture(scope="session", autouse=True)
def recon_db(tmp_path_factory):
    path = str(tmp_path_factory.mktemp("data") / "recon.db")
    planted = generate(path, day="2026-12-01")
    db.DB_PATH = path
    return planted
