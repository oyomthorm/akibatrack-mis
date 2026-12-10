import re

NIN_RE = re.compile(r"^[A-Z]{2}\d{7}[A-Z0-9]{3}$")
UG_PHONE_RE = re.compile(r"^\+?2567\d{8}$")


def is_valid_nin(value: str) -> bool:
    return bool(value) and bool(NIN_RE.match(value.upper()))


def normalize_phone(value: str) -> str:
    if not value:
        return value
    v = re.sub(r"[\s\-()]", "", value)
    if v.startswith("0"):
        v = "+256" + v[1:]
    elif v.startswith("256") and not v.startswith("+"):
        v = "+" + v
    return v


def is_valid_ug_phone(value: str) -> bool:
    return bool(value) and bool(UG_PHONE_RE.match(normalize_phone(value)))


def is_valid_slug(value: str) -> bool:
    return bool(value) and bool(re.match(r"^[a-z0-9][a-z0-9-]{1,38}[a-z0-9]$", value))
