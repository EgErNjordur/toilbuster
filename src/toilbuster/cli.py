"""Run the scan from a terminal."""

import json
from datetime import UTC, datetime
from typing import Annotated

import boto3
import typer
from botocore.exceptions import BotoCoreError, ClientError

from toilbuster.report import build_report, render_text
from toilbuster.sample import sample_volumes
from toilbuster.scanner import find_unattached_volumes

app = typer.Typer(help="Find unattached EBS volumes. Read-only.", no_args_is_help=True)


@app.callback()
def main() -> None:
    """Find cloud waste, report it, and never change anything."""


@app.command()
def scan(
    region: Annotated[str, typer.Option(help="AWS Region to scan.")] = "us-east-1",
    min_age_days: Annotated[int, typer.Option(min=0, help="Skip newer volumes.")] = 0,
    sample: Annotated[bool, typer.Option("--sample", help="Use invented data, no AWS.")] = False,
    as_json: Annotated[bool, typer.Option("--json", help="Print JSON instead of text.")] = False,
) -> None:
    """List unattached volumes and what they cost."""
    now = datetime.now(UTC)
    if sample:
        volumes = [volume for volume in sample_volumes(now) if volume.age_days(now) >= min_age_days]
    else:
        try:
            ec2 = boto3.client("ec2", region_name=region)
            volumes = find_unattached_volumes(ec2, region, now=now, min_age_days=min_age_days)
        except (BotoCoreError, ClientError) as error:
            typer.echo(f"Could not scan {region}: {error}", err=True)
            raise typer.Exit(code=1) from error

    report = build_report(volumes, now=now)
    if as_json:
        typer.echo(json.dumps([finding.as_dict() for finding in report.findings], indent=2))
    else:
        typer.echo(render_text(report))
