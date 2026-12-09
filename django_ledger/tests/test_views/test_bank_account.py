"""View integration tests for bank account URLs."""

from __future__ import annotations

from random import choice
from unittest.mock import patch

from django.db import IntegrityError
from django.urls import reverse

from django_ledger.io.roles import ASSET_CA_CASH, CREDIT, DEBIT, LIABILITY_CL_CREDIT_LINE
from django_ledger.models import AccountModel, BankAccountModel
from django_ledger.tests.test_views.base import DjangoLedgerViewTestCase


class BankAccountModelViewTests(DjangoLedgerViewTestCase):
    def setUp(self):
        super().setUp()
        self.entity = self.get_entity()
        qs = BankAccountModel.objects.for_entity(self.entity)
        self.bank_account = choice(qs) if qs.exists() else None

    def _urls(self):
        assert self.bank_account is not None
        pk = self.bank_account.uuid
        return {
            'list': self.reverse_entity('bank-account-list'),
            'create': self.reverse_entity('bank-account-create'),
            'update': self.reverse_entity('bank-account-update', bank_account_pk=pk),
            'active': self.reverse_entity('bank-account-mark-as-active', bank_account_pk=pk),
            'inactive': self.reverse_entity(
                'bank-account-mark-as-inactive', bank_account_pk=pk
            ),
        }

    def test_list_requires_login(self):
        self.assert_login_required(self.reverse_entity('bank-account-list'))

    def test_create_requires_login(self):
        self.assert_login_required(self.reverse_entity('bank-account-create'))

    def test_list_foreign_entity_forbidden(self):
        self.assert_unauthorized_entity(self.reverse_foreign('bank-account-list'))

    def test_update_foreign_entity_forbidden(self):
        if self.bank_account is None:
            self.skipTest('No bank account in fixture data')
        url = reverse(
            'django_ledger:bank-account-update',
            kwargs=self.foreign_entity_kwargs(bank_account_pk=self.bank_account.uuid),
        )
        self.assert_unauthorized_entity(url)

    def test_get_list_ok(self):
        self.assert_get_ok(self.reverse_entity('bank-account-list'))

    def test_get_create_ok(self):
        self.assert_get_ok(self.reverse_entity('bank-account-create'))

    def test_create_allocates_distinct_chart_accounts_for_bank_accounts(self):
        create_url = self.reverse_entity('bank-account-create')
        list_url = self.reverse_entity('bank-account-list')
        response = self.client.get(create_url)
        self.assertContains(response, 'Create a new CoA account')

        names = ('Example operating account', 'Example savings account')
        for name, account_type in zip(names, (BankAccountModel.ACCOUNT_CHECKING, BankAccountModel.ACCOUNT_SAVINGS)):
            response = self.client.post(create_url, {'name': name, 'account_type': account_type, 'active': 'on'})
            self.assertRedirects(response, list_url)

        banks = list(self.entity.bankaccountmodel_set.filter(name__in=names).select_related('account_model'))
        self.assertEqual(len(banks), 2)
        self.assertNotEqual(banks[0].account_model.code, banks[1].account_model.code)
        for bank in banks:
            account = bank.account_model
            self.assertEqual(account.coa_model_id, self.entity.default_coa_id)
            self.assertEqual(account.name, bank.name)
            self.assertEqual(account.role, ASSET_CA_CASH)
            self.assertEqual(account.balance_type, DEBIT)
            self.assertTrue(account.active)

    def test_create_credit_card_accepts_a_custom_chart_name_and_code(self):
        response = self.client.post(self.reverse_entity('bank-account-create'), {
            'name': 'Example company card',
            'account_type': BankAccountModel.ACCOUNT_CREDIT_CARD,
            'ledger_account_code': '29997',
            'ledger_account_name': 'Company credit card payable',
        })
        self.assertRedirects(response, self.reverse_entity('bank-account-list'))
        account = self.entity.bankaccountmodel_set.get(name='Example company card').account_model
        self.assertEqual(account.coa_model_id, self.entity.default_coa_id)
        self.assertEqual(account.code, '29997')
        self.assertEqual(account.name, 'Company credit card payable')
        self.assertEqual(account.role, LIABILITY_CL_CREDIT_LINE)
        self.assertEqual(account.balance_type, CREDIT)

    def test_create_can_still_link_an_existing_account(self):
        chart = self.entity.default_coa
        linked_account = chart.accountmodel_set.available().filter(role=ASSET_CA_CASH).first()
        before = chart.accountmodel_set.count()
        response = self.client.post(self.reverse_entity('bank-account-create'), {
            'name': 'Example linked account',
            'account_type': BankAccountModel.ACCOUNT_CHECKING,
            'account_number': '20260602',
            'account_model': linked_account.pk,
        })
        self.assertRedirects(response, self.reverse_entity('bank-account-list'))
        bank = self.entity.bankaccountmodel_set.get(name='Example linked account')
        self.assertEqual(bank.account_model_id, linked_account.pk)
        self.assertEqual(chart.accountmodel_set.count(), before)

    def test_create_requires_a_default_chart_for_automatic_mapping(self):
        self.entity.default_coa = None
        self.entity.save(update_fields=['default_coa'])
        response = self.client.post(self.reverse_entity('bank-account-create'), {
            'name': 'Example account without a default chart',
            'account_type': BankAccountModel.ACCOUNT_CHECKING,
        })
        self.assertFormError(
            response.context['form'], 'account_model',
            'Set up an active default Chart of Accounts before creating a new CoA account.',
        )

    def test_create_rejects_a_used_chart_code(self):
        account = self.entity.default_coa.accountmodel_set.filter(role=ASSET_CA_CASH).first()
        response = self.client.post(self.reverse_entity('bank-account-create'), {
            'name': 'Example duplicate code',
            'account_type': BankAccountModel.ACCOUNT_CHECKING,
            'ledger_account_code': account.code,
        })
        self.assertFormError(
            response.context['form'], 'ledger_account_code', 'This code already exists in the Chart of Accounts.',
        )
        self.assertFalse(self.entity.bankaccountmodel_set.filter(name='Example duplicate code').exists())

    def test_create_requires_an_existing_mapping_for_other_account_types(self):
        response = self.client.post(self.reverse_entity('bank-account-create'), {
            'name': 'Example other account',
            'account_type': BankAccountModel.ACCOUNT_OTHER,
        })
        self.assertFormError(
            response.context['form'], 'account_model', 'Select an existing CoA account for this account type.',
        )

    def test_failed_bank_save_rolls_back_the_chart_account(self):
        account_code = '19997'
        with patch.object(BankAccountModel, 'save', side_effect=IntegrityError):
            response = self.client.post(self.reverse_entity('bank-account-create'), {
                'name': 'Example failed save',
                'account_type': BankAccountModel.ACCOUNT_CHECKING,
                'ledger_account_code': account_code,
            })
        self.assertContains(response, 'The bank account could not be saved.')
        self.assertFalse(AccountModel.objects.filter(coa_model=self.entity.default_coa, code=account_code).exists())

    def test_get_update_ok(self):
        if self.bank_account is None:
            self.skipTest('No bank account in fixture data')
        self.assert_get_ok(self._urls()['update'])

    def test_actions_get_method_not_allowed(self):
        if self.bank_account is None:
            self.skipTest('No bank account in fixture data')
        u = self._urls()
        self.assert_action_requires_post(u['active'])
        self.assert_action_requires_post(u['inactive'])

    def test_actions_post_ok(self):
        if self.bank_account is None:
            self.skipTest('No bank account in fixture data')
        u = self._urls()
        self.assert_post_ok(u['active'])
        self.assert_post_ok(u['inactive'])
