"""Rough monthly storage cost for an EBS volume.

These are US East example rates for storage only. They leave out provisioned IOPS and
throughput, and they are not read from the AWS price list, so treat the result as an
estimate. The bill is the source of truth.
"""

# US dollars per GiB per month.
STORAGE_RATES: dict[str, float] = {
    "gp3": 0.08,
    "gp2": 0.10,
    "io1": 0.125,
    "io2": 0.125,
    "st1": 0.045,
    "sc1": 0.015,
    "standard": 0.05,
}

# An unknown type uses the highest rate, so a new volume type is never hidden as "free".
FALLBACK_RATE = max(STORAGE_RATES.values())


def monthly_cost(size_gib: int, volume_type: str) -> float:
    return round(size_gib * STORAGE_RATES.get(volume_type, FALLBACK_RATE), 2)
