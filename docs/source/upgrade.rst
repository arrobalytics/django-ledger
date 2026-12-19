Upgrade Notes
=============

Upgrading to v0.9.4.1
---------------------

What Changed
^^^^^^^^^^^^

- **OFX import is a commercial feature.** The free package no longer reads OFX files. As announced in v0.9.4, the OFX
  upload view (``ImportJobModelCreateView``), its form (``ImportJobModelCreateForm``), its template
  (``django_ledger/data_import/import_job_create.html``) and the ``django_ledger.io.ofx`` module are removed. OFX import
  is planned to return as part of a separate commercial module.
- **ofxtools is no longer a dependency.** It was removed from ``pyproject.toml``, ``uv.lock`` and the exported
  requirement files. You can uninstall it unless your own code uses it.
- **The data-import-ofx URL still works.** ``django_ledger:data-import-ofx`` keeps its name and path
  (``<entity_slug>/import-ofx/`` under the data-import routes), so links and ``reverse()`` calls keep working. It now
  shows a page explaining that OFX import is a commercial feature, with a link to the upgrade page and a link back to
  the import job list. It needs the same login and entity access as the other data-import pages.
- **POSTs to the old upload path get 405.** The page only answers GET.
- **Template overrides of** ``import_job_create.html`` **are no longer used.** To change the new page, override
  ``django_ledger/data_import/ofx_import_commercial.html``.
- **Your data is not changed.** There is no migration. Import jobs and staged transactions you already have keep
  working, and so do their review screens: match, split, import, undo and unmatch. ``ImportJobModel`` and
  ``StagedTransactionModel`` stay in the free package, so you can build your own import on top of them.

New Setting
^^^^^^^^^^^

``DJANGO_LEDGER_COMMERCIAL_UPGRADE_URL``
    Where the OFX import page links to. Defaults to ``https://djangoledger.com``
    (``django_ledger.settings.DEFAULT_COMMERCIAL_UPGRADE_URL``). The page reads it on each request.

    .. code-block:: python

        # settings.py
        DJANGO_LEDGER_COMMERCIAL_UPGRADE_URL = 'https://example.com/upgrade'

If You Still Need OFX Upload
^^^^^^^^^^^^^^^^^^^^^^^^^^^^

Pin Django Ledger below v0.9.4.1 until you have a replacement:

.. code-block:: text

    django-ledger>=0.9.4,<0.9.4.1

Upgrading to v0.9.4
-------------------

What Changed
^^^^^^^^^^^^

- **Navbar logout.** The navbar logout control is a form that POSTs to the ``django_ledger:logout`` URL with a CSRF
  token. A GET to that URL is still refused and does not end the session. If you override
  ``django_ledger/includes/nav.html``, keep your logout control a POST form that includes ``{% csrf_token %}``.
- **Currency symbol markup.** On the bill and invoice update pages, each Bill/Invoice State and Ledger State amount is
  wrapped in a ``<span class="djl-state-amount">``. The text, the amounts and the symbol spacing set by
  ``DJANGO_LEDGER_CURRENCY_SYMBOL`` and ``DJANGO_LEDGER_SPACED_CURRENCY_SYMBOL`` are the same as before.
- **No migrations and no setting changes.** Nothing in this release changes stored data or the settings you use.

Notice: OFX Import Leaves the Free Tier in v0.9.4.1
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

The next point release, **v0.9.4.1**, removes OFX file import from the free Django Ledger package. OFX import is
planned to return as part of a separate commercial module.

What stays the same in v0.9.4.1:

