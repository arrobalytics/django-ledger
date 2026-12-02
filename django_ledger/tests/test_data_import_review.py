"""
Characterization tests for the data-import review flow.

An import job ties a bank account to its own ledger and holds staged transactions, one per bank statement line.
Reviewing a job means mapping each staged transaction to an account, importing it into the job's ledger as a journal
entry, and undoing or unmatching it when needed. These tests pin how that works today, through the models and the
review views, without uploading any OFX file.

0.9.5.3 removes the OFX upload path, but the import-job and staged-transaction models and the review screens stay.
These tests have to keep passing across that change.

The fixtures use fixed dates and amounts and no random data, so every run builds the same records.
"""

from datetime import date
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.contrib.auth.base_user import AbstractBaseUser
from django.contrib.messages import get_messages
from django.test import TestCase
from django.urls import reverse
from django.utils.timezone import localtime

from django_ledger.io.roles import ASSET_CA_CASH, EXPENSE_OPERATIONAL, INCOME_OPERATIONAL
from django_ledger.models import (
    AccountModel,
    BankAccountModel,
    EntityModel,
    ImportJobModel,
    JournalEntryModel,
    ReceiptModel,
    StagedTransactionModel,
    StagedTransactionModelValidationError,
    TransactionModel,
)
from django_ledger.models.data_import import StagedTransactionModelQuerySet

USERNAME: str = 'import-review-user'
PASSWORD: str = 'import-review-password'
OTHER_USERNAME: str = 'import-review-other-user'
ENTITY_NAME: str = 'Import Review Company'
BANK_ACCOUNT_NAME: str = 'Operating Checking'
JOB_DESCRIPTION: str = 'November bank statement'

WITHDRAWAL_FIT_ID: str = 'FIT-0001'
WITHDRAWAL_DATE: date = date(2026, 11, 2)
WITHDRAWAL_AMOUNT: Decimal = Decimal('-45.10')
WITHDRAWAL_MEMO: str = 'Printer paper'

DEPOSIT_FIT_ID: str = 'FIT-0002'
DEPOSIT_DATE: date = date(2026, 11, 3)
DEPOSIT_AMOUNT: Decimal = Decimal('1200.00')
DEPOSIT_MEMO: str = 'Customer payment'

TRANSFER_FIT_ID: str = 'FIT-0003'
TRANSFER_DATE: date = date(2026, 11, 4)
TRANSFER_AMOUNT: Decimal = Decimal('-300.00')

OPERATING_ACTIVITY: str = 'op'
DEBIT: str = 'debit'
CREDIT: str = 'credit'


