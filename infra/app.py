"""CDK entry point. Settings come from cdk.json or `-c name=value` on the command line."""

import aws_cdk as cdk
from cdk_nag import AwsSolutionsChecks
from github_deploy_stack import GitHubDeployStack, GitHubRepo
from scanner_stack import ScannerStack


def build_app(app: cdk.App) -> cdk.App:
    def setting(name: str) -> str | None:
        value = app.node.try_get_context(name)
        return str(value) if value else None

    ScannerStack(
        app,
        "Toilbuster",
        description="Finds unattached EBS volumes and emails a weekly report.",
        alert_email=setting("alert_email"),
        ai_model_id=setting("ai_model_id") if setting("ai_summary") == "true" else None,
    )

    # Only needed for the one-time setup, so it appears only when the repo ID is given.
    if repo_id := setting("github_repo_id"):
        GitHubDeployStack(
            app,
            "ToilbusterGitHubDeploy",
            description="Keyless deploy access for GitHub Actions.",
            repo=GitHubRepo(
                owner=setting("github_owner") or "",
                owner_id=setting("github_owner_id") or "",
                name=setting("github_repo") or "",
                repo_id=repo_id,
            ),
        )

    cdk.Tags.of(app).add("Project", "toilbuster")
    cdk.Validations.of(app).add_plugins(AwsSolutionsChecks(app))
    return app


if __name__ == "__main__":
    build_app(cdk.App()).synth()
