"""
Characterization tests for small behaviors behind three one-line rewrites in 0.9.3.2.

- IODatabaseMixIn.database_digest accepts the accounts filter as one account code or as a collection. A single code
  (any str, including str subclasses) is wrapped in a one-item list before it reaches
  TransactionModelQuerySet.for_accounts. Lists, tuples, sets, UUIDs, AccountModel instances and querysets are passed
  through unchanged, and an empty filter is skipped.
- django_ledger.report.core keeps the names it exposes today, including IODigestContextManager, until the PDF module
  replaces it.
- CustomerModel.objects.for_entity returns only the customers of the given entity, whether it gets the EntityModel,
  its slug or its UUID.

The fixtures are built with Miguel's public model API and need no Faker.
"""

from collections.abc import Callable
from datetime import date
from unittest import mock

from django.contrib.auth import get_user_model
from django.test import SimpleTestCase, TestCase

from django_ledger.io.io_context import IODigestContextManager
from django_ledger.models import AccountModel, CustomerModel, EntityModel
from django_ledger.models.transactions import TransactionModelQuerySet
from django_ledger.report import core as report_core

UserModel = get_user_model()

DIGEST_TO_DATE: date = date(2026, 1, 1)
OWNER_USERNAME: str = 'digest-owner'
OWNER_PASSWORD: str = 'NeverUseThisPassword12345'
FIRST_ENTITY_NAME: str = 'Digest Entity One'
SECOND_ENTITY_NAME: str = 'Digest Entity Two'
FIRST_ENTITY_CUSTOMERS: tuple[str, ...] = ('Alpha Retail', 'Beta Services')
SECOND_ENTITY_CUSTOMERS: tuple[str, ...] = ('Gamma Foods',)

REPORT_CORE_PUBLIC_NAMES: tuple[str, ...] = (
    'BaseReportSupport',
    'PDFReportValidationError',
    'IODigestContextManager',
    'LedgerModel',
    'EntityUnitModel',
)


class AccountsFilterSpy:
    """
    Stands in for TransactionModelQuerySet.for_accounts and records every account_list it is given.
    """

    def __init__(self) -> None:
        self.account_lists: list[object] = []

    def record(self, queryset: TransactionModelQuerySet, account_list: object) -> TransactionModelQuerySet:
        """
        Records the account_list and returns the queryset unfiltered. Patched in as a plain function attribute.
        """
        self.account_lists.append(account_list)
        return queryset

    def as_method(self) -> Callable[[TransactionModelQuerySet, object], TransactionModelQuerySet]:
        """
        Returns a plain function that can replace for_accounts on the queryset class.
        """

        def for_accounts(queryset: TransactionModelQuerySet, account_list: object) -> TransactionModelQuerySet:
            return self.record(queryset, account_list)

        return for_accounts


class EntityFixtureMixIn:
    """
    Builds an entity with its default chart of accounts through EntityModel's public API.
    """

    @classmethod
    def create_entity(cls, name: str, admin: UserModel) -> EntityModel:
        """
        Creates and returns an accrual-basis entity with an active default chart of accounts.
        """
        entity_model = EntityModel.create_entity(name=name, use_accrual_method=True, fy_start_month=1, admin=admin)
        entity_model.create_chart_of_accounts(assign_as_default=True, commit=True)
        entity_model.populate_default_coa(activate_accounts=True)
        return entity_model


