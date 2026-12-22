import ast
from pathlib import Path

PACKAGE = Path(__file__).resolve().parents[1] / "src" / "django_core_micha"

REMOVED_MODULES = {
    "django_core_micha.ai_policy.access",
    "django_core_micha.ai_policy.access_upgrade",
    "django_core_micha.ai_policy.group_authority",
    "django_core_micha.ai_policy.group_selection",
    "django_core_micha.assistant.group_chat_selection",
    "django_core_micha.assistant.group_chat_completion",
    "django_core_micha.assistant.catalogue",
    "django_core_micha.assistant.availability",
    "django_core_micha.assistant.limit",
    "django_core_micha.billing.central_token_prices",
    "django_core_micha.billing.management.commands.sync_ai_prices",
    "django_core_micha.assistant.execution",
    "django_core_micha.assistant.operator_route",
    "django_core_micha.assistant.masking_contract",
    "django_core_micha.assistant.rotation_confirmation",
    "django_core_micha.assistant.protected_context",
    "django_core_micha.billing.stripe_service",
    "django_core_micha.billing.contracts",
    "django_core_micha.billing.declarations",
    "django_core_micha.billing.withdrawal",
    "django_core_micha.billing.installments",
    "django_core_micha.billing.installment_schedule",
    "django_core_micha.billing.annual_term_reminders",
    "django_core_micha.billing.object_access",
    "django_core_micha.billing.object_checkout",
    "django_core_micha.billing.object_lifecycle",
    "django_core_micha.billing.object_portal",
    "django_core_micha.billing.object_withdrawal",
    "django_core_micha.billing.published_catalogue",
    "django_core_micha.billing.published_fulfilment",
    "django_core_micha.billing.published_prices",
    "django_core_micha.billing.offer_catalogue",
    "django_core_micha.billing.fulfilment_core",
    "django_core_micha.billing.team_billing",
    "django_core_micha.billing.team_contracts",
    "django_core_micha.billing.team_grants",
    "django_core_micha.billing.team_terms",
    "django_core_micha.billing.team_reversals",
    "django_core_micha.billing.management.commands.billing_check",
    "django_core_micha.billing.management.commands.billing_check_catalogue",
    "django_core_micha.billing.management.commands.billing_grant_free_access",
    "django_core_micha.billing.management.commands.billing_revoke_free_access",
    "django_core_micha.billing.management.commands.billing_issue_installments",
    "django_core_micha.billing.management.commands.billing_process_declarations",
    "django_core_micha.billing.management.commands.billing_resolve_declaration",
    "django_core_micha.billing.management.commands.billing_reconcile",
    "django_core_micha.billing.management.commands.billing_sync_plans",
}


def _parse(path):
    try:
        return ast.parse(path.read_text(encoding="utf-8-sig"))
    except SyntaxError as exc:
        raise AssertionError(f"cannot parse {path}: {exc}") from exc


def _imported_modules(path):
    parts = list(path.relative_to(PACKAGE.parent).with_suffix("").parts)
    package = parts[:-1]
    found = set()
    for node in ast.walk(_parse(path)):
        if isinstance(node, ast.Import):
            found.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            base = package[: len(package) - (node.level - 1)] if node.level else []
            module = ".".join(base + ([node.module] if node.module else []))
            found.add(module)
            found.update(f"{module}.{alias.name}" for alias in node.names)
    return found


def test_no_module_imports_a_removed_module():
    offenders = {}
    for path in PACKAGE.rglob("*.py"):
        hits = _imported_modules(path) & REMOVED_MODULES
        if hits:
            offenders[str(path.relative_to(PACKAGE))] = sorted(hits)
    for path in (Path(__file__).parent).glob("*.py"):
        if path == Path(__file__).resolve():
            continue
        hits = {name for name in _plain_imports(path)} & REMOVED_MODULES
        if hits:
            offenders[str(path.name)] = sorted(hits)
    assert offenders == {}


def test_the_removed_assistant_modules_no_longer_exist():
    for name in ("catalogue", "availability", "limit", "execution", "operator_route", "masking_contract",
                 "rotation_confirmation", "protected_context"):
        assert not (PACKAGE / "assistant" / f"{name}.py").exists()
        assert not (PACKAGE / "assistant" / name).exists()


def _plain_imports(path):
    found = set()
    for node in ast.walk(_parse(path)):
        if isinstance(node, ast.Import):
            found.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            found.add(node.module)
            found.update(f"{node.module}.{alias.name}" for alias in node.names)
    return found
