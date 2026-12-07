"""
Characterization tests for the currency symbol on bill and invoice update pages, and for the import-job transaction tables.

DJANGO_LEDGER_CURRENCY_SYMBOL (default $) and DJANGO_LEDGER_SPACED_CURRENCY_SYMBOL are read once at import in
django_ledger.settings. The currency_symbol template tag returns that symbol, with a trailing space when spaced is
passed or the spaced setting is on. These tests pin how that symbol shows up today on the bill and invoice update
pages and in the import-job pending and imported tables.

The fixtures use fixed dates, amounts and slugs, and no random data, so every run builds the same records.
"""

import re
from datetime import date
from decimal import Decimal
from html.parser import HTMLParser
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.base_user import AbstractBaseUser
from django.middleware.csrf import get_token
from django.template import RequestContext, Template
from django.test import RequestFactory, SimpleTestCase, TestCase
from django.urls import reverse
from django.utils.formats import number_format

from django_ledger.io.roles import INCOME_OPERATIONAL
from django_ledger.models import (
    AccountModel,
    BankAccountModel,
    BillModel,
    CustomerModel,
    EntityModel,
    ImportJobModel,
    InvoiceModel,
    StagedTransactionModel,
    VendorModel,
)
from django_ledger.templatetags import django_ledger as tag_module
from django_ledger.templatetags.django_ledger import currency_symbol

USERNAME: str = 'currency-symbol-user'
PASSWORD: str = 'currency-symbol-password'
ENTITY_NAME: str = 'Currency Symbol Company'
ENTITY_SLUG: str = 'currency-symbol-company'
VENDOR_NAME: str = 'Paper Supplier'
CUSTOMER_NAME: str = 'Harbor Studio'
BANK_ACCOUNT_NAME: str = 'Operating Checking'
JOB_DESCRIPTION: str = 'November bank statement'
DRAFT_DATE: date = date(2026, 11, 2)

AMOUNT_DUE: Decimal = Decimal('1234.56')
AMOUNT_PAID: Decimal = Decimal('200.00')
AMOUNT_RECEIVABLE: Decimal = Decimal('50.25')
AMOUNT_UNEARNED: Decimal = Decimal('75.50')
AMOUNT_EARNED: Decimal = Decimal('100.75')
AMOUNT_OPEN: Decimal = AMOUNT_DUE - AMOUNT_PAID

PENDING_FIT_ID: str = 'FIT-0001'
PENDING_DATE: date = date(2026, 11, 2)
PENDING_AMOUNT: Decimal = Decimal('-45.10')
PENDING_MEMO: str = 'Printer paper'

IMPORTED_FIT_ID: str = 'FIT-0002'
IMPORTED_DATE: date = date(2026, 11, 3)
IMPORTED_AMOUNT: Decimal = Decimal('1200.00')
IMPORTED_MEMO: str = 'Customer payment'

DEFAULT_SYMBOL: str = '$'
EURO_SYMBOL: str = '€'
AMOUNT_PATTERN: str = r'-?\d{1,3}(?:,\d{3})*\.\d{2}'

BILL_ITEM_FORMSET_ZERO_COUNT: int = 6
INVOICE_ITEM_FORMSET_ZERO_COUNT: int = 6
UPDATE_PAGE_AMOUNT_COUNT: int = 13


def format_amount(value: Decimal) -> str:
    """
    Formats an amount the same way the currency_format template filter does.
    """
    return number_format(value, decimal_pos=2, use_l10n=True, force_grouping=True)


def with_symbol(symbol: str, value: Decimal, spaced: bool = False) -> str:
    """
    Returns the symbol immediately in front of a formatted amount, with a space when spaced is on.
    """
    gap = ' ' if spaced else ''
    return f'{symbol}{gap}{format_amount(value)}'


def currency_amounts(html: str, symbol: str) -> list[str]:
    """
    Returns every formatted amount that follows the given currency symbol in the HTML, in document order.
    """
    pattern = re.compile(re.escape(symbol) + r'\s*(' + AMOUNT_PATTERN + r')')
    return pattern.findall(html)


class VisibleTextExtractor(HTMLParser):
    """
    Collects visible text from an HTML document, skipping script and style contents.
    """

    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self.skip: int = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in {'script', 'style'}:
            self.skip += 1

    def handle_endtag(self, tag: str) -> None:
        if tag in {'script', 'style'} and self.skip:
            self.skip -= 1

    def handle_data(self, data: str) -> None:
        if not self.skip:
            self.parts.append(data)