class ImportReviewFixtureMixIn:
    """
    Builds a cash-method entity with the default chart of accounts, a checking account and an empty import job,
    plus helpers to stage, map and reload transactions.
    """

    user_model: AbstractBaseUser
    entity_model: EntityModel
    bank_account_model: BankAccountModel
    import_job_model: ImportJobModel
    expense_account: AccountModel
    income_account: AccountModel

    @classmethod
    def setUpTestData(cls) -> None:
        """
        Creates the shared entity, accounts and import job once for the test class.
        """
        super().setUpTestData()
        cls.user_model = get_user_model().objects.create_user(username=USERNAME, password=PASSWORD)
        cls.entity_model = EntityModel.create_entity(
            name=ENTITY_NAME,
            use_accrual_method=False,
            fy_start_month=1,
            admin=cls.user_model,
        )
        cls.entity_model.create_chart_of_accounts(assign_as_default=True, commit=True)
        cls.entity_model.populate_default_coa(activate_accounts=True)
        cls.bank_account_model = cls.entity_model.create_bank_account(
            name=BANK_ACCOUNT_NAME,
            account_type=BankAccountModel.ACCOUNT_CHECKING,
            active=True,
        )
        cls.expense_account = cls.get_first_account(EXPENSE_OPERATIONAL)
        cls.income_account = cls.get_first_account(INCOME_OPERATIONAL)

        cls.import_job_model = ImportJobModel(description=JOB_DESCRIPTION, bank_account_model=cls.bank_account_model)
        cls.import_job_model.configure(commit=False)
        cls.import_job_model.save()

    @classmethod
    def get_first_account(cls, role: str) -> AccountModel:
        """
        Returns the lowest-coded default chart account with the given role.
        """
        return cls.entity_model.get_default_coa_accounts().filter(role=role).order_by('code').first()

    def stage(
        self,
        fit_id: str,
        date_posted: date,
        amount: Decimal,
        memo: str | None = None,
        receipt_type: str | None = None,
    ) -> StagedTransactionModel:
        """
        Stages one statement line on the import job, the same way the OFX upload does, and returns it reloaded.
        """
        staged_tx = StagedTransactionModel(
            import_job=self.import_job_model,
            fit_id=fit_id,
            date_posted=date_posted,
            amount=amount,
            name=fit_id,
            memo=memo,
            receipt_type=receipt_type,
        )
        staged_tx.clean()
        staged_tx.save()
        return self.reload(staged_tx)

    def map_account(self, staged_tx: StagedTransactionModel, account_model: AccountModel) -> StagedTransactionModel:
        """
        Maps a staged transaction to an account, saves it and returns it reloaded.
        """
        staged_tx.account_model = account_model
        staged_tx.clean()
        staged_tx.save()
        return self.reload(staged_tx)

    def reload(self, staged_tx: StagedTransactionModel) -> StagedTransactionModel:
        """
        Fetches a staged transaction again through the manager, so the review annotations are current.
        """
        return StagedTransactionModel.objects.for_import_job(self.import_job_model).get(uuid=staged_tx.uuid)

    def reload_job(self) -> ImportJobModel:
        """
        Fetches the import job again through the manager, so the progress annotations are current.
        """
        return ImportJobModel.objects.get(uuid=self.import_job_model.uuid)

    def staged_qs(self) -> StagedTransactionModelQuerySet:
        """
        Returns every staged transaction on the import job, with the review annotations.
        """
        return StagedTransactionModel.objects.for_import_job(self.import_job_model)

    def journal_lines(self, staged_tx: StagedTransactionModel) -> set[tuple[str, str, Decimal]]:
        """
        Returns the role, debit or credit side and amount of every line in the journal entry an import created.
        """
        journal_entry = staged_tx.transaction_model.journal_entry
        return {(tx.account.role, tx.tx_type, tx.amount) for tx in journal_entry.transactionmodel_set.all()}


class ImportJobSetupTest(ImportReviewFixtureMixIn, TestCase):
    """
    Pins how an import job is configured and how it reports progress.
    """

    def test_new_job_is_not_configured_until_configure_runs(self) -> None:
        """
        A job with only a bank account is not configured. configure() gives it a ledger and then it is.
        """
        job = ImportJobModel(description=JOB_DESCRIPTION, bank_account_model=self.bank_account_model)
        self.assertFalse(job.is_configured())
        job.configure(commit=False)
        self.assertTrue(job.is_configured())

    def test_configure_creates_a_ledger_named_after_the_job_in_the_bank_entity(self) -> None:
        """
        The ledger configure() creates belongs to the bank account's entity and is named after the job.
        """
        job = self.reload_job()
        self.assertEqual(job.ledger_model.name, JOB_DESCRIPTION)
        self.assertEqual(job.ledger_model.entity_id, self.entity_model.uuid)
        self.assertEqual(job.entity_slug, self.entity_model.slug)

    def test_bank_account_posts_to_the_cash_account(self) -> None:
        """
        A checking account created with the default chart of accounts posts to a cash account.
        """
        self.assertEqual(self.bank_account_model.account_model.role, ASSET_CA_CASH)

    def test_empty_job_is_not_complete(self) -> None:
        """
        A job with no staged transactions counts zero of everything and is not complete.
        """
        job = self.reload_job()
        self.assertEqual((job.txs_count, job.txs_imported_count, job.txs_pending), (0, 0, 0))
        self.assertFalse(job.is_complete)

    def test_progress_counts_follow_imports(self) -> None:
        """
        The job counts staged transactions as pending until each one is imported. Once all are imported it reports
        complete, but its completed field stays False.
        """
        withdrawal = self.stage(WITHDRAWAL_FIT_ID, WITHDRAWAL_DATE, WITHDRAWAL_AMOUNT, WITHDRAWAL_MEMO)
        deposit = self.stage(DEPOSIT_FIT_ID, DEPOSIT_DATE, DEPOSIT_AMOUNT, DEPOSIT_MEMO)
        job = self.reload_job()
        self.assertEqual((job.txs_count, job.txs_imported_count, job.txs_pending, job.is_complete), (2, 0, 2, False))

        self.map_account(withdrawal, self.expense_account).migrate_transactions()
        job = self.reload_job()
        self.assertEqual((job.txs_count, job.txs_imported_count, job.txs_pending, job.is_complete), (2, 1, 1, False))

        self.map_account(deposit, self.income_account).migrate_transactions()
        job = self.reload_job()
        self.assertEqual((job.txs_count, job.txs_imported_count, job.txs_pending, job.is_complete), (2, 2, 0, True))
        self.assertFalse(job.completed)


