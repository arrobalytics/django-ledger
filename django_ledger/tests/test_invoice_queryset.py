"""
Characterization tests for the InvoiceModel manager and queryset.

InvoiceModel.objects is an InvoiceModelManager whose querysets are InvoiceModelQuerySet instances with the ledger and
its entity joined in. The queryset exposes one method per invoice status plus active, overdue, unpaid and for_user, and
the manager adds for_entity. These tests pin which invoices each of those methods returns today, including
in_review(), which currently returns draft invoices rather than in-review ones.

The fixtures use fixed dates and slugs and no random data. Statuses and due dates are written directly to the rows so
no ledger posting runs.
"""

from datetime import date, timedelta

from django.contrib.auth import get_user_model
from django.contrib.auth.base_user import AbstractBaseUser
from django.test import TestCase
from django.utils.timezone import localdate

from django_ledger.models import CustomerModel, EntityModel, InvoiceModel
from django_ledger.models.invoice import InvoiceModelManager, InvoiceModelQuerySet, InvoiceModelValidationError

ADMIN_USERNAME: str = 'invoice-qs-admin'
MANAGER_USERNAME: str = 'invoice-qs-manager'
OUTSIDER_USERNAME: str = 'invoice-qs-outsider'
SUPERUSER_USERNAME: str = 'invoice-qs-superuser'
PASSWORD: str = 'invoice-qs-password'
ENTITY_NAME: str = 'Invoice QuerySet Entity'
ENTITY_SLUG: str = 'invoice-queryset-entity'
OTHER_ENTITY_NAME: str = 'Invoice QuerySet Other Entity'
CUSTOMER_NAME: str = 'Invoice QuerySet Customer'
DRAFT_DATE: date = date(2026, 1, 5)
PAST_DUE_OFFSET: timedelta = timedelta(days=10)
FUTURE_DUE_OFFSET: timedelta = timedelta(days=30)
STATUSES: tuple[str, ...] = (
    InvoiceModel.INVOICE_STATUS_DRAFT,
    InvoiceModel.INVOICE_STATUS_REVIEW,
    InvoiceModel.INVOICE_STATUS_APPROVED,
    InvoiceModel.INVOICE_STATUS_PAID,
    InvoiceModel.INVOICE_STATUS_VOID,
    InvoiceModel.INVOICE_STATUS_CANCELED,
)


