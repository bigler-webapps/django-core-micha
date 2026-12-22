"""HTML of the notification e-mails: table layout with inline styles, also for Outlook.

All values arrive as plain text and are escaped here; URLs arrive already checked.
"""
import colorsys
from html import escape


FONT = "-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Helvetica,Arial,sans-serif"
BAD_BAND, BAD_BAND_DARK = "#8E2A22", "#6E241D"
_TABLE = '<table role="presentation" cellpadding="0" cellspacing="0" border="0"'
_DARK_CARD = "#1E252A"


def _rgb(color):
    return [int(color[i:i + 2], 16) for i in (1, 3, 5)]


def _hex(channels):
    return "#" + "".join(f"{round(value):02X}" for value in channels)


def luminance(color) -> float:
    linear = [
        c / 12.92 if c <= .04045 else ((c + .055) / 1.055) ** 2.4
        for c in (value / 255 for value in _rgb(color))
    ]
    return sum(a * b for a, b in zip(linear, (.2126, .7152, .0722)))


def _darken(color, factor=.77):
    return _hex([value * factor for value in _rgb(color)])


def _lighten_for_dark_card(color):
    """Keep the hue, slightly less saturated, and raise the lightness until it reads well on the dark card."""
    hue, lightness, saturation = colorsys.rgb_to_hls(*(value / 255 for value in _rgb(color)))
    for step in range(101):
        channels = colorsys.hls_to_rgb(hue, min(lightness + step / 100, 1), saturation * .8)
        light = _hex([value * 255 for value in channels])
        if (luminance(light) + .05) / (luminance(_DARK_CARD) + .05) >= 6.5:
            break
    return light


def _text(value):
    return escape(str(value)).replace("\r\n", "\n").replace("\n", "<br>")


def _attr(value):
    return escape(str(value), quote=True)


def _rows(rows):
    return f'{_TABLE} width="100%" style="border-collapse:separate;">{rows}</table>'


def _style(accent):
    dark_band, light = _darken(accent), _lighten_for_dark_card(accent)
    return (
        "<style>body{margin:0;padding:0}"
        "@media (max-width:480px){.pad{padding-left:20px!important;padding-right:20px!important}"
        ".footpad{padding-left:28px!important;padding-right:20px!important}"
        ".h1{font-size:24px!important;line-height:30px!important}}"
        "@media (prefers-color-scheme:dark){.page{background:#14181B!important;color:#E6EBEF!important}"
        f".card{{background:{_DARK_CARD}!important;color:#E6EBEF!important}}"
        ".sub,.link,s{color:#AAB5BF!important}.line{border-color:#333D44!important}"
        ".soft{background:#283137!important}"
        f".btn{{background:{light}!important}}.btna{{color:#14181B!important}}.act{{color:{light}!important}}"
        f".band{{background:{dark_band}!important}}.band.bad{{background:{BAD_BAND_DARK}!important}}}}</style>"
    )


def _head(accent, project, heading, logo, bad_news):
    band = BAD_BAND if bad_news else accent
    image = (
        f'<td style="padding-right:12px;" valign="middle"><img src="{_attr(logo)}" width="40" height="40" alt="" '
        'style="display:block;border:0;border-radius:20px;background:#fff;"></td>'
    ) if logo else ""
    brand = (
        f'{_TABLE}><tr>{image}<td valign="middle" style="color:#ffffff;font-size:16px;line-height:22px;'
        f'font-weight:600;">{_text(project)}</td></tr></table>'
    )
    return (
        f'<td class="pad band{" bad" if bad_news else ""}" bgcolor="{band}" style="background:{band};'
        'padding:24px 28px 26px;border-radius:12px 12px 0 0;">'
        + _rows(
            f"<tr><td>{brand}</td></tr>"
            '<tr><td class="h1" style="padding-top:28px;color:#ffffff;font-size:28px;line-height:35px;'
            f'font-weight:600;">{_text(heading)}</td></tr>'
        )
        + "</td>"
    )


def _facts(facts, expired_label):
    rows = ""
    for label, value, struck in facts:
        shown = f'<s style="font-weight:400;" title="{_attr(expired_label)}">{_text(value)}</s>' if struck else _text(value)
        rows += (
            '<tr><td class="sub line" width="108" valign="top" style="border-top:1px solid #E2E2E0;'
            f'padding:11px 12px 11px 0;color:#5F5F5F;font-size:16px;line-height:22px;">{_text(label)}</td>'
            '<td class="line" valign="top" style="border-top:1px solid #E2E2E0;padding:11px 0;font-size:16px;'
            f'line-height:22px;font-weight:600;">{shown}</td></tr>'
        )
    return (
        f'{_TABLE} width="100%" class="line" style="border-collapse:separate;'
        f'border-bottom:1px solid #E2E2E0;">{rows}</table>'
    )


