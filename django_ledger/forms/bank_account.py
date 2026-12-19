from django.db import router, transaction
from django.forms import ModelForm, Select, TextInput, ValidationError
from django.utils.translation import gettext_lazy as _

from django_ledger.io.roles import (
    ASSET_CA_CASH,
    CREDIT,
    DEBIT,
    LIABILITY_CL_ACC_PAYABLE,
    LIABILITY_CL_CREDIT_LINE,
    LIABILITY_LTL_MORTGAGE_PAYABLE,
)
from django_ledger.models import BankAccountModel, ChartOfAccountModel, EntityModel
from django_ledger.models.accounts import AccountModel
from django_ledger.settings import DJANGO_LEDGER_DB_ROUTING_ALIAS, DJANGO_LEDGER_FORM_INPUT_CLASSES


class BankAccountForm(ModelForm):
    def __init__(self, *args, entity_slug, user_model, **kwargs):
        super().__init__(*args, **kwargs)
        self.ENTITY_SLUG = entity_slug
        self.USER_MODEL = user_model

        # todo: only the accounts that do not hava an associated bank account should be available to pick from...
        account_qs = (
            AccountModel.objects.for_entity(user_model=self.USER_MODEL, entity_model=self.ENTITY_SLUG)
            .available()
            .filter(
                role__in=[
                    ASSET_CA_CASH,
                    LIABILITY_CL_ACC_PAYABLE,
                    LIABILITY_LTL_MORTGAGE_PAYABLE,
                    LIABILITY_CL_CREDIT_LINE,
                ]
            )
        )
        self.fields['account_model'].queryset = account_qs

    class Meta:
        model = BankAccountModel
        fields = [
            'name',
            'account_type',
            'account_number',
            'routing_number',
            'aba_number',
            'swift_number',
            'account_model',
            'active',
        ]
        widgets = {
            'name': TextInput(
                attrs={'class': DJANGO_LEDGER_FORM_INPUT_CLASSES, 'placeholder': _('Enter account name...')}
            ),
            'account_number': TextInput(
                attrs={'class': DJANGO_LEDGER_FORM_INPUT_CLASSES, 'placeholder': _('Enter account number...')}
            ),
            'routing_number': TextInput(
                attrs={'class': DJANGO_LEDGER_FORM_INPUT_CLASSES, 'placeholder': _('Enter routing number...')}
            ),
            'aba_number': TextInput(
                attrs={'class': DJANGO_LEDGER_FORM_INPUT_CLASSES, 'placeholder': _('Enter ABA number...')}
            ),
            'swift_number': TextInput(
                attrs={'class': DJANGO_LEDGER_FORM_INPUT_CLASSES, 'placeholder': _('Enter SWIFT number...')}
            ),
            'account_type': Select(attrs={'class': DJANGO_LEDGER_FORM_INPUT_CLASSES}),
            'account_model': Select(attrs={'class': DJANGO_LEDGER_FORM_INPUT_CLASSES}),
        }
        labels = {
            'name': _('Account Name'),
            'account_number': _('Account Number'),
            'account_type': _('Account Type'),
            'account_model': _('CoA Account'),
            'aba_number': _('ABA Number'),
            'routing_number': _('Routing Number'),
            'active': _('Make Active'),
        }


