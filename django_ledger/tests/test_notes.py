"""
Django Ledger created by Miguel Sanda <msanda@arrobalytics.com>.
Copyright© EDMA Group Inc licensed under the GPLv3 Agreement.

Contributions to this module:
    * Miguel Sanda <msanda@arrobalytics.com>

Tests for the notes renderer, the HTML-in-notes warning, and the detail-page XSS fixes.

The default renderer escapes notes and keeps line breaks. A site can point DJANGO_LEDGER_NOTE_RENDERER at its own
callable. A bad dotted path fails the system check and raises ImproperlyConfigured. Stored HTML is never rewritten;
the default renderer warns once per process when it sees it.
"""

from calendar import monthrange
from datetime import date, timedelta
import warnings
from typing import Optional

from django.core.checks import run_checks
from django.core.exceptions import ImproperlyConfigured
from django.template.defaultfilters import urlencode
from django.test import SimpleTestCase, override_settings
from django.utils.html import escape
from django.utils.safestring import SafeString

from django_ledger.io.io_core import get_localdate
from django_ledger.models import (
    BillModel,
    ClosingEntryModel,
    EstimateModel,
    InvoiceModel,
    PurchaseOrderModel,
)
from django_ledger.models.deprecations import DjangoLedgerDeprecationWarning
from django_ledger.models.mixins import MarkdownNotesMixIn, NotesMixIn
from django_ledger.notes import (
    HTML_IN_NOTES_MESSAGE,
    NOTE_RENDERER_SETTING_NAME,
    PlainTextNoteRenderer,
    get_note_renderer,
    render_note_plain_text,
)
from django_ledger.tests.test_views.base import DjangoLedgerViewTestCase

SCRIPT_NOTE: str = '<script>alert(1)</script>'
IMG_NOTE: str = '<img src=x onerror=alert(1)>'
JAVASCRIPT_LINK_NOTE: str = '[x](javascript:alert(1))'
TWO_LINE_NOTE: str = 'First line\nSecond line'
PLAIN_COMPARISON_NOTE: str = 'qty <10 and >2'
VENDOR_XSS_NAME: str = '"><script>alert(1)</script>'

CUSTOM_RENDERER_PATH: str = 'django_ledger.tests.test_notes.render_note_custom_marker'
MISSING_RENDERER_PATH: str = 'django_ledger.tests.test_notes.missing_renderer'
NON_CALLABLE_RENDERER_PATH: str = 'django_ledger.tests.test_notes.NON_CALLABLE_RENDERER'

CUSTOM_RENDERER_MARKER: str = 'custom-renderer-was-here'
NON_CALLABLE_RENDERER: str = 'not-a-function'


def render_note_custom_marker(text: str) -> str:
    """
    A test renderer that records the raw text it received and returns a plain marker string.
    """
    render_note_custom_marker.calls.append(text)
    return CUSTOM_RENDERER_MARKER


render_note_custom_marker.calls = []