- The ``django_ledger:data-import-ofx`` URL keeps its name and path, so links and ``reverse()`` calls keep working.
  It serves a page explaining that OFX import is not part of the free package, with a link set by the new
  ``DJANGO_LEDGER_COMMERCIAL_UPGRADE_URL`` setting (default ``https://djangoledger.com``).
- Import jobs and staged transactions you already have keep working, and their models stay in the free package, so
  you can still build your own import on top of them.

What goes away in v0.9.4.1:

- The OFX upload form and the code that reads OFX files, and the ``ofxtools`` dependency.
- POSTs to the old upload path are refused (HTTP 405), and template overrides of
  ``django_ledger/data_import/import_job_create.html`` are no longer used.

If you rely on uploading OFX files, pin Django Ledger below v0.9.4.1 until you have a replacement:

.. code-block:: text

    django-ledger>=0.9.4,<0.9.4.1

Upgrading to v0.9.3.1
---------------------

What Changed
^^^^^^^^^^^^

- **Notes are plain text.** Notes on entities, bills, invoices, estimates, purchase orders and journal entries are
  now escaped and shown as plain text, with line breaks kept. Earlier versions compiled notes from Markdown and printed
  the resulting HTML without sanitizing it, which let anyone who could edit a note run scripts in other users'
  browsers.
- **Markdown is no longer a dependency.** The ``markdown`` package was removed from Django Ledger's requirements,
  which keeps the install smaller and leaves the choice of rich-text renderer to each site.
- **Bill detail fix.** The report subtitle built from the vendor name on the bill detail page is now URL-encoded, so a
  vendor name can no longer inject markup into the page.
- **Your data is not changed.** No migration touches stored notes. Notes keep exactly the text they had.

What You Will See
^^^^^^^^^^^^^^^^^

- Markdown syntax such as ``**bold**``, ``# Heading`` or ``- item`` now shows as typed.
- HTML saved in a note, for example by an older version or an import, now shows as literal text such as
  ``<b>Paid</b>``.

The HTML-in-Notes Warning
^^^^^^^^^^^^^^^^^^^^^^^^^

The first time the default renderer shows a note that contains HTML, Django Ledger warns you, **once per process**:

    Django Ledger found HTML in a stored note. Notes are plain text since 0.9.3.1, so the HTML is shown as literal
    text. Clean up the stored notes, or set DJANGO_LEDGER_NOTE_RENDERER to your own renderer. This warning is shown
    once per process.

It is sent two ways:

- as a ``DjangoLedgerDeprecationWarning`` (a ``DeprecationWarning``), which you will see in test runs and with
  ``python -W default``. Python hides deprecation warnings by default in production;
- as a ``WARNING`` record on the ``django_ledger.notes`` logger, so it reaches your normal logs.

The note is always escaped, whether or not the warning is shown.

How to Silence It
^^^^^^^^^^^^^^^^^

Pick one:

1. **Clean up the notes.** Edit the affected notes and remove the HTML. The warning stops once no note with HTML is
   rendered.
2. **Use your own renderer.** Set ``DJANGO_LEDGER_NOTE_RENDERER`` to your own function (see :doc:`notes_renderer`).
   The warning only comes from the default renderer.
3. **Filter it.** If you have reviewed your notes and accept the plain-text display:

   .. code-block:: python

       # settings.py
       import warnings

       from django_ledger.models.deprecations import DjangoLedgerDeprecationWarning

       warnings.filterwarnings('ignore', category=DjangoLedgerDeprecationWarning)

       LOGGING = {
           'version': 1,
           'disable_existing_loggers': False,
           'loggers': {
               'django_ledger.notes': {'level': 'ERROR'},
           },
       }

   Merge the ``loggers`` entry into your existing ``LOGGING`` setting if you already have one.

Keeping Markdown Rendering
^^^^^^^^^^^^^^^^^^^^^^^^^^

Self-hosted and commercial sites that want Markdown can keep it with a few lines in their own project: install
``markdown`` (or ``mistune``) and ``nh3``, add a ``render_note(text: str) -> str`` function, and set:

.. code-block:: python

    DJANGO_LEDGER_NOTE_RENDERER = 'myproject.markdown_notes.render_note'

Two complete, tested examples are in :doc:`notes_renderer`. Django Ledger does not install these packages for you,
and no ``pip install django-ledger[...]`` extra is provided for them.

Templates
^^^^^^^^^

If you override ``django_ledger/includes/card_markdown.html``, note that it now wraps the new
``django_ledger/includes/card_notes.html``. Do not add ``|safe`` or ``{% autoescape off %}`` back to the notes output.
