"""App-origin security headers (SDR-4437 CRITICAL-1, PR-1a).

Sets browser hardening headers on every response that flows back through
the middleware stack (known limit: raw 500s from genuinely unhandled
exceptions are synthesized by Starlette's ``ServerErrorMiddleware``
outside all user middleware and are NOT stamped; those bodies are
``text/plain`` and non-executable), plus a
Content-Security-Policy differentiated by response type:

- HTML documents (the SPA index/catch-all AND the Google OAuth callback
  popup, which carries inline <script>) get ``DOCUMENT_CSP``. Two
  constraints rule out a strict policy here:

  1. srcdoc inheritance: slides render in ``srcdoc`` iframes, and srcdoc
     documents inherit the embedding document's CSP in addition to their
     own SLIDE_CSP meta tag (both policies enforce; most restrictive
     wins). A ``default-src 'self'`` header on the SPA would block every
     slide's inline <script>, Chart.js/Tailwind CDN loads, and Google
     Fonts — breaking slide rendering app-wide. The document policy must
     therefore be a superset of SLIDE_CSP's allowances
     (``src/utils/html_safety.py``; sync-tested in
     ``tests/unit/test_export_csp.py``).
  2. Inline styles: the React app uses ``style={{...}}`` attributes and
     Radix UI injects inline styles at runtime; CSP hashes apply to
     <style>/<script> *elements*, not style *attributes*, so
     ``style-src`` needs 'unsafe-inline'.
  3. Monaco: the editors load from jsDelivr via @monaco-editor/react, the
     JS through ``script-src`` and ``editor.main.css`` as a stylesheet
     link, so ``style-src`` also allows ``https://cdn.jsdelivr.net``.
     Without it the sheet is blocked and the editor renders broken (its
     input textarea shows as a stray box above the text). Given
     'unsafe-inline' already, the origin adds no real style-injection
     surface; ``script-src`` already trusts it.

  ``script-src 'unsafe-inline'`` + CDNs is a deliberate, documented
  trade-off forced by srcdoc inheritance: slides remain confined by the
  stricter SLIDE_CSP meta policy (connect-src 'none', form-action
  'none', no eval) plus the html_safety.py scanner, and any header at
  all is a strict improvement over the previous no-CSP state.

  SDR-4437 M-CSP — ACCEPTED RESIDUAL (pending SE sign-off). M-CSP asks
  to move ``script-src`` off ``'unsafe-inline'`` to hashes/nonces. That
  is infeasible here and was verified:
    * The SPA's own document has NO inline <script> — index.html loads a
      single external module (``/src/main.tsx``), already covered by
      ``'self'``. So the SPA itself does not need 'unsafe-inline'.
    * The 'unsafe-inline' exists ONLY for the srcdoc slide iframes, whose
      generated HTML contains arbitrary inline <script> (Chart.js init,
      etc.) and which inherit THIS document policy in addition to their
      own SLIDE_CSP meta (both enforce; most restrictive wins).
    * Per CSP2+, adding any nonce or hash to ``script-src`` makes the
      browser IGNORE 'unsafe-inline'. A nonce on the parent would
      therefore disable inline execution for the inherited srcdoc slide
      scripts and break slide rendering app-wide — you cannot have
      "nonce + unsafe-inline" both take effect.
  Removing it would require re-architecting slides away from srcdoc
  (backend-served ``src`` iframes), which the frame-ancestors / no-src
  design above deliberately avoids. The residual is bounded: slides stay
  confined by SLIDE_CSP (an egress boundary) + the html_safety scanner,
  and the DOCUMENT_CSP ⊇ SLIDE_CSP superset invariant is locked by
  tests/unit/test_export_csp.py::test_document_csp_header_is_superset_of_slide_csp.

- Everything else (JSON APIs, assets, SSE) gets the deny-all
  ``API_CSP`` — nothing executes in a JSON response.

``frame-ancestors 'none'`` / ``X-Frame-Options: DENY`` is safe for every
unmarked response: all in-app slide iframes use ``srcdoc``, and the Google
OAuth callback opens as a popup, not an iframe.

- The one exception is the three html-it files served by
  ``GET /api/sessions/{id}/htmlit/{file}`` (``deck.html``,
  ``deck_presenter.html``, ``runbook.html``). Tellr frames them with a
  backend-served ``src``. The route marks each response with
  ``HTMLIT_DECK_MARKER``; this middleware drops the marker and swaps the
  policy. Both html-it policies open with a CSP ``sandbox`` that has no
  ``allow-same-origin`` and no ``allow-forms``. The page gets an opaque
  origin: its own script runs, but it cannot read Tellr's cookies or
  storage, or call Tellr's API as the user. ``Referrer-Policy`` becomes
  ``no-referrer``; ``nosniff`` and HSTS stay.

  * ``"deck"`` (``deck.html``) gets ``HTMLIT_DECK_CSP`` and no
    ``X-Frame-Options``. html-it's presenter frames the deck in its
    previews, and the presenter is sandboxed too, so its opaque origin
    never matches ``'self'``; a frame-ancestors rule would block it. The
    framed deck has no access to Tellr and no action that changes anything.
  * ``"page"`` (the presenter and the runbook) gets ``HTMLIT_PAGE_CSP``,
    which adds ``frame-ancestors 'self'``, and ``X-Frame-Options:
    SAMEORIGIN``.

``frame-src 'self'`` does not affect the srcdoc slide iframes: a srcdoc
document loads no URL (its address is the local scheme ``about:srcdoc``,
no fetch occurs), and per CSP3 local-scheme handling plus current
Chrome/Firefox/Safari behavior it is NOT subject to frame-src source
matching — even ``frame-src 'none'`` pages can create srcdoc iframes.
Instead it inherits this document policy, which is exactly the
srcdoc-inheritance constraint handled above. Pre-decided fallback if a
browser ever refuses the slide iframe with a frame-src violation
("Refused to frame ..."): ``frame-src 'self' about:`` — the ``about:``
scheme-source matches ``about:srcdoc`` (the historical workaround for
old-Chrome behavior that did URL-match about: frames).
"""

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

