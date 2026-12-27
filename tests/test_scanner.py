from datetime import UTC, datetime, timedelta

import boto3
import pytest
from botocore.stub import Stubber
from moto import mock_aws

from toilbuster.scanner import find_unattached_volumes

ZONE = "us-east-1a"


@pytest.fixture
def ec2():
    with mock_aws():
        yield boto3.client("ec2", region_name="us-east-1")


def create_volume(ec2, size=10, volume_type="gp3", **tags) -> str:
    tag_list = [{"Key": key, "Value": value} for key, value in tags.items()]
    extra = {"TagSpecifications": [{"ResourceType": "volume", "Tags": tag_list}]} if tags else {}
    return ec2.create_volume(AvailabilityZone=ZONE, Size=size, VolumeType=volume_type, **extra)[
        "VolumeId"
    ]


def scan(ec2, days_from_now=0, **options):
    now = datetime.now(UTC) + timedelta(days=days_from_now)
    return find_unattached_volumes(ec2, "us-east-1", now=now, **options)


def test_finds_an_unattached_volume_with_its_details(ec2):
    volume_id = create_volume(ec2, size=42, Name="old-backup", Owner="matt")

    [volume] = scan(ec2)

    assert (volume.volume_id, volume.size_gib, volume.volume_type) == (volume_id, 42, "gp3")
    assert (volume.name, volume.owner, volume.region) == ("old-backup", "matt", "us-east-1")


def test_leaves_out_attached_volumes(ec2):
    image_id = ec2.describe_images()["Images"][0]["ImageId"]
    instance = ec2.run_instances(ImageId=image_id, MinCount=1, MaxCount=1)["Instances"][0]
    attached = create_volume(ec2)
    ec2.attach_volume(VolumeId=attached, InstanceId=instance["InstanceId"], Device="/dev/sdf")
    loose = create_volume(ec2)

    assert [volume.volume_id for volume in scan(ec2)] == [loose]


def test_leaves_out_volumes_tagged_to_be_ignored(ec2):
    create_volume(ec2, **{"toilbuster:ignore": "True"})

    assert scan(ec2) == []


def test_minimum_age_skips_new_volumes(ec2):
    create_volume(ec2)

    assert scan(ec2, days_from_now=6, min_age_days=7) == []
    assert len(scan(ec2, days_from_now=8, min_age_days=7)) == 1


def test_reads_every_page_of_results():
    """The bug this prevents: one call returns part of the list and the rest is missed."""
    ec2 = boto3.client("ec2", region_name="us-east-1")
    created = datetime(2026, 1, 1, tzinfo=UTC)

    def page(volume_id, **extra):
        volume = {"VolumeId": volume_id, "Size": 1, "VolumeType": "gp3", "CreateTime": created}
        return {"Volumes": [volume], **extra}

    filters = [{"Name": "status", "Values": ["available"]}]
    with Stubber(ec2) as stub:
        stub.add_response("describe_volumes", page("vol-1", NextToken="n"), {"Filters": filters})
        stub.add_response("describe_volumes", page("vol-2"), {"Filters": filters, "NextToken": "n"})
        found = find_unattached_volumes(ec2, "us-east-1", now=datetime.now(UTC))

    assert {volume.volume_id for volume in found} == {"vol-1", "vol-2"}
