"""Pure logic: does the page still show the language the server answers for the session now?

A language given to the user by RPC (or any change made behind the page's
back) is not applied to the page already open: it keeps writing numbers and
dates in the language it was loaded with, until it is reloaded. Reading a
date or typing a number with the formats of the new language then gives a
wrong value without any error (measured on Odoo 20: ``2027-10-01`` read for
``2027-01-10``). The language the page was loaded with is read where each
series keeps it: the root element (Odoo 20), the localization of the module
loader (Odoo 19 and 20), the user service of the web client (Odoo 16).
"""

from typing import Optional

PAGE_LANGUAGE = (
    "() => { const first = (...reads) => { for (const read of reads) { try { const value = read(); "
    "if (value) { return String(value); } } catch (error) { } } return ''; }; "
    "return first("
    "() => document.documentElement.lang, "
    "() => odoo.loader.modules.get('@web/core/l10n/localization').localization.code, "
    "() => odoo.__WOWL_DEBUG__.root.env.services.user.lang); }"
)


def _normalized(code: str) -> str:
    return str(code or "").replace("_", "-").strip().lower()


def stale_language_message(page_language: str, session_language: str) -> Optional[str]:
    """The refusal to raise when the page shows another language than the session's, ``None`` otherwise.

    A page that declares no language is not judged: see `unread_language_message`."""
    if not _normalized(page_language) or _normalized(page_language) == _normalized(session_language):
        return None
    return (f"The page shows the language {page_language!r} but the web session now answers "
            f"{session_language!r}: its numbers and dates are still written in the first. "
            "Reload the page (`Reload` of Browser) before reading or typing them")


def unread_language_message(page_language: str, session_language: str) -> Optional[str]:
    """The warning to log when the page declares its language nowhere, ``None`` otherwise.

    Without it the guard above is inert in silence, as it was on Odoo 16 and 19 at first."""
    if _normalized(page_language):
        return None
    return (f"The page declares its language nowhere this library looks: numbers and dates are read and typed in the "
            f"one of the session, {session_language!r}, without checking that the page shows it. Said once per run")
