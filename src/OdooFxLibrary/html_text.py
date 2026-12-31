"""Two readings of an HTML page Odoo answers, the text a browser shows and the whole page unescaped.

Measured on Odoo 16 (2026-11-23, plan ``specs/rapport_pdf_odoo16.md``): the 403
page the ``website`` module renders for a record the user cannot read wraps
the refusal in the site's frame (menus, the name of the connected user) and
in scripts that carry session data. A value Odoo writes across inline
elements is whole only once the tags are gone, which an assertion on the
raw body misses; a value in a script or an attribute is only in the raw
body. An absence is therefore asserted on both readings.
"""

import re
from html import unescape
from html.parser import HTMLParser
from typing import Union

from robot.api.deco import keyword

HIDDEN_ELEMENTS = frozenset({"script", "style"})
BLOCK_ELEMENTS = frozenset({
    "address", "article", "aside", "blockquote", "body", "br", "caption", "dd", "details", "dialog",
    "div", "dl", "dt", "fieldset", "figcaption", "figure", "footer", "form", "h1", "h2", "h3", "h4",
    "h5", "h6", "head", "header", "hr", "html", "li", "main", "nav", "ol", "option", "p", "pre",
    "section", "summary", "table", "tbody", "td", "tfoot", "th", "thead", "title", "tr", "ul",
})
_HTML_BLANKS = re.compile(r"[ \t\n\r\f]+")


class _VisibleText(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.lines: list = [[]]
        self.hidden = 0

    def _break(self) -> None:
        if self.lines[-1]:
            self.lines.append([])

    def handle_starttag(self, tag, attrs):
        if tag in HIDDEN_ELEMENTS:
            self.hidden += 1
        elif tag in BLOCK_ELEMENTS:
            self._break()

    def handle_startendtag(self, tag, attrs):
        if tag in BLOCK_ELEMENTS:
            self._break()

    def handle_endtag(self, tag):
        if tag in HIDDEN_ELEMENTS:
            self.hidden = max(0, self.hidden - 1)
        elif tag in BLOCK_ELEMENTS:
            self._break()

    def handle_data(self, data):
        if not self.hidden:
            self.lines[-1].append(data)


def _html_as_text(html: Union[str, bytes, bytearray], keyword_name: str) -> str:
    if isinstance(html, (bytes, bytearray)):
        html = bytes(html).decode("utf-8", errors="replace")
    if not isinstance(html, str):
        raise AssertionError(f"{keyword_name} needs an HTML text or its bytes, not {type(html).__name__}")
    return html


def unescape_html(html: Union[str, bytes, bytearray]) -> str:
    """The whole of ``html`` with its entities and character references unescaped, nothing removed.

    Bytes are read as UTF-8. Fails when ``html`` is neither a text nor bytes,
    or when it holds nothing but blanks.
    """
    text = unescape(_html_as_text(html, "Get Unescaped Html"))
    if not text.strip():
        raise AssertionError(f"The HTML is empty ({len(text)} characters read): an absence asserted on it "
                             "would always pass")
    return text


def extract_html_text(html: Union[str, bytes, bytearray]) -> str:
    """The visible text of ``html``, one line per block element, blanks reduced within a line.

    Bytes are read as UTF-8 (an invalid sequence becomes U+FFFD). Fails when
    ``html`` is neither a text nor bytes, or when nothing visible is left.
    """
    html = _html_as_text(html, "Get Html Text")
    parser = _VisibleText()
    parser.feed(html)
    parser.close()
    lines = (_HTML_BLANKS.sub(" ", "".join(parts)).strip() for parts in parser.lines)
    text = "\n".join(line for line in lines if line)
    if not text:
        raise AssertionError(f"The HTML has no visible text ({len(html)} characters read): an absence "
                             "asserted on an empty text would always pass")
    return text


class OdooHtmlTextKeywords:
    """The HTML keywords of `OdooFxLibrary`, mixed into it."""

    @keyword("Get Html Text")
    def get_html_text(self, html: Union[str, bytes, bytearray]) -> str:
        """Return the text a browser shows of ``html``: tags, attributes, scripts and styles removed.

        ``html`` is a page Odoo answered, as a text or as bytes (the ``text``
        or the ``content`` of a response of `GET On Session`; bytes are read
        as UTF-8). The content of ``script`` and ``style`` elements goes,
        every tag goes with its attributes, entities and character references
        are unescaped, a block element (a paragraph, a cell, ``br``...) ends a
        line, and runs of blanks within a line become one space (a no-break
        space stays). A value Odoo writes across inline elements is whole
        again, which an assertion on the raw body misses; an attribute's value
        is not in the text, so an absence asserted on it says nothing of the
        attributes: `Get Unescaped Html` gives the other reading, the whole
        page. `Pdf Should Contain` and `Pdf Should Not Contain` accept
        the returned text. Fails when nothing visible is left, never an empty
        text on which an absence would pass.

        Example:
        | ${reply}=    `GET On Session`    restricted-web    /report/pdf/sale.report_saleorder/${quotation_id}    allow_redirects=${FALSE}    expected_status=any
        | Should Be Equal As Integers    ${reply.status_code}    403
        | ${text}=    `Get Html Text`    ${reply.text}
        | `Pdf Should Not Contain`    ${text}    ${quotation_name}
        | `Pdf Should Contain`    ${text}    sale.order
        """
        return extract_html_text(html)

    @keyword("Get Unescaped Html")
    def get_unescaped_html(self, html: Union[str, bytes, bytearray]) -> str:
        """Return the whole of ``html`` with its entities and character references unescaped, nothing removed.

        ``html`` is a page Odoo answered, as a text or as bytes (bytes are read
        as UTF-8). Tags, attributes, scripts and styles all stay: this is the
        reading where a value Odoo serves in a script, an attribute
        (``value``, ``title``, ``data-*``) or a style is found, which
        `Get Html Text` drops; a value written across inline elements is
        found by `Get Html Text` only, so an absence is asserted on both.
        `Pdf Should Contain` and `Pdf Should Not Contain` accept the returned
        text. Fails when the page holds nothing but blanks, never an empty
        text on which an absence would pass.

        Example:
        | ${reply}=    `GET On Session`    restricted-web    /report/pdf/sale.report_saleorder/${quotation_id}    allow_redirects=${FALSE}    expected_status=any
        | Should Be Equal As Integers    ${reply.status_code}    403
        | ${body}=    `Get Unescaped Html`    ${reply.text}
        | `Pdf Should Not Contain`    ${body}    ${quotation_name}
        | `Pdf Should Contain`    ${body}    sale.order
        """
        return unescape_html(html)
