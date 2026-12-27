"""The scanner: one Lambda, its role, a daily schedule, an email topic and two alarms."""

from pathlib import Path

import aws_cdk as cdk
from aws_cdk import aws_cloudwatch as cloudwatch
from aws_cdk import aws_cloudwatch_actions as actions
from aws_cdk import aws_iam as iam
from aws_cdk import aws_lambda as lambda_
from aws_cdk import aws_logs as logs
from aws_cdk import aws_scheduler as scheduler
from aws_cdk import aws_scheduler_targets as targets
from aws_cdk import aws_sns as sns
from aws_cdk import aws_sns_subscriptions as subscriptions
from constructs import Construct

SOURCE_DIR = Path(__file__).resolve().parent.parent / "src"
FUNCTION_NAME = "toilbuster-scanner"
HOURS_BEFORE_MISSED_RUN = 26


class ScannerStack(cdk.Stack):
    def __init__(
        self,
        scope: Construct,
        construct_id: str,
        *,
        alert_email: str | None,
        ai_model_id: str | None = None,
        **kwargs,
    ) -> None:
        super().__init__(scope, construct_id, **kwargs)

        topic = self._create_topic(alert_email)
        log_group = logs.LogGroup(
            self,
            "Logs",
            log_group_name=f"/aws/lambda/{FUNCTION_NAME}",
            retention=logs.RetentionDays.ONE_MONTH,
            removal_policy=cdk.RemovalPolicy.DESTROY,
        )
        role = self._create_role(topic, log_group, ai_model_id)

        environment = {"TOPIC_ARN": topic.topic_arn}
        if ai_model_id:
            environment["AI_MODEL_ID"] = ai_model_id

        function = lambda_.Function(
            self,
            "Scanner",
            function_name=FUNCTION_NAME,
            description="Finds unattached EBS volumes. Read-only.",
            runtime=lambda_.Runtime.PYTHON_3_13,
            architecture=lambda_.Architecture.ARM_64,
            handler="toilbuster.handler.handler",
            code=lambda_.Code.from_asset(
                str(SOURCE_DIR), exclude=["**/__pycache__", "**/*.pyc", "toilbuster/cli.py"]
            ),
            timeout=cdk.Duration.minutes(2),
            memory_size=256,
            role=role,
            log_group=log_group,
            environment=environment,
            retry_attempts=1,
        )

        scheduler.Schedule(
            self,
            "Daily",
            description="Runs the toilbuster scan every morning.",
            schedule=scheduler.ScheduleExpression.cron(
                minute="0", hour="8", time_zone=cdk.TimeZone.AMERICA_NEW_YORK
            ),
            target=targets.LambdaInvoke(
                function,
                role=self._create_schedule_role(function),
                input=scheduler.ScheduleTargetInput.from_object({}),
                retry_attempts=2,
                max_event_age=cdk.Duration.hours(1),
            ),
        )

        self._create_alarms(function, topic)
        self._acknowledge_checks(role, function, ai_model_id)

        cdk.CfnOutput(self, "FunctionName", value=function.function_name)

    def _create_topic(self, alert_email: str | None) -> sns.Topic:
        topic = sns.Topic(self, "Reports", display_name="Toilbuster", enforce_ssl=True)
        # Adding any policy to a topic replaces the default one, and the default is what
        # lets CloudWatch publish. Without this statement the alarms would fail silently.
        topic.add_to_resource_policy(
            iam.PolicyStatement(
                sid="AllowAlarmsFromThisAccount",
                principals=[iam.ServicePrincipal("cloudwatch.amazonaws.com")],
                actions=["sns:Publish"],
                resources=[topic.topic_arn],
                conditions={"StringEquals": {"aws:SourceAccount": self.account}},
            )
        )
        if alert_email:
            topic.add_subscription(subscriptions.EmailSubscription(alert_email))
        else:
            cdk.Annotations.of(self).add_warning_v2(
                "toilbuster:noAlertEmail",
                "alert_email is not set, so nobody will receive reports or alarms.",
            )
        return topic

    def _create_role(
        self, topic: sns.Topic, log_group: logs.LogGroup, ai_model_id: str | None
    ) -> iam.Role:
        """A hand-written role, so every permission is visible in one place."""
        role = iam.Role(
            self,
            "ScannerRole",
            description="Read-only EBS scan, plus publishing the report.",
            assumed_by=iam.ServicePrincipal("lambda.amazonaws.com"),
        )
        role.add_to_policy(
            iam.PolicyStatement(
                sid="ReadVolumes",
                actions=["ec2:DescribeVolumes"],
                # EC2 Describe actions don't support resource-level permissions.
                resources=["*"],
            )
        )
        role.add_to_policy(
            iam.PolicyStatement(
                sid="SendReport", actions=["sns:Publish"], resources=[topic.topic_arn]
            )
        )
        role.add_to_policy(
            iam.PolicyStatement(
                sid="WriteLogs",
                actions=["logs:CreateLogStream", "logs:PutLogEvents"],
                resources=[log_group.log_group_arn],
            )
        )
        if ai_model_id:
            role.add_to_policy(
                iam.PolicyStatement(
                    sid="SummarizeWithOneModel",
                    actions=["bedrock:InvokeModel"],
                    resources=self._model_arns(ai_model_id),
                )
            )
        return role

    def _create_schedule_role(self, function: lambda_.Function) -> iam.IRole:
        role = iam.Role(
            self,
            "ScheduleRole",
            description="Lets the daily schedule start the scanner, and nothing else.",
            assumed_by=iam.ServicePrincipal(
                "scheduler.amazonaws.com",
                conditions={"StringEquals": {"aws:SourceAccount": self.account}},
            ),
        )
        role.add_to_policy(
            iam.PolicyStatement(
                sid="StartScanner",
                actions=["lambda:InvokeFunction"],
                resources=[function.function_arn],
            )
        )
        # CDK would also add a wildcard for every version of the function. This stops it.
        return role.without_policy_updates()

    def _model_arns(self, inference_profile_id: str) -> list[str]:
        """Cross-Region inference needs the profile and the model behind it in any Region."""
        _geography, _, base_model_id = inference_profile_id.partition(".")
        return [
            f"arn:aws:bedrock:{self.region}:{self.account}:inference-profile/{inference_profile_id}",
            f"arn:aws:bedrock:*::foundation-model/{base_model_id}",
        ]

    def _create_alarms(self, function: lambda_.Function, topic: sns.Topic) -> None:
        failed = cloudwatch.Alarm(
            self,
            "ScanFailed",
            alarm_name="toilbuster-scan-failed",
            alarm_description="The scan raised an error. Runbook: docs/runbooks/scanner.md",
            metric=function.metric_errors(period=cdk.Duration.minutes(5)),
            threshold=1,
            comparison_operator=cloudwatch.ComparisonOperator.GREATER_THAN_OR_EQUAL_TO_THRESHOLD,
            evaluation_periods=1,
            treat_missing_data=cloudwatch.TreatMissingData.NOT_BREACHING,
        )
        # A job that never starts raises no error, so silence needs its own alarm.
        missed = cloudwatch.Alarm(
            self,
            "ScanMissed",
            alarm_name="toilbuster-scan-missed",
            alarm_description=(
                f"No scan has run for {HOURS_BEFORE_MISSED_RUN} hours. "
                "Runbook: docs/runbooks/scanner.md"
            ),
            metric=function.metric_invocations(period=cdk.Duration.hours(1)),
            threshold=1,
            comparison_operator=cloudwatch.ComparisonOperator.LESS_THAN_THRESHOLD,
            evaluation_periods=HOURS_BEFORE_MISSED_RUN,
            datapoints_to_alarm=HOURS_BEFORE_MISSED_RUN,
            treat_missing_data=cloudwatch.TreatMissingData.BREACHING,
        )
        for alarm in (failed, missed):
            alarm.add_alarm_action(actions.SnsAction(topic))

    def _acknowledge_checks(
        self, role: iam.Role, function: lambda_.Function, ai_model_id: str | None
    ) -> None:
        """Security findings we accept, each with the reason."""
        cdk.Validations.of(role).acknowledge(
            cdk.Acknowledgment(
                id="AwsSolutions-IAM5[Resource::*]",
                reason="ec2:DescribeVolumes doesn't support resource-level permissions.",
            )
        )
        if ai_model_id:
            _geography, _, base_model_id = ai_model_id.partition(".")
            cdk.Validations.of(role).acknowledge(
                cdk.Acknowledgment(
                    id=(
                        "AwsSolutions-IAM5[Resource::arn:aws:bedrock:*::foundation-model/"
                        f"{base_model_id}]"
                    ),
                    reason="Cross-Region inference picks the Region. Only one model is allowed.",
                )
            )
        cdk.Validations.of(function).acknowledge(
            cdk.Acknowledgment(
                id="AwsSolutions-L1",
                reason="Python 3.13 matches .python-version and is supported until June 2029.",
            )
        )
