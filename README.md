# toilbuster

Finds AWS disks (EBS volumes) that nobody is using, estimates what they cost, and emails a
weekly report. It is read-only: it never changes or deletes anything.

Checking for these by hand is slow, easy to forget and has to be repeated in every account,
which makes it a good first piece of toil to automate.

## Try it without an AWS account

```bash
uv sync
uv run toilbuster scan --sample
```

```text
5 found, 3608 GiB in total, about $238.64 a month.

VOLUME                 REGION               SIZE  TYPE    AGE   $/MONTH  OWNER
vol-0a1b2c3d4e5f60002  us-east-1        1000 GiB   gp2    96d    100.00  no Owner tag
vol-0a1b2c3d4e5f60004  us-east-1        2000 GiB   st1   380d     90.00  no Owner tag
...
```

To scan a real account, sign in with `aws login` and drop `--sample`.

## How it works

```mermaid
flowchart LR
    schedule[Daily schedule] --> scanner[Scanner Lambda]
    scanner -->|read only| ebs[(EBS volumes)]
    scanner -.->|optional| model[Bedrock model]
    scanner -->|Mondays| topic[Email topic]
    scanner --> metrics[Metrics and logs]
    metrics --> alarms[Two alarms]
    alarms --> topic
    github[GitHub Actions] -->|OIDC, no stored keys| scanner
```

| Part | Where |
| --- | --- |
| Scan, costs, report | `src/toilbuster/` |
| AI summary and its checks | `src/toilbuster/summarizer.py` |
| AWS resources, in the CDK | `infra/scanner_stack.py` |
| Keyless deploy access | `infra/github_deploy_stack.py` |
| Pipeline | `.github/workflows/ci.yml` |
| What to do when an alarm fires | `docs/runbooks/scanner.md` |

## Design decisions

- **Read-only.** The role can list volumes, publish to one topic and write its own logs. A test
  fails if anyone adds another permission.
- **Report, don't delete.** Only the owner knows whether a disk matters. Deleting would also need
  a snapshot, an approval step and a way back.
- **Two alarms.** One fires when a scan fails. The other fires when no scan has run for 26 hours,
  because a job that never starts raises no error.
- **AI is optional and never trusted.** The model has no tools. If its summary mentions a volume or
  a dollar amount that isn't in the data, the summary is dropped and the normal report is sent.
- **Pull requests get no AWS access.** Only a merge to `main` can deploy, using a short-lived
  login that works for this repository and the `production` environment.

## Known limits

- Age is counted from when a volume was created. EBS doesn't report when it was detached.
- Costs use US East example storage rates and leave out extra IOPS and throughput.
- It scans one account. Scanning many would need a read-only role in each one.
- The default CDK bootstrap gives CloudFormation administrator access. A shared account should
  narrow that with `cdk bootstrap --cloudformation-execution-policies`.

## Development

```bash
uv sync --all-groups && npm ci --prefix infra
uv run pytest --cov
uv run ruff check . && uv run ruff format --check .
cd infra && npx cdk synth Toilbuster --quiet    # also runs the cdk-nag security checks
```

## Deploy it

You need the AWS CLI (2.32 or later), Node.js 22 or later, uv and the GitHub CLI. Sign in to AWS
as an administrator IAM user, not as root. Everything here is small enough that it should cost
little or nothing, but set a budget alert first.

**1. Prepare AWS (once).** This creates the CDK's own resources and the GitHub login.

```bash
aws login
export AWS_REGION=us-east-1
cd infra && npm ci
npx cdk bootstrap
npx cdk deploy ToilbusterGitHubDeploy \
  -c github_repo_id="$(gh api repos/EgErNjordur/toilbuster --jq .id)"
```

Copy the `DeployRoleArn` it prints.

**2. Prepare GitHub (once).** Only `main` may use the `production` environment.

```bash
REPO=EgErNjordur/toilbuster
gh api -X PUT "repos/$REPO/environments/production" \
  -F "deployment_branch_policy[protected_branches]=false" \
  -F "deployment_branch_policy[custom_branch_policies]=true"
gh api -X POST "repos/$REPO/environments/production/deployment-branch-policies" -f name=main
gh secret set AWS_DEPLOY_ROLE_ARN --env production    # paste the DeployRoleArn
gh secret set ALERT_EMAIL --env production            # where reports should go
gh variable set DEPLOY_ENABLED --body true
```

**3. Deploy.** Merge a pull request, or re-run the latest CI run on `main`. AWS then sends an email
asking you to confirm the subscription. Nothing arrives until you do.

**4. See a real report.** Create a tiny unused disk, ask for a report, then delete the disk.

```bash
VOLUME=$(aws ec2 create-volume --size 1 --volume-type gp3 --availability-zone us-east-1a \
  --query VolumeId --output text)
aws lambda invoke --function-name toilbuster-scanner --cli-binary-format raw-in-base64-out \
  --payload '{"force_report": true, "min_age_days": 0}' /dev/stdout
aws ec2 delete-volume --volume-id "$VOLUME"
```

**5. Optional: turn on the AI summary.** Set the variable and deploy again. It uses Amazon Nova 2
Lite by default. Change `ai_model_id` in `infra/cdk.json` to use another Bedrock model.

```bash
gh variable set AI_SUMMARY --body true
```

**Remove everything:** `cd infra && npx cdk destroy Toilbuster`
