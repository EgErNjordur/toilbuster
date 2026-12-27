import json

from botocore.exceptions import NoCredentialsError
from typer.testing import CliRunner

from toilbuster import cli

runner = CliRunner()


def test_sample_scan_works_without_aws():
    result = runner.invoke(cli.app, ["scan", "--sample"])

    assert result.exit_code == 0
    assert "5 found" in result.output


def test_json_output_and_minimum_age():
    result = runner.invoke(cli.app, ["scan", "--sample", "--json", "--min-age-days", "200"])

    assert {row["age_days"] for row in json.loads(result.output)} == {212, 380}


def test_aws_errors_are_short_and_fail_the_command(monkeypatch):
    def no_credentials(*_args, **_kwargs):
        raise NoCredentialsError

    monkeypatch.setattr(cli, "find_unattached_volumes", no_credentials)

    result = runner.invoke(cli.app, ["scan"])

    assert result.exit_code == 1
    assert "Could not scan us-east-1" in result.output
