"""Les tests ne doivent jamais écrire dans les vraies bases du conteneur.

Seuls les tests marqués « integration » gardent les adresses PG_DSN, MONGO_URI et HDFS_URL.
"""
import pytest

BASES = ("PG_DSN", "MONGO_URI", "HDFS_URL")


def pytest_configure(config):
    config.addinivalue_line("markers", "integration: test avec les vraies bases (PostgreSQL, MongoDB, HDFS)")


@pytest.fixture(autouse=True)
def _isoler_les_bases(request, monkeypatch):
    if request.node.get_closest_marker("integration"):
        return
    for variable in BASES:
        monkeypatch.delenv(variable, raising=False)
