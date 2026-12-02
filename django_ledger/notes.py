"""
Django Ledger created by Miguel Sanda <msanda@arrobalytics.com>.
Copyright© EDMA Group Inc licensed under the GPLv3 Agreement.

Contributions to this module:
    * Miguel Sanda <msanda@arrobalytics.com>

Notes rendering.

Document notes are stored as plain text in the markdown_notes field. This module turns that text into HTML for the
page. The default renderer escapes everything and keeps line breaks as <br>. A site can point
DJANGO_LEDGER_NOTE_RENDERER at its own callable if it wants different formatting. Django Ledger itself does not
depend on a Markdown library.
"""

from __future__ import annotations

import logging
import re
import warnings
from collections.abc import Callable
from typing import Optional

from django.conf import settings as django_settings
from django.core.checks import Error, register
from django.core.exceptions import ImproperlyConfigured
from django.utils.html import escape
from django.utils.module_loading import import_string
from django.utils.safestring import SafeString, mark_safe

from django_ledger.models.deprecations import DjangoLedgerDeprecationWarning
from django_ledger.settings import DEFAULT_NOTE_RENDERER

logger = logging.getLogger('django_ledger.notes')

# Tags and comments, but not comparisons such as "qty <10 and >2".
HTML_IN_NOTES_PATTERN = re.compile(
    r'<(?:/?[A-Za-z][\w:-]*(?:\s[^<>]*)?/?|!--.*?--)>',
    re.DOTALL,
)

HTML_IN_NOTES_MESSAGE: str = (
    'Django Ledger found HTML in a stored note. Notes are plain text since 0.9.3.1, so the HTML is shown as '
    'literal text. Clean up the stored notes, or set DJANGO_LEDGER_NOTE_RENDERER to your own renderer. This '
    'warning is shown once per process.'
)

NOTE_RENDERER_SETTING_NAME: str = 'DJANGO_LEDGER_NOTE_RENDERER'

_RESOLVED_RENDERER_PATH: Optional[str] = None
_RESOLVED_RENDERER: Optional[Callable[[str], str]] = None


class PlainTextNoteRenderer:
    """
    The default notes renderer.

    It escapes the note, turns line breaks into <br>, and marks the result safe only after escaping. The first time
    it sees HTML in a note, it warns once per process: stored HTML now shows as literal text.
    """

    HTML_WARNING_ISSUED: bool = False

    @classmethod
    def reset_html_warning(cls) -> None:
        """
        Clears the once-per-process HTML warning so a test can expect it again.
        """
        cls.HTML_WARNING_ISSUED = False

    def render(self, text: str) -> SafeString:
        """
        Escapes the note and keeps line breaks as <br>. Warns once if the raw text looks like HTML.
        """
        if not self.HTML_WARNING_ISSUED and HTML_IN_NOTES_PATTERN.search(text):
            type(self).HTML_WARNING_ISSUED = True
            warnings.warn(HTML_IN_NOTES_MESSAGE, DjangoLedgerDeprecationWarning, stacklevel=3)
            logger.warning(HTML_IN_NOTES_MESSAGE)
        normalized = text.replace('\r\n', '\n')
        escaped = escape(normalized)
        return mark_safe(escaped.replace('\n', '<br>'))


PLAIN_TEXT_NOTE_RENDERER = PlainTextNoteRenderer()


def render_note_plain_text(text: str) -> str:
    """
    The default renderer. Escapes the note, turns line breaks into <br>, and marks the result safe only after
    escaping.
    """
    return PLAIN_TEXT_NOTE_RENDERER.render(text)


def get_configured_note_renderer_path() -> str:
    """
    Returns the dotted path from DJANGO_LEDGER_NOTE_RENDERER, or the default when the setting is unset or empty.
    """
    path = getattr(django_settings, NOTE_RENDERER_SETTING_NAME, None)
    if path is None or path == '':
        return DEFAULT_NOTE_RENDERER
    return path


def get_note_renderer() -> Callable[[str], str]:
    """
    Loads and caches the configured notes renderer. A path that cannot be imported, or a target that is not
    callable, raises ImproperlyConfigured and names the setting.
    """
    global _RESOLVED_RENDERER_PATH, _RESOLVED_RENDERER
    path = get_configured_note_renderer_path()
    if _RESOLVED_RENDERER is not None and _RESOLVED_RENDERER_PATH == path:
        return _RESOLVED_RENDERER
    try:
        renderer = import_string(path)
    except ImportError as error:
        raise ImproperlyConfigured(
            f'{NOTE_RENDERER_SETTING_NAME} is set to {path!r}, which could not be imported: {error}'
        ) from error
    if not callable(renderer):
        raise ImproperlyConfigured(
            f'{NOTE_RENDERER_SETTING_NAME} is set to {path!r}, which is not callable.'
        )
    _RESOLVED_RENDERER_PATH = path
    _RESOLVED_RENDERER = renderer
    return renderer


@register()
def check_note_renderer_setting(app_configs, **kwargs) -> list[Error]:
    """
    A system check that fails when DJANGO_LEDGER_NOTE_RENDERER cannot be imported or is not callable.
    """
    try:
        get_note_renderer()
    except ImproperlyConfigured as error:
        return [
            Error(
                str(error),
                id='django_ledger.E001',
                obj=NOTE_RENDERER_SETTING_NAME,
            )
        ]
    return []
