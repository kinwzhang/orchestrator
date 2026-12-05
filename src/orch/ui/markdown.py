"""Safe Markdown presentation for the local UI.

Uses markdown-it-py with raw HTML disabled, then renders its validated token
tree into DOM-ready markup with every text value escaped. Links are limited to
http/https and local anchors; images and executable, file, data or javascript
links never become active. This is presentation only, never a workflow
authority.
"""

from __future__ import annotations

import html
from urllib.parse import urlparse

from markdown_it import MarkdownIt

_RENDERER = MarkdownIt("commonmark", {"html": False, "linkify": False}).enable("table")


def _safe_href(href: str) -> str | None:
    value = html.unescape(href).strip()
    if value.startswith("#"):
        return value
    parsed = urlparse(value)
    if parsed.scheme.lower() in {"http", "https"} and parsed.netloc:
        return value
    return None


def _escaped_children(token) -> str:
    parts = []
    link_safe: list[bool] = []
    for child in token.children or []:
        if child.type == "text":
            parts.append(html.escape(child.content))
        elif child.type == "code_inline":
            parts.append("<code>" + html.escape(child.content) + "</code>")
        elif child.type == "softbreak":
            parts.append("\n")
        elif child.type == "hardbreak":
            parts.append("<br>")
        elif child.type in {"html_inline", "image"}:
            parts.append(html.escape(child.content))
        elif child.type == "link_open":
            href = _safe_href(child.attrGet("href") or "")
            link_safe.append(bool(href))
            parts.append(
                f'<a href="{html.escape(href)}" rel="noopener noreferrer">'
                if href else "<span>")
        elif child.type == "link_close":
            parts.append("</a>" if link_safe and link_safe.pop() else "</span>")
        elif child.type == "strong_open":
            parts.append("<strong>")
        elif child.type == "strong_close":
            parts.append("</strong>")
        elif child.type == "em_open":
            parts.append("<em>")
        elif child.type == "em_close":
            parts.append("</em>")
        elif child.type == "s_open":
            parts.append("<s>")
        elif child.type == "s_close":
            parts.append("</s>")
        else:
            parts.append(html.escape(child.content))
    return "".join(parts)


def _render_tokens(tokens) -> str:
    output: list[str] = []
    list_stack: list[str] = []
    paragraph: list[str] = []
    row: list[str] = []
    cell: list[str] = []
    in_cell = False
    heading_level: str | None = None

    def flush_paragraph() -> None:
        if paragraph:
            rendered = "".join(paragraph)
            if heading_level is not None:
                output.append(rendered)
            else:
                output.append("<p>" + rendered + "</p>")
            paragraph.clear()

    for token in tokens:
        kind = token.type
        if kind == "paragraph_open":
            paragraph.clear()
        elif kind == "paragraph_close":
            flush_paragraph()
        elif kind == "inline":
            if in_cell:
                cell.append(_escaped_children(token))
            else:
                paragraph.append(_escaped_children(token))
        elif kind == "heading_open":
            flush_paragraph()
            heading_level = (
                token.tag if token.tag in {"h1", "h2", "h3", "h4", "h5", "h6"} else "h2")
            paragraph.append(f"<{heading_level}>")
        elif kind == "heading_close":
            rendered = "".join(paragraph)
            level = heading_level or "h2"
            if rendered:
                output.append(rendered + f"</{level}>")
            paragraph.clear()
            heading_level = None
        elif kind == "fence" or kind == "code_block":
            flush_paragraph()
            output.append("<pre><code>" + html.escape(token.content) + "</code></pre>")
        elif kind == "blockquote_open":
            flush_paragraph()
            output.append("<blockquote>")
        elif kind == "blockquote_close":
            output.append("</blockquote>")
        elif kind in {"bullet_list_open", "ordered_list_open"}:
            flush_paragraph()
            tag = "ul" if kind.startswith("bullet") else "ol"
            list_stack.append(tag)
            output.append(f"<{tag}>")
        elif kind in {"bullet_list_close", "ordered_list_close"}:
            tag = list_stack.pop() if list_stack else "ul"
            output.append(f"</{tag}>")
        elif kind == "list_item_open":
            output.append("<li>")
        elif kind == "list_item_close":
            output.append("</li>")
        elif kind == "hr":
            output.append("<hr>")
        elif kind == "table_open":
            flush_paragraph()
            output.append("<table>")
        elif kind == "table_close":
            output.append("</table>")
        elif kind == "thead_open":
            output.append("<thead>")
        elif kind == "thead_close":
            output.append("</thead>")
        elif kind == "tbody_open":
            output.append("<tbody>")
        elif kind == "tbody_close":
            output.append("</tbody>")
        elif kind == "tr_open":
            row = []
        elif kind == "tr_close":
            output.append("<tr>" + "".join(row) + "</tr>")
        elif kind in {"th_open", "td_open"}:
            in_cell = True
            cell = []
        elif kind in {"th_close", "td_close"}:
            in_cell = False
            tag = "th" if kind == "th_close" else "td"
            row.append(f"<{tag}>" + "".join(cell) + f"</{tag}>")
        elif kind == "html_block":
            flush_paragraph()
            output.append("<pre><code>" + html.escape(token.content) + "</code></pre>")
        elif kind == "image":
            output.append(html.escape(token.content))
        elif kind == "html_inline":
            paragraph.append(html.escape(token.content))
    flush_paragraph()
    return "".join(output)


def render_markdown(text: str) -> str:
    """Render untrusted Markdown to a safe HTML fragment."""
    if not isinstance(text, str):
        raise TypeError("Markdown input must be text")
    return _render_tokens(_RENDERER.parse(text))