class PlainTextRendererTest(SimpleTestCase):
    """
    The default renderer escapes HTML, keeps line breaks, and warns once when a note contains HTML.
    """

    def setUp(self) -> None:
        PlainTextNoteRenderer.reset_html_warning()

    def test_script_image_and_javascript_link_are_escaped(self) -> None:
        """
        Script tags, event handlers and javascript: links are escaped. A two-line note has one <br>.
        """
        self.assertEqual(render_note_plain_text(SCRIPT_NOTE), escape(SCRIPT_NOTE))
        self.assertNotIn(SCRIPT_NOTE, render_note_plain_text(SCRIPT_NOTE))
        self.assertEqual(render_note_plain_text(IMG_NOTE), escape(IMG_NOTE))
        self.assertNotIn(IMG_NOTE, render_note_plain_text(IMG_NOTE))
        rendered_link = render_note_plain_text(JAVASCRIPT_LINK_NOTE)
        self.assertEqual(rendered_link, escape(JAVASCRIPT_LINK_NOTE))
        self.assertNotIn('href="javascript:', rendered_link)
        self.assertEqual(render_note_plain_text(TWO_LINE_NOTE), 'First line<br>Second line')
        self.assertIsInstance(render_note_plain_text(TWO_LINE_NOTE), SafeString)

    def test_html_in_notes_warns_once_and_still_escapes(self) -> None:
        """
        Two notes that contain HTML produce exactly one DjangoLedgerDeprecationWarning and one log record. Both
        outputs are escaped.
        """
        with self.assertLogs('django_ledger.notes', 'WARNING') as log_capture:
            with warnings.catch_warnings(record=True) as recorded:
                warnings.simplefilter('always')
                first = render_note_plain_text(SCRIPT_NOTE)
                second = render_note_plain_text(IMG_NOTE)
        html_warnings = [
            item for item in recorded if issubclass(item.category, DjangoLedgerDeprecationWarning)
        ]
        self.assertEqual(first, escape(SCRIPT_NOTE))
        self.assertEqual(second, escape(IMG_NOTE))
        self.assertEqual(len(html_warnings), 1)
        self.assertEqual(str(html_warnings[0].message), HTML_IN_NOTES_MESSAGE)
        self.assertEqual(len(log_capture.records), 1)
        self.assertEqual(log_capture.records[0].getMessage(), HTML_IN_NOTES_MESSAGE)

    def test_plain_text_including_comparisons_does_not_warn(self) -> None:
        """
        A plain-text note, including comparisons such as qty <10 and >2, produces no warning and no log record.
        """
        with self.assertNoLogs('django_ledger.notes', 'WARNING'):
            with warnings.catch_warnings(record=True) as recorded:
                warnings.simplefilter('always')
                rendered = render_note_plain_text(PLAIN_COMPARISON_NOTE)
        html_warnings = [
            item for item in recorded if issubclass(item.category, DjangoLedgerDeprecationWarning)
        ]
        self.assertEqual(rendered, 'qty &lt;10 and &gt;2')
        self.assertEqual(html_warnings, [])

    def test_custom_renderer_does_not_trigger_the_default_warning(self) -> None:
        """
        A custom renderer set through override_settings never triggers the default renderer's warning, even when
        the note contains HTML.
        """
        render_note_custom_marker.calls = []
        PlainTextNoteRenderer.reset_html_warning()
        with override_settings(**{NOTE_RENDERER_SETTING_NAME: CUSTOM_RENDERER_PATH}):
            with self.assertNoLogs('django_ledger.notes', 'WARNING'):
                with warnings.catch_warnings(record=True) as recorded:
                    warnings.simplefilter('always')
                    rendered = get_note_renderer()(SCRIPT_NOTE)
        self.assertEqual(rendered, CUSTOM_RENDERER_MARKER)
        self.assertEqual(render_note_custom_marker.calls, [SCRIPT_NOTE])
        self.assertFalse(any(issubclass(item.category, DjangoLedgerDeprecationWarning) for item in recorded))


