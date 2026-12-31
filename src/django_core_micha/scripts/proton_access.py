"""Which Proton entries the app in the current directory may read.

An app reads its own vault (the checkout directory name, compared case-insensitively) and the foreign `vault/item` pairs
that webapp-management lists for it (`deliver_secrets.py sources`). Without an answer from that query no foreign reference
is allowed. Nothing here reads or prints a secret value.
"""
import functools
import subprocess
import sys
from pathlib import Path

from django_core_micha.scripts import ops_delivery

QUERY_TIMEOUT_SECONDS = 60


def parse_reference(proton_path):
    """(vault, item, field) of a `proton://Vault/Item/Field` reference, or None when it is not one."""
    if not proton_path or not proton_path.startswith("proton://"):
        return None
    parts = proton_path.replace("proton://", "").split("/")
    if len(parts) < 3:
        return None
    return parts[0], parts[1], parts[2]


class _NoList(frozenset):
    """The empty allow-list of a failed query; `failure` says why, in fixed words or the CLI's error code."""

    def __new__(cls, failure):
        instance = super().__new__(cls)
        instance.failure = failure
        return instance


@functools.lru_cache(maxsize=None)
def _query_allowed_pairs(cwd):
    """Ask webapp-management once per app directory; anything unexpected allows nothing."""
    try:
        cli = ops_delivery.cli_path(cwd)
        if cli is None:
            return _NoList("CLI not found")
        result = subprocess.run(
            [sys.executable, "-I", str(cli), "sources", "--app", ops_delivery.app_name(cwd)],
            capture_output=True, text=True, timeout=QUERY_TIMEOUT_SECONDS, stdin=subprocess.DEVNULL, check=False,
            env=ops_delivery.cli_environment(cwd),
        )
    except ops_delivery.OpsDeliveryError:  # cli_path: WEBAPP_MANAGEMENT_DIR does not hold the CLI
        return _NoList("CLI not found")
    except subprocess.TimeoutExpired:
        return _NoList("timeout")
    except (OSError, subprocess.SubprocessError):
        return _NoList("not run")
    except ValueError:  # output that cannot be decoded
        return _NoList("unexpected output")
    if result.returncode != 0:
        found = ops_delivery._ERROR_LINE.search(result.stdout or "")
        return _NoList(f"error: {found.group(1)}" if found else "exit status %d" % result.returncode)
    lines = (result.stdout or "").splitlines()
    for line in lines:
        parts = line.split("/")
        if len(parts) != 2 or not all(parts):
            return _NoList("unexpected output")
    return frozenset(lines)


def allowed_pairs(cwd=None):
    """The foreign `vault/item` pairs the app in `cwd` may read."""
    return _query_allowed_pairs(str(Path(cwd or Path.cwd()).resolve()))


def is_allowed(vault, item):
    """Own vault first, so an app without a foreign reference never needs webapp-management."""
    if vault.casefold() == ops_delivery.app_name().casefold():
        return True
    return f"{vault}/{item}" in allowed_pairs()


def refused_references(references):
    """The (variable, vault, item) of every (variable, source) pair that must not be read, without duplicates."""
    refused = []
    for key, source in references:
        parsed = parse_reference(source)
        if parsed is None:
            continue
        entry = (key, parsed[0], parsed[1])
        if entry not in refused and not is_allowed(parsed[0], parsed[1]):
            refused.append(entry)
    return refused


def query_failure():
    """Why there is no allow-list, or None when the query answered."""
    return getattr(allowed_pairs(), "failure", None)


def report_refused(refused):
    failure = query_failure() if refused else None
    for key, vault, item in refused:
        if failure:
            reason = f"is not in this app's own vault, and the list could not be queried ({failure})."
        else:
            reason = "is neither in this app's own vault nor on its list in webapp-management."
        print(f"   Refused {key}: vault '{vault}', item '{item}' {reason}")
