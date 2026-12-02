Notes Rendering
===============

Django Ledger stores notes as plain text in the ``markdown_notes`` field of entities, bills, invoices, estimates,
purchase orders and journal entries. How those notes appear on a page is decided by one setting,
``DJANGO_LEDGER_NOTE_RENDERER``.

The Default Renderer
--------------------

Out of the box, notes are escaped and shown as plain text. Line breaks are kept. Anything that looks like HTML or
Markdown is shown exactly as typed, so ``**total**`` stays ``**total**`` and ``<b>total</b>`` stays visible as text.
Nothing a user types into a note can run in another user's browser.

The default needs no setting and no extra packages.

Using Your Own Renderer
-----------------------

A renderer is any function with this signature:

.. code-block:: python

    def render_note(text: str) -> str:
        ...

Django Ledger calls it with the raw note text and prints the returned string on the page **as is**, without escaping
it again. Your renderer is therefore responsible for making the output safe. Always run the HTML you produce through
a sanitizer such as ``nh3`` before returning it.

Point Django Ledger to your function with its dotted path:

.. code-block:: python

    # settings.py
    DJANGO_LEDGER_NOTE_RENDERER = 'myproject.markdown_notes.render_note'

Leave the setting unset (or set it to ``None``) to use the default. If the path cannot be imported, Django raises
``ImproperlyConfigured`` at startup and names the setting.

Django Ledger itself depends on none of the packages used below. Install them in **your own project**:

.. code-block:: shell

    pip install markdown nh3      # for Example 1
    pip install mistune nh3       # for Example 2

Example 1: Markdown and nh3
^^^^^^^^^^^^^^^^^^^^^^^^^^^

Raw HTML typed into a note is removed by ``nh3``. Links may only use ``http``, ``https`` or ``mailto``.

.. code-block:: python

    """
    Markdown notes renderer for Django Ledger.

    Turns the plain text stored in Django Ledger notes into HTML with the markdown package, then sanitizes that HTML with
    nh3 so only a short list of harmless tags reaches the page. Point DJANGO_LEDGER_NOTE_RENDERER at
    "myproject.markdown_notes.render_note" to use it.
    """

    import markdown
    import nh3
    from django.utils.safestring import SafeString, mark_safe


    class MarkdownNoteRenderer:
        """
        Renders Django Ledger notes written in Markdown as sanitized HTML.

        Markdown is compiled first. The resulting HTML is then cleaned by nh3, which keeps only ALLOWED_TAGS and
        ALLOWED_ATTRIBUTES, drops scripts and event handlers, and only lets links use ALLOWED_URL_SCHEMES.
        """

        MARKDOWN_EXTENSIONS: tuple[str, ...] = ('extra', 'sane_lists', 'nl2br')
        ALLOWED_TAGS: frozenset[str] = frozenset({
            'p', 'br', 'strong', 'em', 'code', 'pre', 'blockquote',
            'ul', 'ol', 'li', 'h1', 'h2', 'h3', 'h4', 'a', 'table', 'thead', 'tbody', 'tr', 'th', 'td',
        })
        ALLOWED_ATTRIBUTES: dict[str, frozenset[str]] = {'a': frozenset({'href', 'title'})}
        ALLOWED_URL_SCHEMES: frozenset[str] = frozenset({'http', 'https', 'mailto'})
        LINK_REL: str = 'noopener noreferrer nofollow'

        def render(self, text: str) -> SafeString:
            """
            Compiles the note from Markdown to HTML and returns the sanitized result, safe to print on a page.

            Parameters
            ----------
            text: str
                The raw note text, as stored on the model.

            Returns
            -------
            SafeString
                Sanitized HTML.
            """
            html = markdown.markdown(text, extensions=list(self.MARKDOWN_EXTENSIONS))
            clean_html = nh3.clean(
                html,
                tags=set(self.ALLOWED_TAGS),
                attributes={tag: set(names) for tag, names in self.ALLOWED_ATTRIBUTES.items()},
                url_schemes=set(self.ALLOWED_URL_SCHEMES),
                link_rel=self.LINK_REL,
            )
            return mark_safe(clean_html)


    MARKDOWN_NOTE_RENDERER = MarkdownNoteRenderer()


    def render_note(text: str) -> str:
        """Renders one Django Ledger note from Markdown to sanitized HTML."""
        return MARKDOWN_NOTE_RENDERER.render(text)

Example 2: mistune and nh3
^^^^^^^^^^^^^^^^^^^^^^^^^^

Raw HTML typed into a note is escaped by ``mistune``, so it shows as text. ``nh3`` then cleans the result as a second
line of defense.

.. code-block:: python

    """
    Mistune notes renderer for Django Ledger.

    Turns the plain text stored in Django Ledger notes into HTML with mistune, which escapes any raw HTML in the note,
    then sanitizes the result with nh3 as a second line of defense. Point DJANGO_LEDGER_NOTE_RENDERER at
    "myproject.mistune_notes.render_note" to use it.
    """

    import mistune
    import nh3
    from django.utils.safestring import SafeString, mark_safe


    class MistuneNoteRenderer:
        """
        Renders Django Ledger notes written in Markdown as sanitized HTML, using mistune.

        Raw HTML typed into a note is escaped by mistune, so it shows as text. The HTML that mistune produces is then
        cleaned by nh3, which keeps only ALLOWED_TAGS and ALLOWED_ATTRIBUTES and only lets links use ALLOWED_URL_SCHEMES.
        """

        MISTUNE_PLUGINS: tuple[str, ...] = ('strikethrough', 'table', 'url')
        ALLOWED_TAGS: frozenset[str] = frozenset({
            'p', 'br', 'strong', 'em', 'del', 'code', 'pre', 'blockquote',
            'ul', 'ol', 'li', 'h1', 'h2', 'h3', 'h4', 'a', 'table', 'thead', 'tbody', 'tr', 'th', 'td',
        })
        ALLOWED_ATTRIBUTES: dict[str, frozenset[str]] = {'a': frozenset({'href', 'title'})}
        ALLOWED_URL_SCHEMES: frozenset[str] = frozenset({'http', 'https', 'mailto'})
        LINK_REL: str = 'noopener noreferrer nofollow'

        def __init__(self) -> None:
            self.markdown = mistune.create_markdown(escape=True, hard_wrap=True, plugins=list(self.MISTUNE_PLUGINS))

        def render(self, text: str) -> SafeString:
            """
            Compiles the note from Markdown to HTML and returns the sanitized result, safe to print on a page.

            Parameters
            ----------
            text: str
                The raw note text, as stored on the model.

            Returns
            -------
            SafeString
                Sanitized HTML.
            """
            html = self.markdown(text)
            clean_html = nh3.clean(
                html,
                tags=set(self.ALLOWED_TAGS),
                attributes={tag: set(names) for tag, names in self.ALLOWED_ATTRIBUTES.items()},
                url_schemes=set(self.ALLOWED_URL_SCHEMES),
                link_rel=self.LINK_REL,
            )
            return mark_safe(clean_html)


    MISTUNE_NOTE_RENDERER = MistuneNoteRenderer()


    def render_note(text: str) -> str:
        """Renders one Django Ledger note from Markdown to sanitized HTML."""
        return MISTUNE_NOTE_RENDERER.render(text)

Testing Your Renderer
---------------------

Before deploying, check that your renderer keeps scripts out and still renders Markdown:

.. code-block:: python

    from myproject.markdown_notes import render_note

    assert '<script' not in render_note('<script>alert(1)</script> hello')
    assert '<strong>bold</strong>' in render_note('**bold** text')
