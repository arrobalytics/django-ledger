"""
Django Ledger created by Miguel Sanda <msanda@arrobalytics.com>.
Copyright© EDMA Group Inc licensed under the GPLv3 Agreement.

Contributions to this module:
    * Miguel Sanda <msanda@arrobalytics.com>

Bank data-import views grouped by CRUD + staging actions.

  * RETRIEVE — ImportJobModelListView, ImportJobModelDetailView
  * NOTICE   — OFXImportCommercialView (OFX import is a commercial feature)
  * UPDATE   — ImportJobModelUpdateView / staged transaction formsets
  * DELETE   — ImportJobModelDeleteView
  * ACTIONS  — undo / commit staged transactions

Import jobs are always filtered with for_entity(AUTHORIZED_ENTITY_MODEL).
"""

from typing import Any

from django.conf import settings
from django.contrib import messages
from django.db import transaction
from django.http import HttpResponseRedirect
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils.translation import gettext_lazy as _
from django.views import View
from django.views.generic import DeleteView, DetailView, ListView, TemplateView, UpdateView

from django_ledger.forms.data_import import (
    ImportJobModelUpdateForm,
    StagedTransactionModelFormSet,
)
from django_ledger.models import (
    StagedTransactionModelValidationError,
)
from django_ledger.models.data_import import (
    ImportJobModel,
    ImportJobModelQuerySet,
    StagedTransactionModel,
)
from django_ledger.settings import DEFAULT_COMMERCIAL_UPGRADE_URL
from django_ledger.views.mixins import DjangoLedgerSecurityMixIn


# =====================================================================
# IMPORT JOB — CRUD base
# =====================================================================
class ImportJobModelModelBaseView(DjangoLedgerSecurityMixIn):
    """Entity-scoped import-job queryset shared by all import-job CRUD/action views."""

    queryset: ImportJobModelQuerySet | None = None

    def get_queryset(self) -> ImportJobModelQuerySet:
        if self.queryset is None:
            qs: ImportJobModelQuerySet = (
                ImportJobModel.objects.for_entity(
                    entity_model=self.get_authorized_entity_instance(),
                )
                .order_by('-created')
                .select_related(
                    'bank_account_model',
                    'bank_account_model__entity_model',
                    'bank_account_model__account_model',
                    'bank_account_model__account_model__coa_model',
                )
            )
            self.queryset = qs
        return self.queryset


# -----------------
# OFX IMPORT (commercial notice)
# -----------------
class OFXImportCommercialView(ImportJobModelModelBaseView, TemplateView):
    """
    Tells the user that OFX file import is a commercial feature and links to where they can get it.

    The data-import-ofx URL points here, so existing links and reverse() calls keep working now that the free package
    no longer reads OFX files. Access works like the other data-import pages: the user must be logged in and
    authorized for the entity. The page only answers GET, so a POST from an old upload form gets 405.
    """

    template_name = 'django_ledger/data_import/ofx_import_commercial.html'
    PAGE_TITLE = _('OFX Import')
    UPGRADE_URL_SETTING_NAME = 'DJANGO_LEDGER_COMMERCIAL_UPGRADE_URL'
    http_method_names = ('get',)

    def get_commercial_upgrade_url(self) -> str:
        """
        Returns the upgrade link. It is read from the Django settings on every request, so a site can point it
        elsewhere, and it falls back to the Django Ledger website.
        """
        return getattr(settings, self.UPGRADE_URL_SETTING_NAME, DEFAULT_COMMERCIAL_UPGRADE_URL)

    def get_import_job_list_url(self) -> str:
        """
        Returns the entity's import-job list, where the page's back link goes.
        """
        return reverse(
            'django_ledger:import-job-list',
            kwargs={'entity_slug': self.AUTHORIZED_ENTITY_MODEL.slug},
        )

    def get_context_data(self, **kwargs) -> dict[str, Any]:
        """
        Adds the page title, the upgrade link and the back link to the template context.
        """
        context = super().get_context_data(**kwargs)
        context['page_title'] = self.PAGE_TITLE
        context['header_title'] = self.PAGE_TITLE
        context['commercial_upgrade_url'] = self.get_commercial_upgrade_url()
        context['import_job_list_url'] = self.get_import_job_list_url()
        return context