def _items(items, accent, view_label):
    rows = ""
    for name, lines, url in items:
        details = "<br>".join(_text(line) for line in lines)
        details = f'<br><span class="sub" style="color:#5F5F5F;">{details}</span>' if details else ""
        link = (
            f'<a class="act" href="{_attr(url)}" style="color:{accent};font-size:16px;line-height:44px;'
            f'font-weight:600;text-decoration:underline;white-space:nowrap;">{_text(view_label)}</a>'
        ) if url else ""
        rows += (
            '<tr><td class="line" valign="top" style="border-top:1px solid #E2E2E0;padding:15px 0;font-size:16px;'
            f'line-height:23px;"><strong style="font-weight:600;">{_text(name)}</strong>{details}</td>'
            '<td class="line" align="right" valign="middle" style="border-top:1px solid #E2E2E0;'
            f'padding:15px 0 15px 12px;">{link}</td></tr>'
        )
    return (
        f'{_TABLE} width="100%" class="line" style="border-collapse:separate;'
        f'border-bottom:1px solid #E2E2E0;">{rows}</table>'
    )


def _quote(label, quote):
    heading = (
        f'<span class="sub" style="color:#5F5F5F;font-size:14px;line-height:20px;">{_text(label)}</span><br>'
    ) if label else ""
    return (
        f'{_TABLE} width="100%" class="soft" bgcolor="#F4F3F1" style="border-collapse:separate;background:#F4F3F1;'
        'border-radius:8px;"><tr><td style="padding:14px 16px;font-size:16px;line-height:24px;">'
        f"{heading}{_text(quote)}</td></tr></table>"
    )


def _button(url, label, accent):
    return (
        f'{_TABLE} style="border-collapse:separate;"><tr><td class="btn" bgcolor="{accent}" '
        f'style="background:{accent};border-radius:8px;mso-padding-alt:13px 24px;">'
        f'<a class="btna" href="{_attr(url)}" style="display:inline-block;padding:13px 24px;color:#ffffff;'
        'font-size:16px;line-height:20px;font-weight:600;text-decoration:none;border-radius:8px;">'
        f"{_text(label)}</a></td></tr></table>"
    )


def _row(content, padding, extra="", css=""):
    css = f' class="{css}"' if css else ""
    return f'<tr><td{css} style="padding-top:{padding}px;{extra}">{content}</td></tr>'


def document(
    *, language, subject, preview, accent, project, logo, heading, bad_news, intro, facts, items, quote_label,
    quote, action_url, action_label, link_text, note, reason, settings_url, view_label, off_label,
    expired_label,
) -> str:
    content = ""
    if intro:
        content += _row(_text(intro), 0, "font-size:16px;line-height:24px;")
    if facts:
        content += _row(_facts(facts, expired_label), 22)
    if items:
        content += _row(_items(items, accent, view_label), 20)
    if quote:
        content += _row(_quote(quote_label, quote), 20)
    if action_url:
        content += _row(_button(action_url, action_label, accent), 24)
    if link_text:
        content += _row(_text(link_text), 24, "font-size:14px;line-height:21px;word-break:break-all;")
    if note:
        content += _row(_text(note), 20, "color:#5F5F5F;font-size:14px;line-height:21px;", "sub")
    off = (
        f' <a class="link" href="{_attr(settings_url)}" style="color:#5F5F5F;text-decoration:underline;'
        f'white-space:nowrap;">{_text(off_label)}</a>'
    ) if settings_url else ""
    footer = (
        '<tr><td class="footpad" style="padding:20px 40px 36px;">'
        + _rows(
            '<tr><td class="sub" style="color:#5F5F5F;font-size:14px;line-height:21px;">'
            f"{_text(reason)}{off}</td></tr>"
        )
        + "</td></tr>"
    ) if reason or settings_url else '<tr><td style="padding:0 0 36px;"></td></tr>'
    card = _rows(
        f"<tr>{_head(accent, project, heading, logo, bad_news)}</tr>"
        '<tr><td class="pad card" bgcolor="#ffffff" style="background:#ffffff;padding:24px 28px 28px;'
        f'border-radius:0 0 12px 12px;">{_rows(content)}</td></tr>'
    )
    return (
        f'<!doctype html><html lang="{_attr(language)}"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        '<meta name="color-scheme" content="light dark">'
        f"<title>{escape(str(subject))}</title>{_style(accent)}</head>"
        '<body class="page" style="margin:0;background:#F4F3F1;color:#1B1B1B;'
        f'font-family:{FONT};font-size:16px;line-height:24px;">'
        f'<div style="display:none;max-height:0;overflow:hidden;">{escape(preview)}</div>'
        f'{_TABLE} class="page" width="100%" bgcolor="#F4F3F1" style="background:#F4F3F1;"><tr><td align="center">'
        '<!--[if mso]><table role="presentation" width="560" cellpadding="0" cellspacing="0" border="0"><tr><td><![endif]-->'
        f'{_TABLE} width="100%" style="border-collapse:separate;max-width:560px;text-align:left;'
        f'overflow-wrap:anywhere;"><tr><td style="padding:24px 12px 0;">{card}</td></tr>{footer}</table>'
        "<!--[if mso]></td></tr></table><![endif]-->"
        "</td></tr></table></body></html>"
    )
