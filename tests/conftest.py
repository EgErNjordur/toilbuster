from datetime import UTC, datetime, timedelta

import pytest

from toilbuster.report import Report, build_report
from toilbuster.scanner import UnattachedVolume

NOW = datetime(2026, 12, 21, 13, 0, tzinfo=UTC)  # a Monday


@pytest.fixture(autouse=True)
def fake_aws_credentials(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make it impossible for a test to reach a real AWS account."""
    for name in ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN"):
        monkeypatch.setenv(name, "testing")
    monkeypatch.setenv("AWS_DEFAULT_REGION", "us-east-1")
    monkeypatch.setenv("AWS_REGION", "us-east-1")
    monkeypatch.delenv("AWS_PROFILE", raising=False)


def make_volume(volume_id: str = "vol-aaa1", **overrides) -> UnattachedVolume:
    values = {
        "region": "us-east-1",
        "size_gib": 100,
        "volume_type": "gp3",
        "created_at": NOW - timedelta(days=30),
        "name": "build-cache",
        "owner": "developer-tools",
    }
    return UnattachedVolume(volume_id=volume_id, **(values | overrides))


@pytest.fixture
def report() -> Report:
    return build_report(
        [
            make_volume("vol-aaa1", size_gib=160),  # $12.80
            make_volume("vol-bbb2", size_gib=1000, volume_type="gp2", owner=""),  # $100.00
        ],
        now=NOW,
    )