class StagedTransactionReviewTest(ImportReviewFixtureMixIn, TestCase):
    """
    Pins mapping, importing, undoing and unmatching staged transactions through the models.
    """

    def test_new_staged_transaction_is_pending_and_not_ready(self) -> None:
        """
        A freshly staged, unmapped bank withdrawal is pending, not imported and not ready to import.
        """
        staged_tx = self.stage(WITHDRAWAL_FIT_ID, WITHDRAWAL_DATE, WITHDRAWAL_AMOUNT, WITHDRAWAL_MEMO)
        self.assertTrue(staged_tx.is_pending())
        self.assertFalse(staged_tx.is_imported())
        self.assertFalse(staged_tx.is_mapped())
        self.assertFalse(staged_tx.ready_to_import)
        self.assertFalse(staged_tx.can_migrate())
        self.assertEqual(staged_tx.get_amount(), WITHDRAWAL_AMOUNT)
        self.assertEqual(self.staged_qs().is_pending().count(), 1)
        self.assertEqual(self.staged_qs().is_ready_to_import().count(), 0)

    def test_importing_an_unmapped_transaction_is_refused(self) -> None:
        """
        migrate_transactions() raises when the staged transaction has no account yet, and creates nothing.
        """
        staged_tx = self.stage(WITHDRAWAL_FIT_ID, WITHDRAWAL_DATE, WITHDRAWAL_AMOUNT, WITHDRAWAL_MEMO)
        with self.assertRaises(StagedTransactionModelValidationError):
            staged_tx.migrate_transactions()
        self.assertFalse(JournalEntryModel.objects.filter(ledger=self.import_job_model.ledger_model).exists())

    def test_mapping_an_account_makes_the_transaction_ready(self) -> None:
        """
        Once mapped to an expense account, the withdrawal is ready to import as an operating activity.
        """
        staged_tx = self.map_account(
            self.stage(WITHDRAWAL_FIT_ID, WITHDRAWAL_DATE, WITHDRAWAL_AMOUNT, WITHDRAWAL_MEMO),
            self.expense_account,
        )
        self.assertTrue(staged_tx.is_mapped())
        self.assertTrue(staged_tx.ready_to_import)
        self.assertTrue(staged_tx.can_migrate())
        self.assertTrue(staged_tx.can_import())
        self.assertEqual(staged_tx.get_prospect_je_activity(), OPERATING_ACTIVITY)
        self.assertEqual(self.staged_qs().is_ready_to_import().count(), 1)

    def test_importing_a_withdrawal_posts_expense_against_cash(self) -> None:
        """
        Importing a mapped withdrawal creates one unposted, unlocked journal entry in the job's ledger, dated on
        the posting date and described by the memo. It debits the expense and credits cash.
        """
        staged_tx = self.map_account(
            self.stage(WITHDRAWAL_FIT_ID, WITHDRAWAL_DATE, WITHDRAWAL_AMOUNT, WITHDRAWAL_MEMO),
            self.expense_account,
        )
        staged_tx.migrate_transactions()
        staged_tx = self.reload(staged_tx)

        self.assertTrue(staged_tx.is_imported())
        self.assertFalse(staged_tx.is_pending())
        self.assertTrue(staged_tx.can_undo_import())

        journal_entry = staged_tx.transaction_model.journal_entry
        self.assertEqual(journal_entry.ledger_id, self.import_job_model.ledger_model_id)
        self.assertFalse(journal_entry.posted)
        self.assertFalse(journal_entry.locked)
        self.assertEqual(localtime(journal_entry.timestamp).date(), WITHDRAWAL_DATE)
        self.assertEqual(journal_entry.description, WITHDRAWAL_MEMO)
        self.assertEqual(journal_entry.activity, OPERATING_ACTIVITY)
        self.assertEqual(
            self.journal_lines(staged_tx),
            {
                (EXPENSE_OPERATIONAL, DEBIT, abs(WITHDRAWAL_AMOUNT)),
                (ASSET_CA_CASH, CREDIT, abs(WITHDRAWAL_AMOUNT)),
            },
        )

    def test_importing_a_deposit_posts_income_against_cash(self) -> None:
        """
        Importing a mapped deposit debits cash and credits the income account.
        """
        staged_tx = self.map_account(
            self.stage(DEPOSIT_FIT_ID, DEPOSIT_DATE, DEPOSIT_AMOUNT, DEPOSIT_MEMO),
            self.income_account,
        )
        staged_tx.migrate_transactions()
        staged_tx = self.reload(staged_tx)
        self.assertEqual(
            self.journal_lines(staged_tx),
            {
                (INCOME_OPERATIONAL, CREDIT, DEPOSIT_AMOUNT),
                (ASSET_CA_CASH, DEBIT, DEPOSIT_AMOUNT),
            },
        )

    def test_undo_import_deletes_the_journal_entry_and_returns_to_pending(self) -> None:
        """
        Undoing an import deletes its journal entry and transactions and leaves the staged transaction pending,
        still mapped to its account.
        """
        staged_tx = self.map_account(
            self.stage(WITHDRAWAL_FIT_ID, WITHDRAWAL_DATE, WITHDRAWAL_AMOUNT, WITHDRAWAL_MEMO),
            self.expense_account,
        )
        staged_tx.migrate_transactions()
        staged_tx = self.reload(staged_tx)
        journal_entry_uuid = staged_tx.transaction_model.journal_entry_id

        staged_tx.undo_import()
        staged_tx = self.reload(staged_tx)

        self.assertIsNone(staged_tx.transaction_model_id)
        self.assertTrue(staged_tx.is_pending())
        self.assertTrue(staged_tx.is_mapped())
        self.assertFalse(JournalEntryModel.objects.filter(uuid=journal_entry_uuid).exists())
        self.assertFalse(TransactionModel.objects.filter(journal_entry_id=journal_entry_uuid).exists())

    def test_undo_without_an_import_is_refused(self) -> None:
        """
        A staged transaction that was never imported cannot be undone. undo_import() raises by default and does
        nothing when asked not to raise.
        """
        staged_tx = self.stage(WITHDRAWAL_FIT_ID, WITHDRAWAL_DATE, WITHDRAWAL_AMOUNT, WITHDRAWAL_MEMO)
        self.assertFalse(staged_tx.can_undo_import())
        with self.assertRaises(StagedTransactionModelValidationError):
            staged_tx.undo_import()
        staged_tx.undo_import(raise_exception=False)
        self.assertTrue(self.reload(staged_tx).is_pending())

    def test_unmatch_is_refused_for_ordinary_transactions(self) -> None:
        """
        Only transfers and debt payments can be matched or unmatched. Unmatching an ordinary withdrawal raises,
        or does nothing when asked not to raise.
        """
        staged_tx = self.stage(WITHDRAWAL_FIT_ID, WITHDRAWAL_DATE, WITHDRAWAL_AMOUNT, WITHDRAWAL_MEMO)
        self.assertFalse(staged_tx.can_match())
        self.assertFalse(staged_tx.can_unmatch())
        with self.assertRaises(StagedTransactionModelValidationError):
            staged_tx.unmatch()
        staged_tx.unmatch(raise_exception=False)
        self.assertFalse(self.reload(staged_tx).matched_transaction)

    def test_transfer_can_be_matched_and_stays_pending(self) -> None:
        """
        A staged transfer is a receipt-type transaction that can be matched to an existing transaction. Until it is
        matched it stays pending and cannot be unmatched.
        """
        staged_tx = self.stage(
            TRANSFER_FIT_ID, TRANSFER_DATE, TRANSFER_AMOUNT, receipt_type=ReceiptModel.TRANSFER_RECEIPT
        )
        self.assertTrue(staged_tx.is_transfer())
        self.assertTrue(staged_tx.has_receipt())
        self.assertTrue(staged_tx.can_match())
        self.assertFalse(staged_tx.can_unmatch())
        self.assertTrue(staged_tx.is_pending())

    def test_receipt_transactions_cannot_use_migrate_transactions(self) -> None:
        """
        A staged transaction with a receipt type must go through migrate_receipt(). migrate_transactions() raises.
        """
        staged_tx = self.stage(
            TRANSFER_FIT_ID, TRANSFER_DATE, TRANSFER_AMOUNT, receipt_type=ReceiptModel.TRANSFER_RECEIPT
        )
        with self.assertRaises(StagedTransactionModelValidationError):
            staged_tx.migrate_transactions()

    def test_first_split_adds_one_more_child_than_requested(self) -> None:
        """
        Splitting a single staged transaction into n parts creates n + 1 child rows, each with a zero split amount,
        no amount of its own, the parent's posting date and FIT id, and a name starting with "SPLIT:".
        """
        staged_tx = self.stage(WITHDRAWAL_FIT_ID, WITHDRAWAL_DATE, WITHDRAWAL_AMOUNT, WITHDRAWAL_MEMO)
        self.assertTrue(staged_tx.can_split())
        staged_tx.add_split(n=2)

        children = list(self.staged_qs().filter(parent_id=staged_tx.uuid))
        self.assertEqual(len(children), 3)
        for child in children:
            with self.subTest(child=child.uuid):
                self.assertTrue(child.is_children())
                self.assertIsNone(child.amount)
                self.assertEqual(child.amount_split, Decimal('0.00'))
                self.assertEqual(child.date_posted, WITHDRAWAL_DATE)
                self.assertEqual(child.fit_id, WITHDRAWAL_FIT_ID)
                self.assertTrue(child.name.startswith('SPLIT: '))
                self.assertTrue(child.can_delete())

        parent = self.reload(staged_tx)
        self.assertTrue(parent.has_children())
        self.assertFalse(parent.can_delete())
        self.assertEqual(self.staged_qs().is_parent().count(), 1)