# CSP for HTML document responses: union of SPA needs and SLIDE_CSP
# allowances (kept a superset of SLIDE_CSP by test_export_csp.py).
DOCUMENT_CSP = (
    "default-src 'self'; "
    "script-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net https://cdn.tailwindcss.com; "
    "style-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net https://fonts.googleapis.com; "
    "img-src 'self' data:; "
    "font-src 'self' data: https://cdn.jsdelivr.net https://fonts.gstatic.com; "
    "connect-src 'self'; "
    "frame-src 'self'; "
    "frame-ancestors 'none'; "
    "object-src 'none'; "
    "base-uri 'none'"
)

# CSP for everything else.
API_CSP = "default-src 'none'; frame-ancestors 'none'"

# The three html-it files (see the module docstring). The route sets the
# marker header to "deck" or "page"; the middleware removes it.
HTMLIT_DECK_MARKER = "x-tellr-htmlit"
HTMLIT_DECK_CSP = (
    "sandbox allow-scripts allow-popups allow-popups-to-escape-sandbox allow-modals allow-downloads; "
    "default-src 'none'; "
    "script-src 'unsafe-inline' https://cdn.jsdelivr.net; "
    "style-src 'unsafe-inline' https://fonts.googleapis.com; "
    "font-src data: https://fonts.gstatic.com; "
    "img-src data: blob:; "
    "connect-src https://cdn.jsdelivr.net https://fonts.googleapis.com https://fonts.gstatic.com; "
    "frame-src 'self'; "
    "form-action 'none'; "
    "base-uri 'none'; "
    "object-src 'none'"
)
HTMLIT_PAGE_CSP = HTMLIT_DECK_CSP + "; frame-ancestors 'self'"

_STATIC_HEADERS = {
    "X-Frame-Options": "DENY",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "same-origin",
    "Strict-Transport-Security": "max-age=31536000; includeSubDomains",
}


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    """Stamp security headers on every response (registered outermost)."""

    async def dispatch(self, request: Request, call_next) -> Response:
        response = await call_next(request)
        for name, value in _STATIC_HEADERS.items():
            response.headers[name] = value
        kind = response.headers.get(HTMLIT_DECK_MARKER)
        if kind is not None:
            del response.headers[HTMLIT_DECK_MARKER]
            response.headers["Referrer-Policy"] = "no-referrer"
            if kind == "deck":
                response.headers["Content-Security-Policy"] = HTMLIT_DECK_CSP
                del response.headers["X-Frame-Options"]
            else:
                response.headers["Content-Security-Policy"] = HTMLIT_PAGE_CSP
                response.headers["X-Frame-Options"] = "SAMEORIGIN"
            return response
        content_type = response.headers.get("content-type", "")
        if content_type.startswith("text/html"):
            response.headers["Content-Security-Policy"] = DOCUMENT_CSP
        else:
            response.headers["Content-Security-Policy"] = API_CSP
        return response