class NoteRendererSettingTest(SimpleTestCase):
    """
    The setting selects the default renderer, a custom callable, or fails clearly on a bad path.
    """

    def test_unset_none_and_empty_use_the_default_renderer(self) -> None:
        """
        With the setting unset, None or '', notes_display() uses the default escaped plain-text renderer.
        """
        document = InvoiceModel(markdown_notes=SCRIPT_NOTE)
        for value in (None, ''):
            with self.subTest(value=value):
                with override_settings(**{NOTE_RENDERER_SETTING_NAME: value}):
                    self.assertEqual(document.notes_display(), escape(SCRIPT_NOTE))
                    self.assertEqual(document.notes_html(), document.notes_display())
                    self.assertIs(get_note_renderer(), render_note_plain_text)

    def test_custom_renderer_receives_the_raw_text(self) -> None:
        """
        When the setting points at a test callable, that callable gets the raw note text.
        """
        render_note_custom_marker.calls = []
        document = InvoiceModel(markdown_notes=SCRIPT_NOTE)
        with override_settings(**{NOTE_RENDERER_SETTING_NAME: CUSTOM_RENDERER_PATH}):
            self.assertEqual(document.notes_display(), CUSTOM_RENDERER_MARKER)
        self.assertEqual(render_note_custom_marker.calls, [SCRIPT_NOTE])

    def test_empty_notes_never_call_the_renderer(self) -> None:
        """
        Missing, empty or whitespace-only notes return an empty string without calling the renderer.
        """
        render_note_custom_marker.calls = []
        with override_settings(**{NOTE_RENDERER_SETTING_NAME: CUSTOM_RENDERER_PATH}):
            for notes in (None, '', '   '):
                with self.subTest(notes=notes):
                    self.assertEqual(InvoiceModel(markdown_notes=notes).notes_display(), '')
        self.assertEqual(render_note_custom_marker.calls, [])

    def test_bad_path_raises_and_fails_the_system_check(self) -> None:
        """
        A dotted path that cannot be imported raises ImproperlyConfigured naming the setting, and manage.py check
        reports the same error.
        """
        with override_settings(**{NOTE_RENDERER_SETTING_NAME: MISSING_RENDERER_PATH}):
            with self.assertRaises(ImproperlyConfigured) as raised:
                get_note_renderer()
            self.assertIn(NOTE_RENDERER_SETTING_NAME, str(raised.exception))
            self.assertIn(MISSING_RENDERER_PATH, str(raised.exception))
            errors = run_checks()
        setting_errors = [error for error in errors if getattr(error, 'id', None) == 'django_ledger.E001']
        self.assertEqual(len(setting_errors), 1)
        self.assertIn(NOTE_RENDERER_SETTING_NAME, setting_errors[0].msg)
        self.assertIn(MISSING_RENDERER_PATH, setting_errors[0].msg)

    def test_non_callable_path_fails_the_system_check(self) -> None:
        """
        A path that imports but is not callable also fails the system check and names the setting.
        """
        with override_settings(**{NOTE_RENDERER_SETTING_NAME: NON_CALLABLE_RENDERER_PATH}):
            with self.assertRaises(ImproperlyConfigured) as raised:
                get_note_renderer()
            self.assertIn(NOTE_RENDERER_SETTING_NAME, str(raised.exception))
            errors = run_checks()
        setting_errors = [error for error in errors if getattr(error, 'id', None) == 'django_ledger.E001']
        self.assertEqual(len(setting_errors), 1)

    def test_mixin_alias_is_the_same_class(self) -> None:
        """
        MarkdownNotesMixIn is kept as a silent alias of NotesMixIn.
        """
        self.assertIs(MarkdownNotesMixIn, NotesMixIn)