class ImportReviewViewTest(ImportReviewFixtureMixIn, TestCase):
    """
    Pins what the review pages and actions do for the entity admin and for other users.
    """

    other_user_model: AbstractBaseUser

    @classmethod
    def setUpTestData(cls) -> None:
        """
        Adds a second user who does not manage the entity.
        """
        super().setUpTestData()
        cls.other_user_model = get_user_model().objects.create_user(username=OTHER_USERNAME, password=PASSWORD)

    def setUp(self) -> None:
        """
        Logs the entity admin in for each test.
        """
        self.client.force_login(self.user_model)

    def job_url(self, view_name: str, **kwargs: object) -> str:
        """
        Reverses an import-job URL for the fixture entity and job.
        """
        return reverse(
            f'django_ledger:{view_name}',
            kwargs={'entity_slug': self.entity_model.slug, 'job_pk': self.import_job_model.uuid, **kwargs},
        )

    def imported_withdrawal(self) -> StagedTransactionModel:
        """
        Stages, maps and imports the withdrawal, and returns it reloaded.
        """
        staged_tx = self.map_account(
            self.stage(WITHDRAWAL_FIT_ID, WITHDRAWAL_DATE, WITHDRAWAL_AMOUNT, WITHDRAWAL_MEMO),
            self.expense_account,
        )
        staged_tx.migrate_transactions()
        return self.reload(staged_tx)

    def test_detail_page_reports_progress(self) -> None:
        """
        The job detail page loads for the admin and reports total, imported, pending and ready counts and the
        percentage imported.
        """
        self.imported_withdrawal()
        self.map_account(self.stage(DEPOSIT_FIT_ID, DEPOSIT_DATE, DEPOSIT_AMOUNT, DEPOSIT_MEMO), self.income_account)
        self.stage(TRANSFER_FIT_ID, TRANSFER_DATE, TRANSFER_AMOUNT, receipt_type=ReceiptModel.TRANSFER_RECEIPT)

        response = self.client.get(self.job_url('import-job-detail'))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.context['progress'],
            {'total': 3, 'imported': 1, 'pending': 2, 'ready': 1, 'pct': 33},
        )

    def test_detail_page_is_forbidden_for_other_users(self) -> None:
        """
        A user who does not manage the entity gets a 403 for the job detail page.
        """
        self.client.force_login(self.other_user_model)
        response = self.client.get(self.job_url('import-job-detail'))
        self.assertEqual(response.status_code, 403)

    def test_detail_page_rejects_post(self) -> None:
        """
        The job detail page only answers GET.
        """
        response = self.client.post(self.job_url('import-job-detail'))
        self.assertEqual(response.status_code, 405)

    def test_undo_action_undoes_the_import_and_redirects_to_the_job(self) -> None:
        """
        Posting to the undo action undoes the import, shows a success message and redirects to the job detail page.
        """
        staged_tx = self.imported_withdrawal()
        response = self.client.post(self.job_url('data-import-staged-tx-undo', staged_tx_pk=staged_tx.uuid))

        self.assertRedirects(response, self.job_url('import-job-detail'), fetch_redirect_response=False)
        self.assertIsNone(self.reload(staged_tx).transaction_model_id)
        self.assertEqual([message.level_tag for message in get_messages(response.wsgi_request)], ['success'])

    def test_undo_action_reports_an_error_when_nothing_was_imported(self) -> None:
        """
        Posting to the undo action for a transaction that was never imported shows an error message and still
        redirects to the job detail page.
        """
        staged_tx = self.stage(WITHDRAWAL_FIT_ID, WITHDRAWAL_DATE, WITHDRAWAL_AMOUNT, WITHDRAWAL_MEMO)
        response = self.client.post(self.job_url('data-import-staged-tx-undo', staged_tx_pk=staged_tx.uuid))

        self.assertRedirects(response, self.job_url('import-job-detail'), fetch_redirect_response=False)
        self.assertEqual([message.level_tag for message in get_messages(response.wsgi_request)], ['error'])

    def test_undo_action_rejects_get(self) -> None:
        """
        The undo action only answers POST.
        """
        staged_tx = self.imported_withdrawal()
        response = self.client.get(self.job_url('data-import-staged-tx-undo', staged_tx_pk=staged_tx.uuid))
        self.assertEqual(response.status_code, 405)
        self.assertIsNotNone(self.reload(staged_tx).transaction_model_id)

    def test_unmatch_action_reports_an_error_for_ordinary_transactions(self) -> None:
        """
        Posting to the unmatch action for an ordinary withdrawal shows an error message and redirects to the job.
        """
        staged_tx = self.stage(WITHDRAWAL_FIT_ID, WITHDRAWAL_DATE, WITHDRAWAL_AMOUNT, WITHDRAWAL_MEMO)
        response = self.client.post(self.job_url('data-import-staged-tx-unmatch', staged_tx_pk=staged_tx.uuid))

        self.assertRedirects(response, self.job_url('import-job-detail'), fetch_redirect_response=False)
        self.assertEqual([message.level_tag for message in get_messages(response.wsgi_request)], ['error'])

    def test_reset_action_undoes_imports_and_removes_splits_then_redirects(self) -> None:
        """
        Posting to the reset action undoes every import on the job and deletes split children, leaving only the
        original staged transactions, all pending. It then redirects to the job detail page with a success message.
        """
        imported = self.imported_withdrawal()
        split = self.stage(DEPOSIT_FIT_ID, DEPOSIT_DATE, DEPOSIT_AMOUNT, DEPOSIT_MEMO)
        split.add_split(n=1)
        self.assertEqual(self.staged_qs().count(), 4)

        response = self.client.post(self.job_url('data-import-job-txs-undo'))

        self.assertRedirects(response, self.job_url('import-job-detail'), fetch_redirect_response=False)
        self.assertEqual([message.level_tag for message in get_messages(response.wsgi_request)], ['success'])
        self.assertEqual(self.staged_qs().count(), 2)
        self.assertEqual(self.staged_qs().is_pending().count(), 2)
        self.assertIsNone(self.reload(imported).transaction_model_id)
        self.assertFalse(JournalEntryModel.objects.filter(ledger=self.import_job_model.ledger_model).exists())