def visible_text(html: str) -> str:
    """
    Returns the visible text of an HTML document, with whitespace collapsed to single spaces.
    """
    parser = VisibleTextExtractor()
    parser.feed(html)
    return re.sub(r'\s+', ' ', ''.join(parser.parts))

class CurrencySymbolTagTest(SimpleTestCase):
    """
    Pins the currency_symbol template tag itself, which is bound to the settings at import time.
    """

    def test_default_symbol_is_dollar(self) -> None:
        """
        With no patch, the tag returns a dollar sign and no trailing space.
        """
        self.assertEqual(currency_symbol(), DEFAULT_SYMBOL)
        self.assertEqual(currency_symbol(spaced=False), DEFAULT_SYMBOL)

    def test_spaced_argument_adds_a_trailing_space(self) -> None:
        """
        Passing spaced=True adds a trailing space after the symbol, even when the spaced setting is off.
        """
        self.assertEqual(currency_symbol(spaced=True), f'{DEFAULT_SYMBOL} ')

    def test_spaced_setting_adds_a_trailing_space(self) -> None:
        """
        When the tag module's spaced setting is on, the tag adds a trailing space without being asked.
        """
        with patch.object(tag_module, 'DJANGO_LEDGER_SPACED_CURRENCY_SYMBOL', True):
            self.assertEqual(currency_symbol(), f'{DEFAULT_SYMBOL} ')
            self.assertEqual(currency_symbol(spaced=False), f'{DEFAULT_SYMBOL} ')

    def test_symbol_follows_the_tag_module_setting(self) -> None:
        """
        The setting is imported into the tag module, so a patch there is what the tag and the templates see.
        """
        with patch.object(tag_module, 'DJANGO_LEDGER_CURRENCY_SYMBOL', EURO_SYMBOL):
            self.assertEqual(currency_symbol(), EURO_SYMBOL)
            self.assertEqual(currency_symbol(spaced=True), f'{EURO_SYMBOL} ')


