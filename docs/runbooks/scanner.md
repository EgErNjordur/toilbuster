# Runbook: toilbuster scanner

**Impact:** Low. Toilbuster is read-only and nothing depends on it. While it's down, unused disks
go unreported. Fix it during working hours. Don't wake anyone up.

## First, for either alarm

```bash
aws logs tail /aws/lambda/toilbuster-scanner --since 2d
aws lambda invoke --function-name toilbuster-scanner --cli-binary-format raw-in-base64-out \
  --payload '{"dry_run": true}' /dev/stdout
```

A healthy run prints `"report_sent": false` and no `FunctionError`. A dry run never sends email.

## Alarm: toilbuster-scan-failed

The scan started and then raised an error.

| The log says | Likely cause | Fix |
| --- | --- | --- |
| `UnauthorizedOperation` or `AccessDenied` | The role or a service control policy changed | Compare the role with `infra/scanner_stack.py`, then redeploy |
| `Task timed out` | A slow Region or too many Regions | Check AWS Health, then raise the timeout in `scanner_stack.py` |
| `ImportModuleError` | A new import isn't available in Lambda | Use only boto3 and the standard library in code the handler imports |
| `KeyError: 'TOPIC_ARN'` | Settings were edited by hand | Redeploy from `main` |

## Alarm: toilbuster-scan-missed

No scan has started for 26 hours. This alarm also fires for a short time after the very first
deploy, until the first run.

1. Check that the schedule exists and is enabled:
   `aws scheduler list-schedules --query "Schedules[].[Name,State]" --output table`
2. If it's missing or disabled, redeploy from `main`.
3. If it's enabled, check that `ScheduleRole` can still invoke the function.

## The report arrived without an AI summary

This isn't an outage. The full list is always in the email. Search the log for
`AI summary skipped`. It gives the reason, such as throttling or a summary that didn't match
the data.

## Roll back

Revert the commit on `main` and let the pipeline deploy it. If GitHub is unavailable, check out the
last good commit and run `npx cdk deploy Toilbuster -c alert_email=you@example.com` from `infra/`.

## Afterwards

If the cause isn't in this table, add it.