class ImportJobURLTest(ImportReviewFixtureMixIn, TestCase):
    """
    Pins which import-job URL helpers resolve today.
    """

    def test_registered_url_helpers_resolve(self) -> None:
        """
        The detail, update, delete, list and reset URL helpers reverse to registered routes.
        """
        job = self.reload_job()
        slug = self.entity_model.slug
        self.assertEqual(
            job.get_detail_url(),
            reverse('django_ledger:import-job-detail', kwargs={'entity_slug': slug, 'job_pk': job.uuid}),
        )
        self.assertEqual(job.get_absolute_url(), job.get_detail_url())
        self.assertEqual(
            job.get_update_url(),
            reverse('django_ledger:import-job-update', kwargs={'entity_slug': slug, 'job_pk': job.uuid}),
        )
        self.assertEqual(
            job.get_delete_url(),
            reverse('django_ledger:import-job-delete', kwargs={'entity_slug': slug, 'job_pk': job.uuid}),
        )
        self.assertEqual(job.get_list_url(), reverse('django_ledger:import-job-list', kwargs={'entity_slug': slug}))
        self.assertEqual(
            job.get_data_import_reset_url(),
            reverse('django_ledger:data-import-job-txs-undo', kwargs={'entity_slug': slug, 'job_pk': job.uuid}),
        )

    def test_staged_transaction_update_url_resolves(self) -> None:
        """
        A staged transaction's update URL reverses to the staged-transaction update route.
        """
        staged_tx = self.stage(WITHDRAWAL_FIT_ID, WITHDRAWAL_DATE, WITHDRAWAL_AMOUNT, WITHDRAWAL_MEMO)
        self.assertEqual(
            staged_tx.get_update_url(),
            reverse(
                'django_ledger:data-import-staged-tx-update',
                kwargs={
                    'entity_slug': self.entity_model.slug,
                    'job_pk': self.import_job_model.uuid,
                    'staged_tx_pk': staged_tx.uuid,
                },
            ),
        )

    def test_data_import_and_edit_txs_url_helpers_resolve(self) -> None:
        """
        get_data_import_url() and get_edit_txs_url() reverse to the job detail page, the registered review route.
        """
        job = self.reload_job()
        expected = reverse(
            'django_ledger:import-job-detail',
            kwargs={'entity_slug': self.entity_model.slug, 'job_pk': job.uuid},
        )
        self.assertEqual(job.get_data_import_url(), expected)
        self.assertEqual(job.get_edit_txs_url(), expected)
