"""Invented volumes for demos, so the tool can be shown without an AWS account."""

from datetime import datetime, timedelta

from toilbuster.scanner import UnattachedVolume


def sample_volumes(now: datetime) -> list[UnattachedVolume]:
    rows = [
        ("vol-0a1b2c3d4e5f60001", 500, "gp3", 212, "orders-db-restore-test", "data-platform"),
        ("vol-0a1b2c3d4e5f60002", 1000, "gp2", 96, "", ""),
        ("vol-0a1b2c3d4e5f60003", 100, "gp3", 41, "build-cache", "developer-tools"),
        ("vol-0a1b2c3d4e5f60004", 2000, "st1", 380, "log-archive-2025", ""),
        ("vol-0a1b2c3d4e5f60005", 8, "gp3", 9, "", "matt"),
    ]
    return [
        UnattachedVolume(
            volume_id=volume_id,
            region="us-east-1",
            size_gib=size,
            volume_type=volume_type,
            created_at=now - timedelta(days=age),
            name=name,
            owner=owner,
        )
        for volume_id, size, volume_type, age, name, owner in rows
    ]