class NotesDetailPageXSSTest(DjangoLedgerViewTestCase):
    """
    Script tags, event handlers and javascript: links in notes show as literal escaped text on each detail page.
    The bill and invoice PDF links URL-encode the report subtitle so a name cannot break out of the href.
    """

    def setUp(self) -> None:
        super().setUp()
        self.entity = self.get_entity()
        PlainTextNoteRenderer.reset_html_warning()

    def _closing_entry(self) -> Optional[ClosingEntryModel]:
        existing = self.entity.closingentrymodel_set.order_by('-closing_date').first()
        if existing is not None:
            return existing
        bill = BillModel.objects.for_entity(self.entity).order_by('date_draft').first()
        if bill and bill.date_draft:
            closing_date: date = bill.date_draft
        else:
            closing_date = get_localdate() - timedelta(days=30)
        last_day = monthrange(closing_date.year, closing_date.month)[1]
        try:
            closing_entry, _ = self.entity.close_entity_books(
                closing_date=closing_date.replace(day=last_day),
                force_update=True,
                post_closing_entry=False,
            )
        except Exception:
            return None
        return closing_entry

    def _detail_pages(self) -> list[tuple[str, object, str, dict]]:
        pages: list[tuple[str, object, str, dict]] = []
        bill = BillModel.objects.for_entity(self.entity).first()
        invoice = InvoiceModel.objects.for_entity(self.entity).first()
        purchase_order = PurchaseOrderModel.objects.for_entity(self.entity).first()
        estimate = EstimateModel.objects.for_entity(self.entity).first()
        closing_entry = self._closing_entry()
        if bill is not None:
            pages.append(('bill', bill, 'bill-detail', {'bill_pk': bill.uuid}))
        if invoice is not None:
            pages.append(('invoice', invoice, 'invoice-detail', {'invoice_pk': invoice.uuid}))
        if purchase_order is not None:
            pages.append(('purchase_order', purchase_order, 'po-detail', {'po_pk': purchase_order.uuid}))
        if estimate is not None:
            pages.append(('estimate', estimate, 'customer-estimate-detail', {'ce_pk': estimate.uuid}))
        if closing_entry is not None:
            pages.append(
                ('closing_entry', closing_entry, 'closing-entry-detail', {'closing_entry_pk': closing_entry.uuid})
            )
        return pages

    def test_detail_pages_escape_script_image_and_javascript_notes(self) -> None:
        """
        On each of the five detail pages, a script tag, an image event handler and a javascript: link render as
        escaped text. The response does not contain a live <script> tag, onerror= or href="javascript:.
        """
        pages = self._detail_pages()
        self.assertEqual({name for name, *_ in pages}, {'bill', 'invoice', 'purchase_order', 'estimate', 'closing_entry'})
        payloads = (SCRIPT_NOTE, IMG_NOTE, JAVASCRIPT_LINK_NOTE, TWO_LINE_NOTE)
        for name, document, url_name, extra in pages:
            for notes in payloads:
                with self.subTest(page=name, notes=notes):
                    document.markdown_notes = notes
                    document.save(update_fields=['markdown_notes'])
                    response = self.assert_get_ok(self.reverse_entity(url_name, **extra))
                    content = response.content.decode()
                    # The site layout has its own <script> tags and javascript: UI hooks. The note itself must
                    # not appear as live markup: no injected script tag, image handler, or javascript:alert link.
                    self.assertNotIn(SCRIPT_NOTE, content)
                    self.assertNotIn(IMG_NOTE, content)
                    self.assertNotIn('href="javascript:alert', content)
                    if notes == TWO_LINE_NOTE:
                        self.assertIn('First line<br>Second line', content)
                    else:
                        self.assertIn(escape(notes), content)

    def test_bill_and_invoice_pdf_links_urlencode_the_subtitle(self) -> None:
        """
        A vendor or customer name with a quote and a script tag is URL-encoded in the report_subtitle query string
        and cannot close the href attribute.
        """
        # PDF links only render on approved, paid or void documents (is_active).
        bill = (
            BillModel.objects.for_entity(self.entity)
            .select_related('vendor')
            .filter(
                bill_status__in=(
                    BillModel.BILL_STATUS_APPROVED,
                    BillModel.BILL_STATUS_PAID,
                    BillModel.BILL_STATUS_VOID,
                )
            )
            .first()
        )
        invoice = (
            InvoiceModel.objects.for_entity(self.entity)
            .select_related('customer')
            .filter(
                invoice_status__in=(
                    InvoiceModel.INVOICE_STATUS_APPROVED,
                    InvoiceModel.INVOICE_STATUS_PAID,
                    InvoiceModel.INVOICE_STATUS_VOID,
                )
            )
            .first()
        )
        if bill is None or invoice is None:
            self.skipTest('Need an active bill and invoice in the fixture data')

        bill.vendor.vendor_name = VENDOR_XSS_NAME
        bill.vendor.save(update_fields=['vendor_name'])
        invoice.customer.customer_name = VENDOR_XSS_NAME
        invoice.customer.save(update_fields=['customer_name'])
        bill.refresh_from_db()
        invoice.refresh_from_db()

        bill_response = self.assert_get_ok(self.reverse_entity('bill-detail', bill_pk=bill.uuid))
        invoice_response = self.assert_get_ok(self.reverse_entity('invoice-detail', invoice_pk=invoice.uuid))
        bill_html = bill_response.content.decode()
        invoice_html = invoice_response.content.decode()

        encoded_bill = urlencode(bill.generate_descriptive_title())
        encoded_invoice = urlencode(invoice.generate_descriptive_title())
        self.assertIn(f'report_subtitle={encoded_bill}', bill_html)
        self.assertIn(f'report_subtitle={encoded_invoice}', invoice_html)
        self.assertNotIn(f'report_subtitle={bill.generate_descriptive_title()}', bill_html)
        self.assertNotIn('"><script>alert(1)</script>', bill_html)
        self.assertNotIn('"><script>alert(1)</script>', invoice_html)
