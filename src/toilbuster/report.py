"""Turn scan results into numbers and a plain-text report. No AWS calls."""

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from toilbuster.costs import monthly_cost
from toilbuster.scanner import UnattachedVolume

# SNS email messages are limited to 256 KB, and nobody reads 500 lines anyway.
MAX_ROWS = 50


@dataclass(frozen=True)
class Finding:
    volume_id: str
    region: str
    size_gib: int
    volume_type: str
    age_days: int
    monthly_cost_usd: float
    name: str
    owner: str

    def as_dict(self) -> dict[str, Any]:
        return dict(self.__dict__)


@dataclass(frozen=True)
class Report:
    generated_at: datetime
    findings: tuple[Finding, ...]

    @property
    def total_monthly_cost_usd(self) -> float:
        return round(sum(finding.monthly_cost_usd for finding in self.findings), 2)

    @property
    def total_size_gib(self) -> int:
        return sum(finding.size_gib for finding in self.findings)


def build_report(volumes: list[UnattachedVolume], *, now: datetime) -> Report:
    findings = [
        Finding(
            volume_id=volume.volume_id,
            region=volume.region,
            size_gib=volume.size_gib,
            volume_type=volume.volume_type,
            age_days=volume.age_days(now),
            monthly_cost_usd=monthly_cost(volume.size_gib, volume.volume_type),
            name=volume.name,
            owner=volume.owner,
        )
        for volume in volumes
    ]
    # Most expensive first, because that is the order someone should act in.
    findings.sort(key=lambda finding: (-finding.monthly_cost_usd, finding.volume_id))
    return Report(generated_at=now, findings=tuple(findings))


def subject_line(report: Report) -> str:
    count = len(report.findings)
    noun = "volume" if count == 1 else "volumes"
    return (
        f"Toilbuster: {count} unattached {noun}, about ${report.total_monthly_cost_usd:.2f}/month"
    )


def render_text(report: Report, summary: str | None = None) -> str:
    lines = [f"Unattached EBS volumes on {report.generated_at:%Y-%m-%d}", ""]
    if not report.findings:
        return "\n".join([*lines, "None found. Nothing to do."])

    lines += [
        f"{len(report.findings)} found, {report.total_size_gib} GiB in total, "
        f"about ${report.total_monthly_cost_usd:.2f} a month.",
        "",
    ]
    if summary:
        lines += ["AI summary (check it against the list below):", summary, ""]

    lines.append(
        f"{'VOLUME':<23}{'REGION':<16}{'SIZE':>9}{'TYPE':>6}{'AGE':>7}{'$/MONTH':>10}  OWNER"
    )
    for finding in report.findings[:MAX_ROWS]:
        lines.append(
            f"{finding.volume_id:<23}{finding.region:<16}{finding.size_gib:>5} GiB"
            f"{finding.volume_type:>6}{finding.age_days:>6}d{finding.monthly_cost_usd:>10.2f}"
            f"  {finding.owner or 'no Owner tag'}"
        )
    hidden = len(report.findings) - MAX_ROWS
    if hidden > 0:
        lines.append(f"...and {hidden} more. Run the scan locally to see them all.")

    lines += [
        "",
        "Costs are storage-only estimates. Age is days since creation, not since detachment.",
        "Nothing was changed. Before deleting a volume, ask the owner and take a snapshot.",
        "To keep a volume off this list, tag it toilbuster:ignore=true.",
    ]
    return "\n".join(lines)