class BankAccountCreateForm(BankAccountForm):
    automatic_account_roles = {
        BankAccountModel.ACCOUNT_CHECKING: ASSET_CA_CASH,
        BankAccountModel.ACCOUNT_SAVINGS: ASSET_CA_CASH,
        BankAccountModel.ACCOUNT_MONEY_MKT: ASSET_CA_CASH,
        BankAccountModel.ACCOUNT_CERT_DEPOSIT: ASSET_CA_CASH,
        BankAccountModel.ACCOUNT_CREDIT_CARD: LIABILITY_CL_CREDIT_LINE,
    }
    active_chart_error = _('Set up an active default Chart of Accounts before creating a new CoA account.')

    ledger_account_code = AccountModel._meta.get_field('code').formfield(
        required=False,
        label=_('New CoA Account Code'),
        help_text=_('Optional. An available code is assigned when this is blank.'),
        widget=TextInput(attrs={'class': DJANGO_LEDGER_FORM_INPUT_CLASSES}),
    )
    ledger_account_name = AccountModel._meta.get_field('name').formfield(
        required=False,
        label=_('New CoA Account Name'),
        help_text=_('Optional. The financial account name is used when this is blank.'),
        widget=TextInput(attrs={'class': DJANGO_LEDGER_FORM_INPUT_CLASSES}),
    )

    class Meta(BankAccountForm.Meta):
        fields = [
            'name', 'account_type', 'account_number', 'routing_number', 'aba_number', 'swift_number',
            'account_model', 'ledger_account_code', 'ledger_account_name', 'active',
        ]

    def __init__(self, *args, entity_model=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.entity_model = entity_model
        account_field = self.fields['account_model']
        account_field.required = False
        account_field.empty_label = _('Create a new CoA account')
        account_field.help_text = _(
            'Choose an existing account, or create a new one for a bank account or credit card.'
        )

    def clean(self):
        cleaned_data = super().clean()
        if 'account_model' not in cleaned_data or 'account_type' not in cleaned_data:
            return cleaned_data

        if self.entity_model is None:
            self.entity_model = EntityModel.objects.for_user(user_model=self.USER_MODEL).filter(
                slug=self.ENTITY_SLUG,
            ).first()
        if self.entity_model is None:
            raise ValidationError(_('Select a valid entity.'))

        account_number = cleaned_data.get('account_number')
        if account_number and self.entity_model.bankaccountmodel_set.filter(account_number=account_number).exists():
            self.add_error('account_number', _('This account number is already in use for this entity.'))

        if cleaned_data['account_model'] is not None:
            for field in ('ledger_account_code', 'ledger_account_name'):
                if cleaned_data.get(field):
                    self.add_error(field, _('Use this field only when creating a new CoA account.'))
            if not account_number and self.entity_model.bankaccountmodel_set.filter(
                account_model=cleaned_data['account_model'],
                routing_number=cleaned_data.get('routing_number'),
                account_number=account_number,
            ).exists():
                raise ValidationError(_('Duplicate bank account model.'))
            return cleaned_data

        if cleaned_data['account_type'] not in self.automatic_account_roles:
            self.add_error('account_model', _('Select an existing CoA account for this account type.'))
            return cleaned_data

        chart = self.entity_model.get_default_coa(raise_exception=False)
        if chart is None or not chart.is_active():
            self.add_error('account_model', self.active_chart_error)

        if cleaned_data.get('ledger_account_name') == '':
            name = cleaned_data.get('name')
            if not name:
                self.add_error('name', _('Enter a financial account name or a new CoA account name.'))
            elif len(name) > self.fields['ledger_account_name'].max_length:
                self.add_error('ledger_account_name', _('Enter a shorter Chart of Accounts name.'))
        return cleaned_data

    def save(self, commit=True):
        if not commit or self.cleaned_data.get('account_model') is not None:
            return super().save(commit=commit)

        bank_account = super().save(commit=False)
        bank_account.entity_model = self.entity_model
        database = DJANGO_LEDGER_DB_ROUTING_ALIAS or router.db_for_write(BankAccountModel, instance=bank_account)
        with transaction.atomic(using=database):
            chart = ChartOfAccountModel._base_manager.using(database).select_for_update().filter(
                pk=self.entity_model.default_coa_id, entity_id=self.entity_model.pk, active=True,
            ).first()
            if chart is None:
                raise ValidationError({'account_model': self.active_chart_error})

            role = self.automatic_account_roles[bank_account.account_type]
            code = self.cleaned_data['ledger_account_code']
            used_codes = set(chart.accountmodel_set.using(database).values_list('code', flat=True))
            if not code:
                start = 1010 if role == ASSET_CA_CASH else 2010
                code = next(
                    (str(number) for number in range(start, start + 990, 10) if str(number) not in used_codes),
                    None,
                )
            if not code:
                raise ValidationError({'ledger_account_code': _('Enter an available Chart of Accounts code.')})
            if code in used_codes:
                raise ValidationError({'ledger_account_code': _('This code already exists in the Chart of Accounts.')})

            account = AccountModel(code=code, role=role)
            try:
                AccountModel._meta.get_field('code').clean(code, account)
                account.clean()
            except ValidationError as error:
                raise ValidationError({'ledger_account_code': error.messages}) from error

            bank_account.account_model = chart.create_account(
                code=code, role=role,
                name=self.cleaned_data['ledger_account_name'] or bank_account.name,
                balance_type=DEBIT if role == ASSET_CA_CASH else CREDIT,
                active=True,
            )
            bank_account.full_clean()
            bank_account.save(using=database)
            self.save_m2m()
        return bank_account


class BankAccountUpdateForm(BankAccountForm):
    class Meta:
        model = BankAccountModel
        fields = ['name', 'account_type', 'account_model', 'active']
        widgets = {
            'name': TextInput(
                attrs={'class': DJANGO_LEDGER_FORM_INPUT_CLASSES, 'placeholder': _('Enter account name...')}
            ),
            'account_type': Select(attrs={'class': DJANGO_LEDGER_FORM_INPUT_CLASSES}),
            'account_model': Select(attrs={'class': DJANGO_LEDGER_FORM_INPUT_CLASSES}),
        }

    def clean(self):
        cash_account = self.cleaned_data['account_model']

        if not cash_account:
            raise ValidationError('Must select a bank account.')

        # catching unique database constraint...
        if 'cash_account' in self.changed_data:
            if BankAccountModel.objects.filter(
                cash_account=cash_account,
                routing_number__exact=self.instance.routing_number,
                account_number__exact=self.instance.account_number,
            ).exists():
                raise ValidationError('Duplicate bank account model.')
