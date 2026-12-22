"""The removed central delivery and withdrawal modules leave no import or mention in the package."""
import re
from pathlib import Path

import django_core_micha

REMOVED = ("central_sync", "payment_delivery", "central_withdrawal", "central_object_checkout",
           "central_object_delivery", "central_reconcile", "published_checkout")


def test_no_module_imports_or_names_a_removed_central_module():
    root = Path(django_core_micha.__file__).parent
    pattern = re.compile("|".join(REMOVED))
    sources = [path for path in root.rglob("*.py")
               if not {"tests", "migrations"} & set(path.relative_to(root).parts)]
    assert root / "billing" / "purchase_sync.py" in sources  # the scan really covers the package
    found = sorted({f"{path.relative_to(root).as_posix()}: {name}" for path in sources
                    for name in pattern.findall(path.read_text(encoding="utf-8"))})
    assert found == []
