"""Lambda entry point: scan, record metrics, and email the report when it's due.

Test events:
    {"dry_run": true}                          scan only, never email
    {"force_report": true, "min_age_days": 0}  email now, including brand-new volumes
"""

import json
import logging
import os
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import boto3
from botocore.config import Config

from toilbuster.report import Report, build_report, render_text, subject_line
from toilbuster.scanner import find_unattached_volumes
from toilbuster.summarizer import summarize

logger = logging.getLogger("toilbuster")
logger.setLevel(logging.INFO)

METRIC_NAMESPACE = "Toilbuster"
AWS_CONFIG = Config(
    connect_timeout=5, read_timeout=15, retries={"mode": "standard", "total_max_attempts": 3}
)
# Tighter limits for the AI call. Its worst case has to fit well inside the Lambda timeout,
# or a slow model would stop the report from being sent at all.
AI_CONFIG = Config(
    connect_timeout=5, read_timeout=20, retries={"mode": "standard", "total_max_attempts": 2}
)


@dataclass(frozen=True)
class Settings:
    topic_arn: str
    regions: tuple[str, ...]
    min_age_days: int
    report_weekday: int  # Monday is 0
    ai_model_id: str | None

    @classmethod
    def from_env(cls) -> "Settings":
        regions = os.environ.get("REGIONS") or os.environ["AWS_REGION"]
        return cls(
            topic_arn=os.environ["TOPIC_ARN"],
            regions=tuple(region.strip() for region in regions.split(",")),
            min_age_days=int(os.environ.get("MIN_AGE_DAYS", "7")),
            report_weekday=int(os.environ.get("REPORT_WEEKDAY", "0")),
            ai_model_id=os.environ.get("AI_MODEL_ID") or None,
        )


def handler(event: dict[str, Any], _context: object) -> dict[str, Any]:
    settings = Settings.from_env()
    now = datetime.now(UTC)
    min_age_days = int(event.get("min_age_days", settings.min_age_days))

    volumes = []
    for region in settings.regions:
        ec2 = boto3.client("ec2", region_name=region, config=AWS_CONFIG)
        volumes += find_unattached_volumes(ec2, region, now=now, min_age_days=min_age_days)
    report = build_report(volumes, now=now)

    send = _should_send(event, report, now, settings.report_weekday)
    summary, ai_failed = None, False
    if send and settings.ai_model_id and report.findings:
        summary, ai_failed = _try_summary(settings.ai_model_id, report)

    _record_metrics(report, ai_failed=ai_failed, now=now)

    # Publishing is the last step on purpose. Lambda retries a failed run, and if anything
    # after this line could fail, the retry would send the same email twice.
    if send:
        boto3.client("sns", config=AWS_CONFIG).publish(
            TopicArn=settings.topic_arn,
            Subject=subject_line(report),
            Message=render_text(report, summary),
        )

    return {
        "volumes": len(report.findings),
        "estimated_monthly_cost_usd": report.total_monthly_cost_usd,
        "report_sent": send,
        "ai_summary_used": summary is not None,
    }


def _should_send(event: dict[str, Any], report: Report, now: datetime, weekday: int) -> bool:
    if event.get("dry_run"):
        return False
    if event.get("force_report"):
        return True
    return now.weekday() == weekday and bool(report.findings)


def _try_summary(model_id: str, report: Report) -> tuple[str | None, bool]:
    """The summary is a nice extra, so no AI problem may stop the report going out."""
    try:
        bedrock = boto3.client("bedrock-runtime", config=AI_CONFIG)
        return summarize(bedrock, model_id, report), False
    except Exception as error:
        logger.warning("AI summary skipped: %s: %s", type(error).__name__, error)
        return None, True


def _record_metrics(report: Report, *, ai_failed: bool, now: datetime) -> None:
    """Print one line in CloudWatch's embedded metric format.

    CloudWatch turns the line into metrics, so the role needs no PutMetricData permission.
    """
    metrics = {
        "UnattachedVolumes": len(report.findings),
        "EstimatedMonthlyCost": report.total_monthly_cost_usd,
        "AiSummaryFailures": int(ai_failed),
    }
    line = {
        "_aws": {
            "Timestamp": int(now.timestamp() * 1000),
            "CloudWatchMetrics": [
                {
                    "Namespace": METRIC_NAMESPACE,
                    "Dimensions": [[]],
                    "Metrics": [{"Name": name} for name in metrics],
                }
            ],
        },
        **metrics,
    }
    print(json.dumps(line))
