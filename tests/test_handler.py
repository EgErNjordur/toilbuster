import json
from datetime import datetime

import boto3
import pytest
from botocore.exceptions import ClientError
from conftest import NOW
from moto import mock_aws
from moto.core import DEFAULT_ACCOUNT_ID
from moto.sns import sns_backends

from toilbuster import handler as module

SEND_NOW = {"force_report": True, "min_age_days": 0}


@pytest.fixture
def aws(monkeypatch):
    with mock_aws():
        topic = boto3.client("sns").create_topic(Name="reports")["TopicArn"]
        monkeypatch.setenv("TOPIC_ARN", topic)
        yield boto3.client("ec2")


@pytest.fixture
def one_volume(aws):
    return aws.create_volume(AvailabilityZone="us-east-1a", Size=100, VolumeType="gp3")["VolumeId"]


def sent_messages() -> list[tuple]:
    topic = next(iter(sns_backends[DEFAULT_ACCOUNT_ID]["us-east-1"].topics.values()))
    return topic.sent_notifications


def freeze(monkeypatch, moment: datetime) -> None:
    class FrozenDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return moment

    monkeypatch.setattr(module, "datetime", FrozenDatetime)


def test_sends_a_report_when_forced(one_volume):
    result = module.handler(SEND_NOW, None)

    assert result == {
        "volumes": 1,
        "estimated_monthly_cost_usd": 8.0,
        "report_sent": True,
        "ai_summary_used": False,
    }
    [(_, message, subject, *_rest)] = sent_messages()
    assert one_volume in message
    assert subject == "Toilbuster: 1 unattached volume, about $8.00/month"


def test_dry_run_never_sends(one_volume):
    result = module.handler({"dry_run": True, "force_report": True, "min_age_days": 0}, None)

    assert result["volumes"] == 1
    assert sent_messages() == []


@pytest.mark.parametrize(("day", "expected"), [(21, True), (22, False)])  # Monday, Tuesday
def test_scheduled_report_goes_out_on_mondays_only(one_volume, monkeypatch, day, expected):
    freeze(monkeypatch, NOW.replace(year=2027, month=6, day=day))

    assert module.handler({}, None)["report_sent"] is expected


def test_nothing_found_means_no_scheduled_email(aws, monkeypatch):
    freeze(monkeypatch, NOW)

    assert module.handler({}, None)["report_sent"] is False


def test_metrics_are_logged_for_cloudwatch(one_volume, capsys):
    module.handler({"dry_run": True, "min_age_days": 0}, None)

    line = json.loads(capsys.readouterr().out)
    assert line["UnattachedVolumes"] == 1
    assert line["EstimatedMonthlyCost"] == 8.0
    names = {metric["Name"] for metric in line["_aws"]["CloudWatchMetrics"][0]["Metrics"]}
    assert names <= line.keys()


def test_ai_failure_still_sends_the_report(one_volume, monkeypatch, capsys):
    def broken(*_args):
        raise ClientError({"Error": {"Code": "ThrottlingException"}}, "Converse")

    monkeypatch.setenv("AI_MODEL_ID", "a-model")
    monkeypatch.setattr(module, "summarize", broken)

    result = module.handler(SEND_NOW, None)

    assert (result["report_sent"], result["ai_summary_used"]) == (True, False)
    assert json.loads(capsys.readouterr().out)["AiSummaryFailures"] == 1


def test_ai_summary_is_included_when_it_works(one_volume, monkeypatch):
    monkeypatch.setenv("AI_MODEL_ID", "a-model")
    monkeypatch.setattr(module, "summarize", lambda *_args: "One volume to review.")

    assert module.handler(SEND_NOW, None)["ai_summary_used"] is True
    assert "One volume to review." in sent_messages()[0][1]


def test_a_scan_error_is_not_hidden(aws, monkeypatch):
    """The alarm watches for errors, so a failed scan must raise one."""

    def denied(*_args, **_kwargs):
        raise ClientError({"Error": {"Code": "UnauthorizedOperation"}}, "DescribeVolumes")

    monkeypatch.setattr(module, "find_unattached_volumes", denied)

    with pytest.raises(ClientError):
        module.handler({}, None)
