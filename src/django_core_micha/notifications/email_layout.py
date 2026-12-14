"""Recipient-specific notification email presentation and safe multipart rendering."""
import re
from html import escape
from urllib.parse import urljoin, urlsplit

from django.conf import settings

from django_core_micha.emails import get_project_name
from .text_registry import resolve_notification_text


def resolve_presentation(policy, language, params, body_key=None):
    """Resolve every declared text or retain the complete legacy body."""
    if policy is None:
        return None
    variant = policy.email_variants.get(body_key) if isinstance(body_key, str) else None
    if variant is not None:
        impact_key = variant["impact_key"]
        fact_keys = variant.get("fact_keys", ())
        detail_key = variant.get("detail_key")
    else:
        impact_key = policy.email_impact_key
        fact_keys = policy.email_fact_keys
        detail_key = policy.email_detail_key
    if not impact_key:
        return None
    try:
        def resolve(key):
            if not isinstance(key, str) or not key:
                raise ValueError("Missing presentation key")
            template = resolve_notification_text(key, language)
            if not isinstance(template, str) or not template:
                raise ValueError("Missing presentation text")
            rendered = template.format(**params)
            if not rendered.strip() or re.search(r"\{[^{}]+\}", rendered):
                raise ValueError("Incomplete presentation text")
            return rendered
        impact = resolve(impact_key)
        facts = [(resolve(label), resolve(value)) for label, value in fact_keys]
        detail = resolve(detail_key) if detail_key is not None else None
        return impact, facts, detail
    except (KeyError, ValueError, TypeError, IndexError, AttributeError):
        return None


def _safe_url(url):
    if not isinstance(url, str) or not url or re.search(r"[\s\x00-\x1f\x7f\\]", url):
        return ""
    try:
        if url.startswith('/') and not url.startswith('//'):
            url = urljoin(getattr(settings, 'PUBLIC_ORIGIN', '').rstrip('/') + '/', url)
        parsed = urlsplit(url)
        if parsed.scheme.lower() not in ('http', 'https') or not parsed.hostname or parsed.username or parsed.password:
            return ''
        parsed.port
        return url
    except (ValueError, TypeError):
        return ''


def _accent():
    try:
        value = getattr(settings, 'NOTIFICATION_EMAIL_ACCENT', '')
        if not isinstance(value, str) or not re.fullmatch(r'#[0-9a-fA-F]{6}', value):
            return '#3D5A99'
        rgb = [int(value[i:i + 2], 16) / 255 for i in (1, 3, 5)]
        linear = [c / 12.92 if c <= .04045 else ((c + .055) / 1.055) ** 2.4 for c in rgb]
        luminance = sum(a * b for a, b in zip(linear, (.2126, .7152, .0722)))
        # The brand is shown against white; a pale override cannot meet contrast.
        return value if 1.05 / (luminance + .05) >= 4.5 else '#3D5A99'
    except Exception:
        return '#3D5A99'


def render_email(title, body, url, language, presentation=None, legacy_text=None):
    project = str(get_project_name())
    target = _safe_url(url)
    accent = _accent()
    labels = {'de': 'In {project} öffnen', 'en': 'Open in {project}', 'fr': 'Ouvrir dans {project}'}
    action = labels.get(language, labels['de']).format(project=project)
    if presentation:
        impact, facts, detail = presentation
        chunks = [project, title, impact] + [f'{label}: {value}' for label, value in facts]
        if target:
            chunks.append(f'{action}: {target}')
        if detail:
            chunks.append(detail)
        text = '\n\n'.join(chunks)
    else:
        impact, facts, detail = body, [], None
        # The legacy plain-text alternative keeps its exact historical format.
        text = legacy_text if legacy_text is not None else (f'{body}\n\n{target}' if target else body)
    def html_text(value):
        return escape(str(value)).replace('\n', '<br>')
    rows = ''.join(
        '<div class="fact" style="border-top:1px solid #e4e8f1;padding:10px 0;">'
        f'<span class="sub" style="display:inline-block;color:#5b6670;min-width:32%;">{html_text(label)}</span> '
        f'<strong>{html_text(value)}</strong></div>' for label, value in facts
    )
    facts_html = f'<div class="facts" style="margin:24px 0;border-bottom:1px solid #e4e8f1;">{rows}</div>' if rows else ''
    action_html = (f'<p style="margin:24px 0 0;"><a class="action" href="{escape(target, quote=True)}" '
                   f'style="display:inline-block;background:{accent};color:#fff;padding:12px 24px;border-radius:3px;'
                   f'font-weight:600;text-decoration:none;">{html_text(action)}</a></p>') if target else ''
    detail_html = f'<p class="sub" style="color:#5b6670;font-size:13px;margin:16px 0 0;">{html_text(detail)}</p>' if detail else ''
    html = (f'<!doctype html><html><head><meta name="viewport" content="width=device-width, initial-scale=1">'
            '<style>@media (prefers-color-scheme:dark){.page{background:#14181b!important;color:#e6ebef!important}'
            '.card{background:#1b2126!important;color:#e6ebef!important;border-color:#8fb8e0!important}'
            '.brand{color:#8fb8e0!important}.sub{color:#aab5bf!important}.fact,.facts{border-color:#2b333a!important}'
            '.action{background:#8fb8e0!important;color:#14181b!important}}</style></head>'
            '<body class="page" style="margin:0;background:#f4f5f6;color:#212529;font:16px/1.5 -apple-system,BlinkMacSystemFont,Segoe UI,sans-serif;padding:24px 12px;">'
            f'<main class="card" style="max-width:496px;margin:auto;background:#fff;border-top:4px solid {accent};border-radius:8px;padding:28px 32px;overflow-wrap:anywhere;">'
            f'<div class="brand" style="color:{accent};font-weight:600;">{html_text(project)}</div>'
            f'<h1 style="font-size:28px;line-height:1.25;margin:16px 0 8px;">{html_text(title)}</h1>'
            f'<p style="margin:0;">{html_text(impact)}</p>{facts_html}{action_html}{detail_html}</main></body></html>')
    return text, html
