import pytest
from conftest import NOW, make_volume

from toilbuster.costs import FALLBACK_RATE, monthly_cost
from toilbuster.report import MAX_ROWS, build_report, render_text, subject_line


@pytest.mark.parametrize(
    ("size", "volume_type", "expected"),
    [(100, "gp3", 8.0), (100, "gp2", 10.0), (100, "brand-new-type", 100 * FALLBACK_RATE)],
)
def test_monthly_cost(size, volume_type, expected):
    assert monthly_cost(size, volume_type) == expected


def test_report_lists_the_most_expensive_first_and_adds_up(report):
    assert [finding.volume_id for finding in report.findings] == ["vol-bbb2", "vol-aaa1"]
    assert report.total_monthly_cost_usd == 112.80
    assert report.total_size_gib == 1160


def test_subject_line_fits_the_sns_limit(report):
    assert subject_line(report) == "Toilbuster: 2 unattached volumes, about $112.80/month"
    assert len(subject_line(report)) < 100


def test_text_shows_owners_and_flags_missing_ones(report):
    text = render_text(report)

    assert "developer-tools" in text
    assert "no Owner tag" in text
    assert "AI summary" not in text


def test_summary_is_labelled_as_ai(report):
    assert "AI summary (check it against the list below):\nLook here." in render_text(
        report, "Look here."
    )


def test_empty_report_says_so():
    assert "None found" in render_text(build_report([], now=NOW))


def test_long_reports_are_cut_but_say_how_many_are_hidden():
    volumes = [make_volume(f"vol-{number:03x}") for number in range(MAX_ROWS + 3)]

    text = render_text(build_report(volumes, now=NOW))

    assert text.count("vol-") == MAX_ROWS
    assert "...and 3 more" in text