# -----------------
# RETRIEVE (List / Detail)
# -----------------
class ImportJobModelListView(ImportJobModelModelBaseView, ListView):
    template_name = 'django_ledger/data_import/import_job_list.html'
    PAGE_TITLE = _('Data Import Jobs')
    extra_context = {'page_title': PAGE_TITLE, 'header_title': PAGE_TITLE}
    context_object_name = 'import_job_list'


class ImportJobDetailView(ImportJobModelModelBaseView, DetailView):
    template_name = 'django_ledger/data_import/import_job_detail.html'
    PAGE_TITLE = _('Import Job Detail')
    context_object_name = 'import_job_model'
    pk_url_kwarg = 'job_pk'
    http_method_names = ['get']

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        import_job_model: ImportJobModel = self.object

        # Base queryset with all staged transactions for this job (annotated via manager)
        all_staged_qs = import_job_model.stagedtransactionmodel_set.select_related(
            'parent',
            'account_model',
            'unit_model',
            'vendor_model',
            'customer_model',
            'transaction_model',
            'matched_transaction_model',
            'import_job',
            'import_job__ledger_model',
        )

        pending_qs = all_staged_qs.is_pending()
        imported_qs = all_staged_qs.is_imported()
        ready_qs = all_staged_qs.is_ready_to_import()

        total_count = all_staged_qs.count()
        imported_count = imported_qs.count()
        pending_count = pending_qs.count()
        ready_count = ready_qs.count()

        progress_pct = 0
        if total_count:
            progress_pct = round((imported_count / total_count) * 100)

        context.update(
            {
                'page_title': self.PAGE_TITLE,
                'header_title': self.PAGE_TITLE,
                'header_subtitle': import_job_model.description,
                'header_subtitle_icon': 'solar:import-bold',
                'staged_all_qs': all_staged_qs,
                'staged_pending_qs': pending_qs,
                'staged_imported_qs': imported_qs,
                'staged_ready_qs': ready_qs,
                'progress': {
                    'total': total_count,
                    'imported': imported_count,
                    'pending': pending_count,
                    'ready': ready_count,
                    'pct': progress_pct,
                },
            }
        )
        return context


# -----------------
# UPDATE
# -----------------
class ImportJobModelUpdateView(ImportJobModelModelBaseView, UpdateView):
    template_name = 'django_ledger/data_import/import_job_update.html'
    context_object_name = 'import_job_model'
    pk_url_kwarg = 'job_pk'
    form_class = ImportJobModelUpdateForm

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        import_job_model: ImportJobModel = self.object
        ctx['page_title'] = 'Import Job Update'
        ctx['header_title'] = 'Import Job Update'
        ctx['header_subtitle'] = import_job_model.description
        ctx['header_subtitle_icon'] = 'solar:import-bold'
        return ctx

    def get_success_url(self):
        import_job_model: ImportJobModel = self.object
        return import_job_model.get_list_url()

    def form_valid(self, form):
        messages.add_message(
            self.request,
            level=messages.SUCCESS,
            message=_(f'Successfully updated Import Job {self.object.description}'),
            extra_tags='is-success',
        )
        return super().form_valid(form=form)


# -----------------
# DELETE
# -----------------
class ImportJobModelDeleteView(ImportJobModelModelBaseView, DeleteView):
    template_name = 'django_ledger/data_import/import_job_delete.html'
    context_object_name = 'import_job_model'
    pk_url_kwarg = 'job_pk'

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx['page_title'] = 'Delete Import Job'
        ctx['header_title'] = 'Delete Import Job'
        ctx['header_subtitle'] = self.object.description
        ctx['header_subtitle_icon'] = 'solar:import-bold'
        return ctx

    def get_success_url(self):
        import_job_model: ImportJobModel = self.object
        return import_job_model.get_list_url()


