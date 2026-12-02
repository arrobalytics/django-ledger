Upgrade Notes
=============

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