class CurrencySymbolFixtureMixIn:
    """
    Builds a cash-method entity with the default chart of accounts, a bill, an invoice and an import job
    that has one pending and one imported staged transaction.
    """

    user_model: AbstractBaseUser
    entity_model: EntityModel
    vendor_model: VendorModel
    customer_model: CustomerModel
    bill_model: BillModel
    invoice_model: InvoiceModel
    bank_account_model: BankAccountModel
    import_job_model: ImportJobModel
    income_account: AccountModel

    @classmethod
    def setUpTestData(cls) -> None:
        """
        Creates the shared entity, documents and import job once for the test class.
        """
        super().setUpTestData()
        cls.user_model = get_user_model().objects.create_user(username=USERNAME, password=PASSWORD)
        cls.entity_model = EntityModel.create_entity(
            name=ENTITY_NAME,
            use_accrual_method=False,
            fy_start_month=1,
            admin=cls.user_model,
        )
        cls.entity_model.slug = ENTITY_SLUG
        cls.entity_model.save(update_fields=['slug'])
        cls.entity_model.create_chart_of_accounts(assign_as_default=True, commit=True)
        cls.entity_model.populate_default_coa(activate_accounts=True)

        cls.vendor_model = cls.entity_model.create_vendor({'vendor_name': VENDOR_NAME})
        cls.customer_model = cls.entity_model.create_customer({'customer_name': CUSTOMER_NAME})
        cls.bill_model = cls.entity_model.create_bill(
            vendor_model=cls.vendor_model,
            terms=BillModel.TERMS_NET_30,
            date_draft=DRAFT_DATE,
        )
        cls.invoice_model = cls.entity_model.create_invoice(
            customer_model=cls.customer_model,
            terms=InvoiceModel.TERMS_NET_30,
            date_draft=DRAFT_DATE,
        )
        cls.set_document_amounts(cls.bill_model)
        cls.set_document_amounts(cls.invoice_model)

        cls.bank_account_model = cls.entity_model.create_bank_account(
            name=BANK_ACCOUNT_NAME,
            account_type=BankAccountModel.ACCOUNT_CHECKING,
            active=True,
        )
        cls.import_job_model = ImportJobModel(
            description=JOB_DESCRIPTION,
            bank_account_model=cls.bank_account_model,
        )
        cls.import_job_model.configure(commit=False)
        cls.import_job_model.save()
        cls.income_account = (
            cls.entity_model.get_default_coa_accounts().filter(role=INCOME_OPERATIONAL).order_by('code').first()
        )
        cls.stage_pending_transaction()
        cls.stage_and_import_deposit()
        cls.import_job_model = ImportJobModel.objects.get(uuid=cls.import_job_model.uuid)

    @classmethod
    def set_document_amounts(cls, document_model: BillModel | InvoiceModel) -> None:
        """
        Writes the fixed amount fields onto a bill or invoice without going through item lines.
        """
        document_model.amount_due = AMOUNT_DUE
        document_model.amount_paid = AMOUNT_PAID
        document_model.amount_receivable = AMOUNT_RECEIVABLE
        document_model.amount_unearned = AMOUNT_UNEARNED
        document_model.amount_earned = AMOUNT_EARNED
        document_model.save(
            update_fields=[
                'amount_due',
                'amount_paid',
                'amount_receivable',
                'amount_unearned',
                'amount_earned',
            ]
        )
        document_model.refresh_from_db()

    @classmethod
    def stage_pending_transaction(cls) -> StagedTransactionModel:
        """
        Stages one unmapped withdrawal on the import job and returns it.
        """
        staged_tx = StagedTransactionModel(
            import_job=cls.import_job_model,
            fit_id=PENDING_FIT_ID,
            date_posted=PENDING_DATE,
            amount=PENDING_AMOUNT,
            name=PENDING_FIT_ID,
            memo=PENDING_MEMO,
        )
        staged_tx.clean()
        staged_tx.save()
        return staged_tx

    @classmethod
    def stage_and_import_deposit(cls) -> StagedTransactionModel:
        """
        Stages a deposit, maps it to the income account, imports it and returns the reloaded row.
        """
        staged_tx = StagedTransactionModel(
            import_job=cls.import_job_model,
            fit_id=IMPORTED_FIT_ID,
            date_posted=IMPORTED_DATE,
            amount=IMPORTED_AMOUNT,
            name=IMPORTED_FIT_ID,
            memo=IMPORTED_MEMO,
            account_model=cls.income_account,
        )
        staged_tx.clean()
        staged_tx.save()
        staged_tx = StagedTransactionModel.objects.for_import_job(cls.import_job_model).get(uuid=staged_tx.uuid)
        staged_tx.migrate_transactions()
        return StagedTransactionModel.objects.for_import_job(cls.import_job_model).get(uuid=staged_tx.uuid)

    def setUp(self) -> None:
        """
        Logs the entity admin in for each test.
        """
        self.client.force_login(self.user_model)

    def bill_update_url(self) -> str:
        """
        Returns the bill update URL for the fixture bill.
        """
        return reverse(
            'django_ledger:bill-update',
            kwargs={'entity_slug': self.entity_model.slug, 'bill_pk': self.bill_model.uuid},
        )

    def invoice_update_url(self) -> str:
        """
        Returns the invoice update URL for the fixture invoice.
        """
        return reverse(
            'django_ledger:invoice-update',
            kwargs={'entity_slug': self.entity_model.slug, 'invoice_pk': self.invoice_model.uuid},
        )

    def get_update_page(self, url: str, symbol: str | None = None, spaced: bool = False) -> str:
        """
        Fetches an update page, optionally patching the tag module's currency settings first, and returns the HTML.
        """
        patches = []
        if symbol is not None:
            patches.append(patch.object(tag_module, 'DJANGO_LEDGER_CURRENCY_SYMBOL', symbol))
        if spaced:
            patches.append(patch.object(tag_module, 'DJANGO_LEDGER_SPACED_CURRENCY_SYMBOL', True))
        if not patches:
            response = self.client.get(url)
            self.assertEqual(response.status_code, 200)
            return response.content.decode()

        with patches[0]:
            if len(patches) == 2:
                with patches[1]:
                    response = self.client.get(url)
            else:
                response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        return response.content.decode()

    def expected_bill_amounts(self) -> list[str]:
        """
        The thirteen formatted amounts on the bill update page, in document order.
        """
        zeros = ['0.00'] * BILL_ITEM_FORMSET_ZERO_COUNT
        bill_state = [
            format_amount(self.bill_model.get_amount_cash()),
            format_amount(self.bill_model.get_amount_prepaid()),
            format_amount(self.bill_model.get_amount_unearned()),
        ]
        ledger_state = [
            format_amount(AMOUNT_PAID),
            format_amount(AMOUNT_RECEIVABLE),
            format_amount(AMOUNT_UNEARNED),
        ]
        return [format_amount(AMOUNT_DUE), *zeros, *bill_state, *ledger_state]

    def expected_invoice_amounts(self) -> list[str]:
        """
        The thirteen formatted amounts on the invoice update page, in document order.
        """
        zeros = ['0.00'] * INVOICE_ITEM_FORMSET_ZERO_COUNT
        invoice_state = [
            format_amount(self.invoice_model.get_amount_cash()),
            format_amount(self.invoice_model.get_amount_prepaid()),
            format_amount(self.invoice_model.get_amount_unearned()),
        ]
        ledger_state = [
            format_amount(AMOUNT_PAID),
            format_amount(AMOUNT_RECEIVABLE),
            format_amount(AMOUNT_UNEARNED),
        ]
        return [format_amount(AMOUNT_DUE), *zeros, *invoice_state, *ledger_state]

    def assert_update_page_currency(
        self,
        html: str,
        document_model: BillModel | InvoiceModel,
        expected_amounts: list[str],
        symbol: str,
        spaced: bool,
        state_heading: str,
    ) -> None:
        """
        Pins amount due, the empty item-formset zeros, the document state, the ledger state, and the symbol spacing.
        """
        self.assertEqual(len(expected_amounts), UPDATE_PAGE_AMOUNT_COUNT)
        self.assertEqual(currency_amounts(html, symbol), expected_amounts)
        self.assertEqual(html.count(symbol), UPDATE_PAGE_AMOUNT_COUNT)

        text = visible_text(html)
        amount_due = with_symbol(symbol, AMOUNT_DUE, spaced=spaced)
        self.assertIn(f'Amount Due: {amount_due}', text)
        self.assertIn(state_heading, text)
        self.assertIn('Ledger State', text)
        self.assertIn(
            f'{document_model.cash_account}: {with_symbol(symbol, document_model.get_amount_cash(), spaced=spaced)}',
            text,
        )
        self.assertIn(
            f'{document_model.prepaid_account}: {with_symbol(symbol, document_model.amount_receivable, spaced=spaced)}',
            text,
        )
        self.assertIn(
            f'{document_model.unearned_account}: {with_symbol(symbol, document_model.amount_unearned, spaced=spaced)}',
            text,
        )
        self.assertNotIn(format_amount(AMOUNT_EARNED), html)
        self.assertNotIn(format_amount(AMOUNT_OPEN), html)

        if spaced:
            self.assertIn(with_symbol(symbol, AMOUNT_DUE, spaced=True), html)
            self.assertNotIn(with_symbol(symbol, AMOUNT_DUE, spaced=False), html)
        else:
            self.assertIn(with_symbol(symbol, AMOUNT_DUE, spaced=False), html)

        if symbol != DEFAULT_SYMBOL:
            self.assertNotIn(DEFAULT_SYMBOL, html)

    def render_import_job_tag(self, tag_name: str, symbol: str | None = None) -> str:
        """
        Renders one import-job inclusion tag against the fixture job, with a request context.
        """
        request = RequestFactory().get('/')
        request.user = self.user_model
        get_token(request)
        template = Template('{% load django_ledger %}' + '{% ' + tag_name + ' import_job_model %}')
        context = RequestContext(request, {'import_job_model': self.import_job_model})
        if symbol is None:
            return template.render(context)
        with patch.object(tag_module, 'DJANGO_LEDGER_CURRENCY_SYMBOL', symbol):
            return template.render(context)