# -----------------
# ACTIONS (reset / stage / undo / unmatch)
# -----------------
class ImportJobModelResetView(ImportJobModelModelBaseView, DetailView):
    pk_url_kwarg = 'job_pk'
    http_method_names = ['post']

    def post(self, request, **kwargs):
        import_job_model: ImportJobModel = self.get_object()
        staged_txs_qs = import_job_model.stagedtransactionmodel_set.all()

        with transaction.atomic():
            # First pass: clear matches and undo imports
            for staged_tx in staged_txs_qs:
                # Clear matched links (no effect if none or not allowed)
                try:
                    staged_tx.unmatch(raise_exception=False)
                except Exception:
                    # Ignore any unexpected issues while unmatching during a bulk reset
                    pass

                # Undo created imports / receipts if any
                staged_tx.undo_import(raise_exception=False)

            # Second pass: delete children to collapse splits
            for staged_tx in list(staged_txs_qs):
                if staged_tx.is_children():
                    staged_tx.delete()

        messages.add_message(
            request,
            messages.SUCCESS,
            _('Import job reset. All matches cleared and imports undone.'),
            extra_tags='is-success',
        )

        return redirect(
            to=import_job_model.get_data_import_url(),
            permanent=False,
        )


class StagedTransactionUpdateView(ImportJobModelModelBaseView, DetailView):
    template_name = 'django_ledger/data_import/staged_tx_update.html'
    PAGE_TITLE = _('Import Job Staged Txs')
    context_object_name = 'staged_tx'
    pk_url_kwarg = 'staged_tx_pk'
    import_transactions = False
    form_class = StagedTransactionModelFormSet
    http_method_names = ['get', 'post']
    extra_context = {
        'show_details': False,
    }

    def get_queryset(self):
        if self.queryset is None:
            self.queryset = (
                StagedTransactionModel.objects.for_entity(entity_model=self.AUTHORIZED_ENTITY_MODEL)
                .for_import_job(
                    import_job_model=self.kwargs['job_pk'],
                )
                .select_related(
                    'import_job',
                    'import_job__ledger_model',
                    'import_job__ledger_model__entity',
                )
                .is_pending()
                .is_parent()
            )
        return self.queryset

    def get_context_data(self, txs_formset: StagedTransactionModelFormSet | None = None, **kwargs):
        context = super().get_context_data(**kwargs)

        staged_tx_model: StagedTransactionModel = self.object
        import_job_model: ImportJobModel = staged_tx_model.import_job

        context['page_title'] = import_job_model.description
        context['header_title'] = self.PAGE_TITLE
        context['header_subtitle'] = import_job_model.description
        context['header_subtitle_icon'] = 'tabler:table-import'

        staged_txs_formset = (
            StagedTransactionModelFormSet(
                entity_model=self.get_authorized_entity_instance(),
                import_job_model=import_job_model,
                staged_tx_pk=staged_tx_model,
            )
            if not txs_formset
            else txs_formset
        )

        context['formset'] = staged_txs_formset
        context['import_job_model'] = import_job_model

        return context

    def post(self, request, **kwargs):
        self.object = self.get_object()
        staged_tx: StagedTransactionModel = self.object
        import_job_model: ImportJobModel = staged_tx.import_job

        txs_formset = StagedTransactionModelFormSet(
            entity_model=self.AUTHORIZED_ENTITY_MODEL,
            import_job_model=import_job_model,
            staged_tx_pk=self.kwargs['staged_tx_pk'],
            data=request.POST,
        )
        is_import = False

        if txs_formset.has_changed():
            for tx_form in txs_formset:
                if any(
                    [
                        'account_model' in tx_form.changed_data,
                        'tx_split' in tx_form.changed_data,
                    ]
                ):
                    staged_transaction_model: StagedTransactionModel = tx_form.instance
                    staged_transaction_model.activity = None

            if txs_formset.is_valid():
                txs_formset.save()
                for tx_form in txs_formset:
                    if tx_form.has_changed():
                        staged_transaction_model: StagedTransactionModel = tx_form.instance

                        is_split = tx_form.cleaned_data['tx_split'] is True
                        is_import = tx_form.cleaned_data['tx_import'] is True
                        is_bundled = tx_form.cleaned_data['bundle_split'] is True

                        if is_split:
                            staged_transaction_model.add_split()
                        elif is_import:
                            selected_match = tx_form.cleaned_data.get('match_tx_model')
                            if selected_match is not None:
                                # Link to existing posted transaction via matched_transaction_model without creating a new JE
                                staged_transaction_model.matched_transaction_model = selected_match
                                staged_transaction_model.save(update_fields=['matched_transaction_model', 'updated'])
                            else:
                                if staged_transaction_model.can_migrate_receipt():
                                    staged_transaction_model.migrate_receipt(
                                        receipt_date=staged_transaction_model.date_posted,
                                        split_amount=not is_bundled,
                                    )
                                else:
                                    staged_transaction_model.migrate_transactions(split_txs=not is_bundled)

                # After processing, auto-collapse any parent that now has exactly one child
                parents_qs = (
                    import_job_model.stagedtransactionmodel_set.all()
                    .filter(parent__isnull=True)
                    .prefetch_related('split_transaction_set')
                )

                for parent in parents_qs:
                    children = list(parent.split_transaction_set.all())
                    if len(children) == 1:
                        child = children[0]
                        # Copy mapping fields from the remaining child back to the parent
                        parent.account_model = child.account_model
                        parent.unit_model = child.unit_model
                        parent.receipt_type = child.receipt_type
                        parent.vendor_model = child.vendor_model
                        parent.customer_model = child.customer_model
                        parent.bundle_split = True  # single transactions are treated as bundled
                        parent.save(
                            update_fields=[
                                'account_model',
                                'unit_model',
                                'receipt_type',
                                'vendor_model',
                                'customer_model',
                                'bundle_split',
                                'updated',
                            ]
                        )
                        # Remove the lone child so the parent becomes single again
                        child.delete()
            else:
                # formset not valid.....
                context = self.get_context_data(txs_formset=txs_formset, **kwargs)
                return self.render_to_response(context)

        messages.add_message(
            request,
            messages.SUCCESS,
            'Successfully saved transactions.',
            extra_tags='is-success',
        )

        if staged_tx.is_imported():
            return HttpResponseRedirect(redirect_to=import_job_model.get_detail_url())

        context = self.get_context_data(**kwargs)
        return self.render_to_response(context=context)


