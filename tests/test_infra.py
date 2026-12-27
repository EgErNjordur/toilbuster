"""Checks on the CloudFormation that CDK generates. Nothing is deployed."""

import json

import aws_cdk as cdk
import pytest
from aws_cdk.assertions import Match, Template
from github_deploy_stack import GitHubDeployStack, GitHubRepo
from scanner_stack import ScannerStack

from toilbuster.handler import AI_CONFIG, AWS_CONFIG

MODEL = "us.amazon.nova-2-lite-v1:0"


def scanner_template(**options) -> Template:
    options = {"alert_email": "someone@example.com"} | options
    return Template.from_stack(ScannerStack(cdk.App(), "Test", **options))


def allowed_actions(template: Template, sids: set[str] | None = None) -> set[str]:
    actions: set[str] = set()
    for policy in template.find_resources("AWS::IAM::Policy").values():
        for statement in policy["Properties"]["PolicyDocument"]["Statement"]:
            if sids is None or statement["Sid"] in sids:
                found = statement["Action"]
                actions |= {found} if isinstance(found, str) else set(found)
    return actions


def test_the_stack_can_only_do_these_things():
    """The read-only promise. Adding any permission has to be a deliberate change here."""
    assert allowed_actions(scanner_template()) == {
        "ec2:DescribeVolumes",
        "sns:Publish",
        "logs:CreateLogStream",
        "logs:PutLogEvents",
        "lambda:InvokeFunction",
    }


def test_no_managed_policies_are_attached():
    for role in scanner_template().find_resources("AWS::IAM::Role").values():
        assert "ManagedPolicyArns" not in role["Properties"]


def test_ai_permission_exists_only_when_ai_is_on():
    assert "bedrock:InvokeModel" not in allowed_actions(scanner_template())

    template = scanner_template(ai_model_id=MODEL)
    assert "bedrock:InvokeModel" in allowed_actions(template)
    text = json.dumps(template.to_json())
    assert f"inference-profile/{MODEL}" in text
    assert "foundation-model/amazon.nova-2-lite-v1:0" in text


def test_schedule_runs_daily_in_local_time():
    scanner_template().has_resource_properties(
        "AWS::Scheduler::Schedule",
        {
            "ScheduleExpression": "cron(0 8 * * ? *)",
            "ScheduleExpressionTimezone": "America/New_York",
        },
    )


@pytest.mark.parametrize(
    ("name", "missing_data"),
    [("toilbuster-scan-failed", "notBreaching"), ("toilbuster-scan-missed", "breaching")],
)
def test_both_alarms_notify_someone(name, missing_data):
    scanner_template().has_resource_properties(
        "AWS::CloudWatch::Alarm",
        {
            "AlarmName": name,
            "TreatMissingData": missing_data,
            "AlarmActions": [Match.any_value()],
        },
    )


def test_cloudwatch_is_allowed_to_publish_alarms():
    scanner_template().has_resource_properties(
        "AWS::SNS::TopicPolicy",
        {
            "PolicyDocument": {
                "Statement": Match.array_with(
                    [
                        Match.object_like(
                            {
                                "Effect": "Allow",
                                "Principal": {"Service": "cloudwatch.amazonaws.com"},
                            }
                        )
                    ]
                )
            }
        },
    )


def test_a_slow_ai_call_cannot_use_up_the_lambda_timeout():
    [function] = scanner_template().find_resources("AWS::Lambda::Function").values()
    timeout = function["Properties"]["Timeout"]

    def worst_case(config) -> int:
        attempts = config.retries["total_max_attempts"]
        return attempts * (config.connect_timeout + config.read_timeout)

    # Leave room for one slow scan as well as the slowest possible AI call.
    assert worst_case(AI_CONFIG) + worst_case(AWS_CONFIG) < timeout


def test_only_this_repo_and_environment_can_deploy():
    repo = GitHubRepo(owner="octo", owner_id="11", name="demo", repo_id="22")
    template = Template.from_stack(GitHubDeployStack(cdk.App(), "Deploy", repo=repo))

    issuer = "token.actions.githubusercontent.com"
    template.has_resource_properties(
        "AWS::IAM::Role",
        {
            "AssumeRolePolicyDocument": {
                "Statement": [
                    Match.object_like(
                        {
                            "Action": "sts:AssumeRoleWithWebIdentity",
                            "Condition": {
                                "StringEquals": {
                                    f"{issuer}:aud": "sts.amazonaws.com",
                                    f"{issuer}:sub": "repo:octo@11/demo@22:environment:production",
                                }
                            },
                        }
                    )
                ]
            }
        },
    )
    assert allowed_actions(template) == {"sts:AssumeRole", "lambda:InvokeFunction"}
