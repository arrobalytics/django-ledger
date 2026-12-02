"""
Characterization tests for how Django Ledger renders document notes.

Bills, invoices, purchase orders, estimates, closing entries and receipts keep free-text notes in the markdown_notes
field from NotesMixIn (still imported as MarkdownNotesMixIn). notes_display() and its notes_html() alias turn those
notes into escaped plain text through the default DJANGO_LEDGER_NOTE_RENDERER, and the notes card prints that output
with autoescaping on.

These tests were first written against the old Markdown renderer. 0.9.3.1 is an intended change: HTML and Markdown
syntax now show as literal text, and script tags are escaped. The six models, empty notes, the card title, the
placeholder, and the card_1-only style are unchanged.

All model instances are built in memory and never saved, so no database is needed.
"""

from django.apps import apps
from django.template.loader import render_to_string
from django.test import SimpleTestCase

from django_ledger.models import (
    BillModel,
    ClosingEntryModel,
    EstimateModel,
    InvoiceModel,
    PurchaseOrderModel,
    ReceiptModel,
)
from django_ledger.models.mixins import MarkdownNotesMixIn, NotesMixIn

APP_LABEL: str = 'django_ledger'
NOTES_CARD_TEMPLATE: str = 'django_ledger/includes/card_markdown.html'
NOTES_CARD_STYLE: str = 'card_1'
NO_NOTES_PLACEHOLDER: str = 'No available notes to display...'

NOTES_MODELS: tuple[type[NotesMixIn], ...] = (
    BillModel,
    ClosingEntryModel,
    EstimateModel,
    InvoiceModel,
    PurchaseOrderModel,
    ReceiptModel,
)

EMPTY_NOTES: tuple[str | None, ...] = (None, '', '   ')

PLAIN_TEXT_CASES: tuple[tuple[str, str], ...] = (
    ('Pay within 30 days.', 'Pay within 30 days.'),
    ('**Net 30**', '**Net 30**'),
    ('_Thank you_', '_Thank you_'),
    (
        '# Terms\n\n- Net 30\n- 2% early payment',
        '# Terms<br><br>- Net 30<br>- 2% early payment',
    ),
    ('First line\nSecond line', 'First line<br>Second line'),
    ('[Portal](https://example.com/pay)', '[Portal](https://example.com/pay)'),
    ('Rate < 5% & rising', 'Rate &lt; 5% &amp; rising'),
)

RAW_HTML_NOTE: str = '<b onclick="alert(1)">Paid</b>'
SCRIPT_NOTE: str = '<script>alert(1)</script>'
ESCAPED_SCRIPT_NOTE: str = '&lt;script&gt;alert(1)&lt;/script&gt;'
ESCAPED_RAW_HTML_NOTE: str = '&lt;b onclick=&quot;alert(1)&quot;&gt;Paid&lt;/b&gt;'


class NotesModelMixIn:
    """
    Builds unsaved document models that carry notes, one per model that uses NotesMixIn.
    """

    def make_document(self, model_class: type[NotesMixIn], notes: str | None) -> NotesMixIn:
        """
        Returns an unsaved instance of the given model with its markdown_notes set to the given text.
        """
        return model_class(markdown_notes=notes)