# Actions....
class StagedTransactionUndoView(ImportJobModelModelBaseView, View):
    http_method_names = ['post']

    def post(self, request, entity_slug, job_pk, staged_tx_pk, *args, **kwargs):
        import_job_model: ImportJobModel = get_object_or_404(self.get_queryset(), uuid__exact=job_pk)
        staged_txs_qs = import_job_model.stagedtransactionmodel_set.all()
        staged_tx = get_object_or_404(staged_txs_qs, uuid__exact=staged_tx_pk)
        try:
            staged_tx.undo_import()
            messages.add_message(
                request,
                messages.SUCCESS,
                _('Successfully undone import for transaction %(name)s.')
                % {'name': staged_tx.name or staged_tx.fit_id},
                extra_tags='is-success',
            )
        except StagedTransactionModelValidationError as e:
            messages.add_message(
                request,
                messages.ERROR,
                e.message,
                extra_tags='is-danger',
            )
        return redirect(
            to=import_job_model.get_detail_url(),
        )


class StagedTransactionUnmatchView(ImportJobModelModelBaseView, View):
    http_method_names = ['post']

    def post(self, request, entity_slug, job_pk, staged_tx_pk, *args, **kwargs):
        import_job_model: ImportJobModel = get_object_or_404(self.get_queryset(), uuid__exact=job_pk)
        staged_txs_qs = import_job_model.stagedtransactionmodel_set.all()

        staged_tx = get_object_or_404(staged_txs_qs, uuid__exact=staged_tx_pk)
        try:
            staged_tx.unmatch(commit=True)
            messages.add_message(
                request,
                messages.SUCCESS,
                _('Successfully cleared match for transaction %(name)s.')
                % {'name': staged_tx.name or staged_tx.fit_id},
                extra_tags='is-success',
            )
        except StagedTransactionModelValidationError as e:
            messages.add_message(
                request,
                messages.ERROR,
                e.message,
                extra_tags='is-danger',
            )
        return redirect(
            reverse(
                'django_ledger:import-job-detail',
                kwargs={'entity_slug': import_job_model.entity_slug, 'job_pk': import_job_model.uuid},
            )
        )


# Retired Views....
