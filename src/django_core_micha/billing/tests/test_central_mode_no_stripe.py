"""Central fulfillment must never depend directly on the Stripe client."""
import ast
from pathlib import Path


def test_central_sources_do_not_call_stripe():
    package = Path(__file__).resolve().parents[1]
    files = {p for pattern in ("central_*.py", "payment_delivery*.py", "published_*.py",
                                 "installments.py", "fulfilment_core.py") for p in package.glob(pattern)}
    violations = []
    for path in sorted(files):
        source = path.read_text(encoding="utf-8")
        tree = ast.parse(source, filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import) and any(a.name == "stripe" or a.name.startswith("stripe.") for a in node.names):
                violations.append((path.name, node.lineno, "import stripe"))
            elif isinstance(node, ast.ImportFrom) and (node.module == "stripe" or (node.module or "").startswith("stripe.") or node.module == "stripe_service" or any(a.name == "stripe_service" for a in node.names)):
                violations.append((path.name, node.lineno, "import stripe_service"))
            elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "_stripe":
                violations.append((path.name, node.lineno, "_stripe call"))
    assert not violations
