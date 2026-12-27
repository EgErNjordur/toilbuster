"""Lets GitHub Actions deploy without any stored AWS keys.

Deployed once, by hand, from a laptop. The pipeline can't change its own permissions.
"""

from dataclasses import dataclass

import aws_cdk as cdk
from aws_cdk import aws_iam as iam
from constructs import Construct
from scanner_stack import FUNCTION_NAME

GITHUB_ISSUER = "token.actions.githubusercontent.com"


@dataclass(frozen=True)
class GitHubRepo:
    owner: str
    owner_id: str
    name: str
    repo_id: str

    def subject(self, environment: str) -> str:
        """The exact identity GitHub puts in the token.

        Repositories created after July 15, 2026 include the numeric IDs. They stop someone
        from taking over a deleted account name and inheriting its access.
        """
        return (
            f"repo:{self.owner}@{self.owner_id}/{self.name}@{self.repo_id}"
            f":environment:{environment}"
        )


class GitHubDeployStack(cdk.Stack):
    def __init__(
        self,
        scope: Construct,
        construct_id: str,
        *,
        repo: GitHubRepo,
        environment: str = "production",
        **kwargs,
    ) -> None:
        super().__init__(scope, construct_id, **kwargs)

        provider = iam.OidcProviderNative(
            self, "GitHub", url=f"https://{GITHUB_ISSUER}", client_ids=["sts.amazonaws.com"]
        )
        role = iam.Role(
            self,
            "DeployRole",
            role_name="toilbuster-github-deploy",
            description="Used by the toilbuster deploy job in GitHub Actions.",
            max_session_duration=cdk.Duration.hours(1),
            assumed_by=iam.WebIdentityPrincipal(
                provider.oidc_provider_arn,
                {
                    # StringEquals, not StringLike: no wildcards, so no other repository,
                    # branch or environment can use this role.
                    "StringEquals": {
                        f"{GITHUB_ISSUER}:aud": "sts.amazonaws.com",
                        f"{GITHUB_ISSUER}:sub": repo.subject(environment),
                    }
                },
            ),
        )
        role.add_to_policy(
            iam.PolicyStatement(
                sid="UseCdkBootstrapRoles",
                actions=["sts:AssumeRole"],
                resources=[
                    f"arn:aws:iam::{self.account}:role/cdk-{cdk.DefaultStackSynthesizer.DEFAULT_QUALIFIER}"
                    f"-{purpose}-role-{self.account}-{self.region}"
                    for purpose in ("deploy", "file-publishing", "lookup")
                ],
            )
        )
        role.add_to_policy(
            iam.PolicyStatement(
                sid="SmokeTestAfterDeploy",
                actions=["lambda:InvokeFunction"],
                resources=[f"arn:aws:lambda:{self.region}:{self.account}:function:{FUNCTION_NAME}"],
            )
        )
        cdk.CfnOutput(self, "DeployRoleArn", value=role.role_arn)
