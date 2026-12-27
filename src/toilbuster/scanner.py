"""Find EBS volumes that are not attached to any instance.

Read-only by design: the only AWS call here is DescribeVolumes.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

IGNORE_TAG = "toilbuster:ignore"


@dataclass(frozen=True)
class UnattachedVolume:
    volume_id: str
    region: str
    size_gib: int
    volume_type: str
    created_at: datetime
    name: str = ""
    owner: str = ""

    def age_days(self, now: datetime) -> int:
        """Days since the volume was created.

        EBS doesn't say when a volume was detached, so this is an upper bound on how
        long it has been idle, not the idle time itself.
        """
        return (now - self.created_at).days


def find_unattached_volumes(
    ec2_client: Any, region: str, *, now: datetime, min_age_days: int = 0
) -> list[UnattachedVolume]:
    """Return unattached volumes in one Region, oldest first."""
    # A paginator matters: one DescribeVolumes call can return only part of the list.
    pages = ec2_client.get_paginator("describe_volumes").paginate(
        Filters=[{"Name": "status", "Values": ["available"]}]
    )
    found = [
        volume
        for page in pages
        for volume in _parse(page["Volumes"], region)
        if volume.age_days(now) >= min_age_days
    ]
    return sorted(found, key=lambda volume: volume.created_at)


def _parse(raw_volumes: Iterable[dict[str, Any]], region: str) -> Iterable[UnattachedVolume]:
    for raw in raw_volumes:
        tags = {tag["Key"]: tag["Value"] for tag in raw.get("Tags", [])}
        if tags.get(IGNORE_TAG, "").lower() == "true":
            continue
        yield UnattachedVolume(
            volume_id=raw["VolumeId"],
            region=region,
            size_gib=raw["Size"],
            volume_type=raw["VolumeType"],
            created_at=raw["CreateTime"],
            name=tags.get("Name", ""),
            owner=tags.get("Owner", ""),
        )