class CurrencySymbolUpdatePageTest(CurrencySymbolFixtureMixIn, TestCase):
    """
    Pins how the configured currency symbol appears on the bill and invoice update pages.
    """

    def test_bill_update_uses_the_default_dollar_symbol(self) -> None:
        """
        The bill update page puts a dollar sign in front of amount due, the empty item-formset totals, the three
        Bill State amounts (cash is the negative of amount paid) and the three Ledger State field values.
        Amount earned and the open balance are not shown.
        """
        html = self.get_update_page(self.bill_update_url())
        self.assert_update_page_currency(
            html=html,
            document_model=self.bill_model,
            expected_amounts=self.expected_bill_amounts(),
            symbol=DEFAULT_SYMBOL,
            spaced=False,
            state_heading='Bill State',
        )
        self.assertEqual(self.bill_model.get_amount_cash(), -AMOUNT_PAID)

    def test_invoice_update_uses_the_default_dollar_symbol(self) -> None:
        """
        The invoice update page uses the same layout, except Invoice State cash is the positive amount paid.
        """
        html = self.get_update_page(self.invoice_update_url())
        self.assert_update_page_currency(
            html=html,
            document_model=self.invoice_model,
            expected_amounts=self.expected_invoice_amounts(),
            symbol=DEFAULT_SYMBOL,
            spaced=False,
            state_heading='Invoice State',
        )
        self.assertEqual(self.invoice_model.get_amount_cash(), AMOUNT_PAID)

    def test_bill_update_uses_the_configured_euro_symbol_and_no_dollar(self) -> None:
        """
        Patching the tag module's currency symbol to euro changes every amount on the bill update page, and
        leaves no dollar sign behind.
        """
        html = self.get_update_page(self.bill_update_url(), symbol=EURO_SYMBOL)
        self.assert_update_page_currency(
            html=html,
            document_model=self.bill_model,
            expected_amounts=self.expected_bill_amounts(),
            symbol=EURO_SYMBOL,
            spaced=False,
            state_heading='Bill State',
        )

    def test_invoice_update_uses_the_configured_euro_symbol_and_no_dollar(self) -> None:
        """
        The same euro patch applies to every amount on the invoice update page, with no dollar sign left behind.
        """
        html = self.get_update_page(self.invoice_update_url(), symbol=EURO_SYMBOL)
        self.assert_update_page_currency(
            html=html,
            document_model=self.invoice_model,
            expected_amounts=self.expected_invoice_amounts(),
            symbol=EURO_SYMBOL,
            spaced=False,
            state_heading='Invoice State',
        )

    def test_spaced_setting_puts_a_space_between_the_symbol_and_each_amount(self) -> None:
        """
        When the tag module's spaced setting is on, both update pages put a space between the euro symbol and
        each amount.
        """
        for label, url, document_model, expected_amounts, heading in (
            ('bill', self.bill_update_url(), self.bill_model, self.expected_bill_amounts(), 'Bill State'),
            (
                'invoice',
                self.invoice_update_url(),
                self.invoice_model,
                self.expected_invoice_amounts(),
                'Invoice State',
            ),
        ):
            with self.subTest(page=label):
                html = self.get_update_page(url, symbol=EURO_SYMBOL, spaced=True)
                self.assert_update_page_currency(
                    html=html,
                    document_model=document_model,
                    expected_amounts=expected_amounts,
                    symbol=EURO_SYMBOL,
                    spaced=True,
                    state_heading=heading,
                )