class NotesHTMLTest(NotesModelMixIn, SimpleTestCase):
    """
    Pins what notes_display() and notes_html() return for common kinds of note text, on every model that has notes.
    """

    def test_models_with_notes_are_the_expected_set(self) -> None:
        """
        Exactly these six concrete models get notes from NotesMixIn. The MarkdownNotesMixIn name is the same class.
        """
        models_with_notes = {
            model for model in apps.get_app_config(APP_LABEL).get_models() if issubclass(model, NotesMixIn)
        }
        self.assertEqual(models_with_notes, set(NOTES_MODELS))
        self.assertIs(MarkdownNotesMixIn, NotesMixIn)

    def test_missing_or_blank_notes_render_as_empty_string(self) -> None:
        """
        No notes, an empty string and whitespace-only notes all render as an empty string.
        """
        for model_class in NOTES_MODELS:
            for notes in EMPTY_NOTES:
                with self.subTest(model=model_class.__name__, notes=notes):
                    document = self.make_document(model_class, notes)
                    self.assertEqual(document.notes_display(), '')
                    self.assertEqual(document.notes_html(), '')

    def test_notes_are_escaped_plain_text(self) -> None:
        """
        Intended change in 0.9.3.1: notes are escaped plain text. Markdown syntax stays visible, line breaks become
        <br>, and stray angle brackets and ampersands are escaped. notes_html() returns the same value.
        """
        for model_class in NOTES_MODELS:
            for notes, expected_html in PLAIN_TEXT_CASES:
                with self.subTest(model=model_class.__name__, notes=notes):
                    document = self.make_document(model_class, notes)
                    self.assertEqual(document.notes_display(), expected_html)
                    self.assertEqual(document.notes_html(), expected_html)

    def test_raw_html_in_notes_is_escaped(self) -> None:
        """
        Intended change in 0.9.3.1: HTML typed into notes, including script tags and event handlers, is escaped.
        """
        for model_class in NOTES_MODELS:
            with self.subTest(model=model_class.__name__):
                self.assertEqual(self.make_document(model_class, SCRIPT_NOTE).notes_display(), ESCAPED_SCRIPT_NOTE)
                self.assertEqual(self.make_document(model_class, RAW_HTML_NOTE).notes_display(), ESCAPED_RAW_HTML_NOTE)


class NotesCardTemplateTest(NotesModelMixIn, SimpleTestCase):
    """
    Pins how the notes card shows rendered notes. card_markdown.html is still the wrapper used by older templates.
    """

    def render_card(self, notes: str, title: str | None = None) -> str:
        """
        Renders the notes card the same way older detail pages included card_markdown.html, and returns the HTML.
        """
        return render_to_string(
            NOTES_CARD_TEMPLATE,
            {'style': NOTES_CARD_STYLE, 'title': title, 'notes_html': notes},
        )

    def test_card_shows_placeholder_when_there_are_no_notes(self) -> None:
        """
        With empty notes, the card shows the "no notes" placeholder.
        """
        html = self.render_card(notes='')
        self.assertIn(NO_NOTES_PLACEHOLDER, html)

    def test_card_uses_given_title(self) -> None:
        """
        The card header shows the title the page passes in.
        """
        html = self.render_card(notes='Hello', title='Invoice Notes')
        self.assertIn('Invoice Notes', html)

    def test_card_prints_escaped_notes(self) -> None:
        """
        Intended change in 0.9.3.1: the card prints escaped plain text, not Markdown HTML.
        """
        notes = self.make_document(InvoiceModel, '**Net 30**').notes_display()
        html = self.render_card(notes=notes)
        self.assertIn('**Net 30**', html)
        self.assertNotIn('<strong>Net 30</strong>', html)
        self.assertNotIn(NO_NOTES_PLACEHOLDER, html)

    def test_card_escapes_raw_html_from_notes(self) -> None:
        """
        Intended change in 0.9.3.1: a script tag typed into notes is escaped on the page.
        """
        notes = self.make_document(BillModel, SCRIPT_NOTE).notes_display()
        html = self.render_card(notes=notes)
        self.assertIn(ESCAPED_SCRIPT_NOTE, html)
        self.assertNotIn(SCRIPT_NOTE, html)

    def test_card_renders_nothing_for_other_styles(self) -> None:
        """
        The include only renders for the card_1 style. Any other style produces no markup.
        """
        html = render_to_string(NOTES_CARD_TEMPLATE, {'style': 'card_2', 'notes_html': '<p>Hello</p>'})
        self.assertEqual(html.strip(), '')