class InvoiceQuerySetTest(TestCase):
    """
    Pins the manager type, the joined relations and the rows each queryset method returns.
    """

    admin_user: AbstractBaseUser
    manager_user: AbstractBaseUser
    outsider_user: AbstractBaseUser
    superuser: AbstractBaseUser
    entity_model: EntityModel
    other_entity_model: EntityModel
    customer_model: CustomerModel
    invoices: dict[str, InvoiceModel]
    other_invoice: InvoiceModel

    @classmethod
    def setUpTestData(cls) -> None:
        """
        Builds one invoice per status on the main entity, all due in the future except the approved one, plus one
        draft invoice on a second entity.
        """
        super().setUpTestData()
        user_manager = get_user_model().objects
        cls.admin_user = user_manager.create_user(username=ADMIN_USERNAME, password=PASSWORD)
        cls.manager_user = user_manager.create_user(username=MANAGER_USERNAME, password=PASSWORD)
        cls.outsider_user = user_manager.create_user(username=OUTSIDER_USERNAME, password=PASSWORD)
        cls.superuser = user_manager.create_superuser(username=SUPERUSER_USERNAME, password=PASSWORD)

        cls.entity_model = cls.build_entity(ENTITY_NAME)
        cls.entity_model.slug = ENTITY_SLUG
        cls.entity_model.save(update_fields=['slug'])
        cls.entity_model.managers.add(cls.manager_user)
        cls.other_entity_model = cls.build_entity(OTHER_ENTITY_NAME)

        cls.customer_model = cls.entity_model.create_customer({'customer_name': CUSTOMER_NAME})
        today = localdate()
        cls.invoices = {}
        for status in STATUSES:
            due_date = (
                today - PAST_DUE_OFFSET if status == InvoiceModel.INVOICE_STATUS_APPROVED else today + FUTURE_DUE_OFFSET
            )
            cls.invoices[status] = cls.build_invoice(cls.entity_model, cls.customer_model, status, due_date)

        other_customer = cls.other_entity_model.create_customer({'customer_name': CUSTOMER_NAME})
        cls.other_invoice = cls.build_invoice(
            cls.other_entity_model,
            other_customer,
            InvoiceModel.INVOICE_STATUS_DRAFT,
            today + FUTURE_DUE_OFFSET,
        )

    @classmethod
    def build_entity(cls, name: str) -> EntityModel:
        """
        Creates a cash-method entity administered by the admin user, with a default chart of accounts.
        """
        entity_model = EntityModel.create_entity(
            name=name,
            use_accrual_method=False,
            fy_start_month=1,
            admin=cls.admin_user,
        )
        entity_model.create_chart_of_accounts(assign_as_default=True, commit=True)
        entity_model.populate_default_coa(activate_accounts=True)
        return entity_model

    @staticmethod
    def build_invoice(
        entity_model: EntityModel,
        customer_model: CustomerModel,
        status: str,
        due_date: date,
    ) -> InvoiceModel:
        """
        Creates a draft invoice, then writes the given status and due date straight to its row.
        """
        invoice_model = entity_model.create_invoice(
            customer_model=customer_model,
            terms=InvoiceModel.TERMS_NET_30,
            date_draft=DRAFT_DATE,
        )
        InvoiceModel.objects.filter(uuid=invoice_model.uuid).update(invoice_status=status, date_due=due_date)
        invoice_model.refresh_from_db()
        return invoice_model

    def entity_queryset(self) -> InvoiceModelQuerySet:
        """
        Returns the main entity's invoices.
        """
        return InvoiceModel.objects.for_entity(self.entity_model)

    def assert_rows(self, queryset: InvoiceModelQuerySet, *statuses: str) -> None:
        """
        Fails unless the queryset holds exactly the fixture invoices with the given statuses.
        """
        expected = {self.invoices[status].uuid for status in statuses}
        self.assertSetEqual(set(queryset.values_list('uuid', flat=True)), expected)

    def test_manager_and_queryset_types(self) -> None:
        """
        The default manager is an InvoiceModelManager and every queryset it returns is an InvoiceModelQuerySet.
        """
        self.assertIsInstance(InvoiceModel.objects, InvoiceModelManager)
        self.assertIsInstance(InvoiceModel.objects.get_queryset(), InvoiceModelQuerySet)
        self.assertIsInstance(InvoiceModel.objects.all(), InvoiceModelQuerySet)
        self.assertIsInstance(self.entity_queryset(), InvoiceModelQuerySet)

    def test_queryset_joins_ledger_and_entity(self) -> None:
        """
        The manager's queryset joins the ledger and the ledger's entity.
        """
        select_related = InvoiceModel.objects.get_queryset().query.select_related
        self.assertIn('ledger', select_related)
        self.assertIn('entity', select_related['ledger'])

    def test_draft(self) -> None:
        """
        draft() returns draft invoices only.
        """
        self.assert_rows(self.entity_queryset().draft(), InvoiceModel.INVOICE_STATUS_DRAFT)

    def test_in_review_returns_drafts(self) -> None:
        """
        in_review() currently filters on the draft status, so it returns draft invoices and not in-review ones.
        """
        self.assert_rows(self.entity_queryset().in_review(), InvoiceModel.INVOICE_STATUS_DRAFT)

    def test_approved(self) -> None:
        """
        approved() returns approved invoices only.
        """
        self.assert_rows(self.entity_queryset().approved(), InvoiceModel.INVOICE_STATUS_APPROVED)

    def test_paid(self) -> None:
        """
        paid() returns paid invoices only.
        """
        self.assert_rows(self.entity_queryset().paid(), InvoiceModel.INVOICE_STATUS_PAID)

    def test_void(self) -> None:
        """
        void() returns void invoices only.
        """
        self.assert_rows(self.entity_queryset().void(), InvoiceModel.INVOICE_STATUS_VOID)

    def test_canceled(self) -> None:
        """
        canceled() returns canceled invoices only.
        """
        self.assert_rows(self.entity_queryset().canceled(), InvoiceModel.INVOICE_STATUS_CANCELED)

    def test_active(self) -> None:
        """
        active() returns approved and paid invoices.
        """
        self.assert_rows(
            self.entity_queryset().active(),
            InvoiceModel.INVOICE_STATUS_APPROVED,
            InvoiceModel.INVOICE_STATUS_PAID,
        )

    def test_unpaid(self) -> None:
        """
        unpaid() returns approved invoices, the same rows as approved().
        """
        self.assert_rows(self.entity_queryset().unpaid(), InvoiceModel.INVOICE_STATUS_APPROVED)

    def test_overdue(self) -> None:
        """
        overdue() returns invoices whose due date is before today, whatever their status.
        """
        self.assert_rows(self.entity_queryset().overdue(), InvoiceModel.INVOICE_STATUS_APPROVED)

    def test_for_user(self) -> None:
        """
        for_user() keeps invoices of entities the user administers or manages, and everything for a superuser.
        """
        main_uuids = {invoice_model.uuid for invoice_model in self.invoices.values()}
        all_uuids = main_uuids | {self.other_invoice.uuid}
        queryset = InvoiceModel.objects.all()
        self.assertSetEqual(set(queryset.for_user(self.admin_user).values_list('uuid', flat=True)), all_uuids)
        self.assertSetEqual(set(queryset.for_user(self.manager_user).values_list('uuid', flat=True)), main_uuids)
        self.assertFalse(queryset.for_user(self.outsider_user).exists())
        self.assertIs(queryset.for_user(self.superuser), queryset)

    def test_for_entity_accepts_model_uuid_and_slug(self) -> None:
        """
        for_entity() filters the same way given an EntityModel, its UUID or its slug.
        """
        by_model = set(InvoiceModel.objects.for_entity(self.entity_model).values_list('uuid', flat=True))
        by_uuid = set(InvoiceModel.objects.for_entity(self.entity_model.uuid).values_list('uuid', flat=True))
        by_slug = set(InvoiceModel.objects.for_entity(ENTITY_SLUG).values_list('uuid', flat=True))
        expected = {invoice_model.uuid for invoice_model in self.invoices.values()}
        self.assertSetEqual(by_model, expected)
        self.assertSetEqual(by_uuid, expected)
        self.assertSetEqual(by_slug, expected)

    def test_for_entity_rejects_other_types(self) -> None:
        """
        for_entity() raises InvoiceModelValidationError for anything that is not a model, UUID or string.
        """
        with self.assertRaises(InvoiceModelValidationError):
            InvoiceModel.objects.for_entity(1)