class ImportJobTagCurrencyTest(CurrencySymbolFixtureMixIn, TestCase):
    """
    Pins the currency symbol and amounts on the pending and imported import-job tags.
    """

    def test_pending_tag_uses_the_default_dollar_symbol_and_the_raw_amount(self) -> None:
        """
        The pending tag puts a dollar sign in front of the withdrawal's raw amount, without thousands grouping.
        """
        html = self.render_import_job_tag('import_job_txs_pending')
        self.assertIn(f'{DEFAULT_SYMBOL}{PENDING_AMOUNT}', html)
        self.assertGreaterEqual(html.count(f'{DEFAULT_SYMBOL}{PENDING_AMOUNT}'), 1)

    def test_imported_tag_uses_the_default_dollar_symbol_and_the_raw_amount(self) -> None:
        """
        The imported tag puts a dollar sign in front of the deposit's raw amount ($1200.00), not the grouped
        currency_format value ($1,200.00).
        """
        html = self.render_import_job_tag('import_job_txs_imported')
        self.assertIn(f'{DEFAULT_SYMBOL}{IMPORTED_AMOUNT}', html)
        self.assertGreaterEqual(html.count(f'{DEFAULT_SYMBOL}{IMPORTED_AMOUNT}'), 1)
        self.assertNotIn(format_amount(IMPORTED_AMOUNT), html)

    def test_pending_and_imported_amounts_follow_the_configured_symbol(self) -> None:
        """
        Patching the tag module's currency symbol to euro changes the amounts in both tags and leaves no
        dollar sign. The amounts still use the raw value, not the grouped currency_format filter.
        """
        pending_html = self.render_import_job_tag('import_job_txs_pending', symbol=EURO_SYMBOL)
        imported_html = self.render_import_job_tag('import_job_txs_imported', symbol=EURO_SYMBOL)
        self.assertIn(f'{EURO_SYMBOL}{PENDING_AMOUNT}', pending_html)
        self.assertIn(f'{EURO_SYMBOL}{IMPORTED_AMOUNT}', imported_html)
        self.assertNotIn(DEFAULT_SYMBOL, pending_html)
        self.assertNotIn(DEFAULT_SYMBOL, imported_html)
        self.assertNotIn(format_amount(IMPORTED_AMOUNT), imported_html)