class DatabaseDigestAccountsFilterTest(EntityFixtureMixIn, TestCase):
    """
    Pins how database_digest hands the accounts filter to for_accounts.
    """

    @classmethod
    def setUpTestData(cls) -> None:
        cls.owner = UserModel.objects.create_user(username=OWNER_USERNAME, password=OWNER_PASSWORD)
        cls.entity_model = cls.create_entity(FIRST_ENTITY_NAME, cls.owner)
        cls.account_model = AccountModel.objects.for_entity(entity_model=cls.entity_model).order_by('code').first()

    def digest_accounts_argument(self, accounts: object) -> list[object]:
        """
        Runs database_digest with the given accounts filter and returns what for_accounts received.
        """
        spy = AccountsFilterSpy()
        with mock.patch.object(TransactionModelQuerySet, 'for_accounts', spy.as_method()):
            self.entity_model.database_digest(
                entity_slug=self.entity_model.slug,
                accounts=accounts,
                role=None,
                to_date=DIGEST_TO_DATE,
            )
        return spy.account_lists

    def test_single_account_code_is_wrapped_in_a_list(self) -> None:
        """
        One account code becomes a one-item list.
        """
        code = self.account_model.code
        self.assertEqual(self.digest_accounts_argument(code), [[code]])

    def test_str_subclass_is_treated_as_a_single_code(self) -> None:
        """
        Any str instance counts as a single code, including subclasses of str.
        """
        code_type = type('AccountCode', (str,), {})
        code = code_type(self.account_model.code)
        received = self.digest_accounts_argument(code)
        self.assertEqual(len(received), 1)
        self.assertEqual(received[0], [code])

    def test_collections_and_objects_are_passed_through_unchanged(self) -> None:
        """
        Lists, tuples, sets, UUIDs, AccountModel instances and querysets reach for_accounts as given.
        """
        code = self.account_model.code
        values: dict[str, object] = {
            'list': [code],
            'tuple': (code,),
            'set': {code},
            'uuid': self.account_model.uuid,
            'account_model': self.account_model,
            'queryset': AccountModel.objects.filter(uuid=self.account_model.uuid),
        }
        for label, value in values.items():
            with self.subTest(accounts=label):
                received = self.digest_accounts_argument(value)
                self.assertEqual(len(received), 1)
                self.assertIs(received[0], value)

    def test_empty_accounts_filter_is_skipped(self) -> None:
        """
        None, an empty string and an empty list do not filter by account at all.
        """
        for value in (None, '', []):
            with self.subTest(accounts=value):
                self.assertEqual(self.digest_accounts_argument(value), [])

    def test_single_code_and_one_item_list_give_the_same_digest(self) -> None:
        """
        Filtering by one code returns the same transactions as filtering by a list holding that code.
        """
        code = self.account_model.code
        kwargs = {'entity_slug': self.entity_model.slug, 'role': None, 'to_date': DIGEST_TO_DATE}
        by_code = self.entity_model.database_digest(accounts=code, **kwargs)
        by_list = self.entity_model.database_digest(accounts=[code], **kwargs)
        self.assertEqual(list(by_code.txs_queryset), list(by_list.txs_queryset))


class ReportCoreImportSurfaceTest(SimpleTestCase):
    """
    Pins the names other code can import from django_ledger.report.core.
    """

    def test_public_names_are_available(self) -> None:
        """
        Every name the report modules and type hints rely on can be imported from report.core.
        """
        for name in REPORT_CORE_PUBLIC_NAMES:
            with self.subTest(name=name):
                self.assertTrue(hasattr(report_core, name))

    def test_io_digest_context_manager_is_the_io_context_class(self) -> None:
        """
        report.core exposes the same IODigestContextManager class as django_ledger.io.io_context.
        """
        self.assertIs(report_core.IODigestContextManager, IODigestContextManager)


class CustomerEntityScopingTest(EntityFixtureMixIn, TestCase):
    """
    Pins that CustomerModel.objects.for_entity only returns the given entity's customers.
    """

    @classmethod
    def setUpTestData(cls) -> None:
        cls.owner = UserModel.objects.create_user(username=OWNER_USERNAME, password=OWNER_PASSWORD)
        cls.first_entity = cls.create_entity(FIRST_ENTITY_NAME, cls.owner)
        cls.second_entity = cls.create_entity(SECOND_ENTITY_NAME, cls.owner)
        for name in FIRST_ENTITY_CUSTOMERS:
            cls.first_entity.create_customer(customer_model_kwargs={'customer_name': name})
        for name in SECOND_ENTITY_CUSTOMERS:
            cls.second_entity.create_customer(customer_model_kwargs={'customer_name': name})

    def customer_names(self, entity_reference: object) -> set[str]:
        """
        Returns the names of the customers for_entity finds for the given entity reference.
        """
        queryset = CustomerModel.objects.for_entity(entity_model=entity_reference)
        return set(queryset.values_list('customer_name', flat=True))

    def test_for_entity_returns_only_that_entitys_customers(self) -> None:
        """
        Each entity sees its own customers and none of the other entity's, by model, slug or UUID.
        """
        cases = (
            (self.first_entity, set(FIRST_ENTITY_CUSTOMERS)),
            (self.second_entity, set(SECOND_ENTITY_CUSTOMERS)),
        )
        for entity_model, expected in cases:
            for reference in (entity_model, entity_model.slug, entity_model.uuid):
                with self.subTest(entity=entity_model.name, reference=type(reference).__name__):
                    self.assertEqual(self.customer_names(reference), expected)
