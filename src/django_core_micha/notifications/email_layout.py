"""Recipient-specific notification email presentation and safe multipart rendering."""
import re
from urllib.parse import urljoin, urlsplit

from django.conf import settings

from django_core_micha.emails import get_project_name
from .mail_markup import document, luminance
from .mail_parts import MailParts, Struck, labels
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
        struck_keys = variant.get("struck_label_keys", ())
    else:
        impact_key = policy.email_impact_key
        fact_keys = policy.email_fact_keys
        detail_key = policy.email_detail_key
        struck_keys = policy.email_struck_label_keys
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
        facts = [
            (resolve(label), Struck(resolve(value)) if label in struck_keys else resolve(value))
            for label, value in fact_keys
        ]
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
        # White text stands on this colour; a pale override cannot meet contrast.
        return value if 1.05 / (luminance(value) + .05) >= 4.5 else '#3D5A99'
    except Exception:
        return '#3D5A99'


def _logo_url():
    """A path on the public address of the app or an https address; otherwise none."""
    try:
        value = getattr(settings, 'NOTIFICATION_EMAIL_LOGO_URL', '')
        if not isinstance(value, str):
            return ''
        if value.startswith('/') or value.lower().startswith('https://'):
            return _safe_url(value)
        return ''
    except Exception:
        return ''


def _preview(*candidates):
    line = next((' '.join(str(value).split()) for value in candidates if value and str(value).strip()), '')
    return line if len(line) <= 140 else line[:139].rstrip() + '…'


def render_email(title, body, url, language, presentation=None, legacy_text=None, parts=None):
    """Return the plain-text and HTML alternative of one notification e-mail."""
    project = str(get_project_name())
    target = _safe_url(url)
    words = labels(language)
    extra = parts or MailParts()
    action = extra.action_label or words['open'].format(project=project)
    if presentation:
        impact, facts, detail = presentation
    else:
        impact, facts, detail = body, [], None
    intro = '. '.join(value for value in (extra.greeting, impact) if value)
    facts = [(label, value, isinstance(value, Struck)) for label, value in facts]
    items = [
        (
            item.name,
            [line for line in (item.context, ', '.join(v for v in (item.due, item.amount) if v)) if line],
            _safe_url(item.url),
        )
        for item in extra.items
    ]
    settings_url = _safe_url(extra.settings_url)

    if parts is None and not presentation:
        # The legacy plain-text alternative keeps its exact historical format.
        text = legacy_text if legacy_text is not None else (f'{body}\n\n{target}' if target else body)
    else:
        chunks = [project, title] if presentation else []
        chunks.append(intro)
        chunks += [
            f'{label}: {value} ({words["expired"]})' if struck else f'{label}: {value}'
            for label, value, struck in facts
        ]
        chunks += [
            '\n'.join([f'- {name}', *(f'  {line}' for line in lines), *([f'  {link}'] if link else [])])
            for name, lines, link in items
        ]
        if extra.quote:
            chunks.append(f'{extra.quote_label}:\n{extra.quote}' if extra.quote_label else extra.quote)
        if target:
            chunks.append(f'{action}: {target}' if presentation or extra.action_label else target)
        chunks += [detail, extra.note]
        off = f'{words["off"]}: {settings_url}' if settings_url else ''
        chunks.append('\n'.join(value for value in (extra.reason, off) if value))
        text = '\n\n'.join(chunk for chunk in chunks if chunk)

    first_item = items[0] if items else None
    html = document(
        language=language, subject=title,
        preview=_preview(
            extra.preview, first_item and ', '.join(first_item[1][-1:]), first_item and first_item[0],
            impact, intro,
        ),
        accent=_accent(), project=project, logo=_logo_url(), heading=extra.heading or title,
        bad_news=extra.bad_news, intro=intro, facts=facts, items=items, quote_label=extra.quote_label,
        quote=extra.quote, action_url=target, action_label=action,
        link_text=str(url) if extra.link_as_text and url and not target else '',
        note='\n'.join(value for value in (detail, extra.note) if value),
        reason=extra.reason, settings_url=settings_url, view_label=words['view'], off_label=words['off'],
        expired_label=words['expired'],
    )
    return text, html
