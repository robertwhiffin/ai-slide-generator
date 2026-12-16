"""Export endpoints for PDF and PPTX generation."""

import asyncio
import json
import logging
import re
import tempfile
from pathlib import Path
from typing import Optional
from urllib.parse import quote

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel

from src.api.routes._htmlit_guard import refuse_if_htmlit
from src.api.routes._authz import (
    _check_deck_permission_for_session,
    _require_export_job_access,
    require_admin,
)
from src.api.services.chat_service import get_chat_service
from src.database.models.profile_contributor import PermissionLevel
from src.services.html_to_pptx import HtmlToPptxConverterV3, PPTXConversionError
from src.utils.html_safety import (
    SLIDE_CSP_META,
    SLIDE_ROOT_RESET_STYLE,
    scan_html_for_unsafe_patterns,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/export", tags=["export"])


def attachment_disposition(name: str) -> str:
    """The ``Content-Disposition`` of a download named ``name`` (RFC 6266).

    A header value is latin-1 on the wire, and a deck's title need not be: a title
    in Japanese passes the routes' own clean-up (``str.isalnum`` is true of kana
    and kanji), and a header holding it fails the whole response. So a name that
    is not ASCII goes in ``filename*`` (RFC 5987: UTF-8, percent-encoded), after
    an ASCII ``filename`` for a client that reads only that: the name with each
    run of other characters left out, or ``download`` where nothing is left of its
    stem. An ASCII name is written as it always was. ``name`` is one a route has
    cleaned already (letters, digits, ``-`` and ``_``, then its extension).
    """
    if name.isascii():
        return f'attachment; filename="{name}"'
    stem, dot, extension = name.rpartition(".")
    if not dot or not extension.isascii():
        stem, dot, extension = name, "", ""
    ascii_stem = re.sub(r"[^\x00-\x7f]+", "", stem).strip("_.")
    fallback = f"{ascii_stem or 'download'}{dot}{extension}"
    return f"attachment; filename=\"{fallback}\"; filename*=UTF-8''{quote(name, safe='')}"


class ChartImage(BaseModel):
    """Chart image data from client-side capture."""
    canvas_id: str  # Canvas ID or index (e.g., "chart_0", "my_chart")
    base64_data: str  # Base64 PNG data URL (data:image/png;base64,...)


class ExportPPTXRequest(BaseModel):
    """Request to export slides to PPTX."""
    session_id: str  # Session ID to get slides from
    use_screenshot: bool = True  # Whether to use screenshot for charts
    chart_images: Optional[list[list[ChartImage]]] = None  # Chart images per slide (client-side captured)


# WF-03. `@import` is only valid before every other rule of ITS OWN STYLESHEET, and this
# document used to inject `*{}` and `html,body{}` ahead of the deck's CSS in a SINGLE
# `<style>` — so a deck whose CSS OPENS with a webfont `@import` had that rule silently
# discarded. Measured: 0 font faces in the export against 35 in the UI, which was the whole
# of the long-unexplained 38.25 px per-component residual on the DS-OFF deck.
#
# The fix is STRUCTURAL, and it is the reason there is no CSS parsing here. Two `<style>`
# elements are two stylesheets, so the deck gets its OWN `<style>`: its leading `@import` is
# then already first in its own sheet and valid with NO rewriting at all. Cascade order
# between separate `<style>` elements is document order, so resets-then-deck-then-resets
# keeps exactly the precedence the single combined sheet had.
#
# MEASURED IN CHROMIUM under the real SLIDE_CSP: combined -> 1 sheet, 0 font faces, import
# dead; split -> 2 sheets, font faces registered, import applied; and with a reset and the
# deck setting the same property at equal specificity, the DECK still wins on order.
#
# This REPLACES a hand-written leading-`@charset`/`@import` scanner that lived here. Three
# rounds of review found four tokenizer defects in it (`str.isspace()` accepting NBSP, an
# unescaped top-level `\)`, a lone `@charset` rewriting the document, an ASCII-only ident
# guard) and then a fifth (`@layer name;` may legally precede `@import`, which it missed,
# re-losing the font for ordinary modern CSS). Every one of those was a bug in DECIDING what
# the deck's CSS means. Emitting the deck's CSS VERBATIM in its own sheet removes the need to
# decide, so that entire class of defect is now unreachable rather than patched: NUL bytes,
# top-level `<!--`, a lone CR inside a string, escaped at-keywords and `@layer` are all
# simply the browser's business, exactly as they are in the deck's own stylesheet.


def build_slide_html(slide: dict, slide_deck: dict) -> str:
    """Build complete HTML for a single slide.

    Args:
        slide: Slide dictionary with html content
        slide_deck: Full slide deck with css, scripts, etc.

    Returns:
        Complete HTML string for the slide
    """
    slide_id = slide.get("slide_id", "unknown")
    raw_slide_html = slide.get("html", "")
    external_scripts = slide_deck.get("external_scripts", [])
    deck_css = slide_deck.get("css", "")
    deck_scripts = slide_deck.get("scripts", "")

    # Clean up deck_scripts: remove any trailing extra IIFE closings
    # deck_scripts should be a series of (function() { ... })(); blocks
    # but sometimes there might be an extra })(); at the end
    if deck_scripts:
        # Remove any trailing })(); that might be extra
        deck_scripts = deck_scripts.rstrip()
        # Count opening and closing IIFEs
        iife_open = deck_scripts.count('(function() {')
        iife_close = deck_scripts.count('})();')

        # If there are more closings than openings, remove the extra ones
        if iife_close > iife_open:
            logger.warning(
                f"deck_scripts has {iife_close} IIFE closings but only {iife_open} openings. "
                "Removing extra closings.",
                extra={"slide_id": slide_id}
            )
            # Remove trailing })(); until counts match
            while iife_close > iife_open and deck_scripts.rstrip().endswith('})();'):
                deck_scripts = deck_scripts.rstrip()[:-6].rstrip()  # Remove })();
                iife_close -= 1

        # Validate deck_scripts doesn't contain incomplete try-catch blocks
        try_count = len(re.findall(r'\btry\s*\{', deck_scripts))
        catch_finally_count = len(re.findall(r'\b(catch|finally)\s*\(', deck_scripts))
        if try_count > catch_finally_count:
            logger.warning(
                f"deck_scripts contains {try_count} try blocks but only {catch_finally_count} catch/finally blocks. "
                "This may cause syntax errors.",
                extra={"slide_id": slide_id}
            )

    # NO `crossorigin` — deliberately, and it must stay that way (WM-02).
    #
    # `crossorigin="anonymous"` turns these into CORS requests. cdn.tailwindcss.com
    # answers with a 302 and no CORS headers, so the request failed with
    # net::ERR_FAILED and Tailwind's Preflight never landed — measured consequence
    # on a DS-OFF deck: h3 rendered 22px/600 in the exported file against
    # 16px/400 on screen, up to 38.25 px of per-component drift and a heading
    # losing a line to re-wrap. The frontend surfaces emit the same tag WITHOUT the
    # attribute (see buildSlideDocument in frontend/src/services/slideDocument.ts)
    # and it loads, so dropping it is parity with what the user actually saw.
    #
    # Safe to drop on its own because there is NO `integrity` attribute here: with
    # SRI present, removing `crossorigin` would block the script outright and turn
    # a 38 px drift into no styling at all.
    scripts_html = "\n".join([
        f'    <script src="{src}"></script>'
        for src in external_scripts
    ])

    # AISEC-248: detection-layer parity with the generation gate. The CSP below
    # is the runtime enforcement (it contains the huashu/Playwright render and
    # the standalone HTML download); this scan logs anything the gate should
    # already have rejected at generation time, so an off-path construct that
    # reached export is still observable. We scan the slide body, deck scripts
    # AND the external-script tags so a non-allowlisted <script src> host (which
    # CSP silently blocks at runtime) is still surfaced. Non-blocking: the deck
    # is already persisted, and the frontend render contains it the same way.
    findings = scan_html_for_unsafe_patterns(
        f"{raw_slide_html}\n{deck_scripts}\n{scripts_html}"
    )
    if findings:
        logger.warning(
            "Unsafe patterns in exported slide HTML (contained by CSP, not blocked)",
            extra={"slide_id": slide_id, "patterns": findings},
        )

    # THE FIRST RESET SHEET BELOW IS SCOPED TO `html, body`, NEVER UNIVERSAL.
    #
    # A universal reset — border-box plus zeroed margin and padding, on every
    # element — used to sit there. It laid slide DESCENDANTS out border-box and
    # margin-free in the export while every preview surface lays them out
    # content-box with UA margins, which is the box model Claude Design ground
    # truth uses. That cost up to 69.87 px of per-component drift here, on the
    # same 6 live slides the standalone builder diverged on by the same mechanism.
    #
    # This shell needs no box model of its own: it is a fixed 1280x720 document
    # whose padding is zeroed both above and (after deck CSS) below, so the two
    # box models are provably identical for html/body here. The standalone
    # MULTI-slide builder does pad `body`, so it keeps `box-sizing` on its shell —
    # see buildStandaloneDeckDocument in frontend/src/services/slideDocument.ts.
    #
    # Deliberately a `#` comment and NOT part of the f-string. Anything inside the
    # f-string is EMITTED into every exported document, where it displaces useful
    # deck CSS from the ~15,000-char budget `_truncate_html` hands the LLM — an
    # oversize injected stylesheet driving that budget negative is what produced
    # the all-placeholder export bug (WF-01). Keep every rendered comment to one
    # short line and put the reasoning here instead.
    #
    # There is NO 2000-char sheet-role classifier, despite what this comment used
    # to claim. Nothing in src/ or tests/ keys off a stylesheet's length; the tests
    # identify sheets POSITIONALLY (`blocks[0..2]`, `len(blocks) == 3`) and by
    # content (the deck's sheet is the one equal to the deck's CSS verbatim), so
    # budgeting against that supposed cap would be budgeting against nothing. The
    # real cost is the LLM budget above.
    # Pinned by tests/unit/test_preview_box_model_parity.py.
    #
    # NO SLIDE-HOST FRAME CONTRACT HERE, DELIBERATELY. A contract framing `body`
    # and stretching its CHILD to `position: absolute !important; inset: 0
    # !important; width/height: 100% !important` was injected into this sheet at
    # 0.4.2.dev17 and is REVERTED, because on the huashu path it destroyed tables.
    #
    # The converter that path ran then read every `<td>/<th>`'s bounding rect and
    # re-emitted each cell as an absolutely positioned <div> carrying its own
    # `left/top/width/height` as NON-important INLINE styles, appended to `body`.
    # Every cell was therefore a DIRECT CHILD of `body` by the time it walked the
    # page, so a stylesheet `!important` rule on `body > *` outranked each cell's
    # inline position and collapsed all of them onto one rect. Measured on a real
    # 21-cell deck: distinct cell rects in ppt/slides/slide1.xml went 42 -> 11,
    # with 12 shapes stacked at (12.0, 349.8) and 12 more at (0.0, 719.5).
    #
    # The document itself was unchanged by this — `body` has exactly one rendered
    # child before scripts run — so a document-level geometry probe read 0.00 px
    # and was structurally blind to the defect: an EMIT-TIME regression, which only
    # diffing the emitted slide XML could see. The snapshot engine that replaced
    # that converter appends nothing to `body`, but it reads the page as laid out,
    # so whatever a contract changes in that layout reaches the deck.
    #
    # What the contract was for (a section-wrapped design-system deck whose ground
    # never paints) is handled on the capture surfaces by aiming at the slide ROOT
    # instead — see `findSlideRoot` in frontend/src/services/slideDocument.ts. That
    # locator injects no CSS, so it cannot perturb the export's geometry. This path
    # never needed the contract regardless: the sidecar reads
    # `getComputedStyle(root).backgroundColor`, and a 1280x0 element still computes
    # the right colour, so the .pptx was immune here BY CONSTRUCTION.
    #
    # NO FONT ON THE SHELL, DELIBERATELY: inherited text gets exactly what the
    # UI's document gives it. This sheet used to set `html, body {
    # font-family: 'Inter', 'Segoe UI', system-ui, -apple-system, sans-serif }`,
    # which buildSlideDocument (frontend/src/services/slideDocument.ts) never
    # set. Text that takes its font from `body` was then drawn in the browser's
    # default face on screen (Times on the Mac) and in SF, or the container's
    # fallback, in the export, and broke its lines elsewhere: a real deck's "So
    # what" paragraph was 4 lines in the UI and 5 in the export. The shell
    # declares no inherited property the UI's shell does not, which
    # tests/unit/test_export_document_ui_parity.py pins against the TS source.
    complete_html = f"""<!DOCTYPE html>
<html lang="en">
<head>
  {SLIDE_CSP_META}
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>{slide_deck.get("title", "Slide")} - Slide {slide.get("slide_id", "")}</title>
{scripts_html}
  <style>
    /* Shell-scoped, never universal: slide content stays content-box, as in every preview. */
    html, body {{
      width: 1280px;
      height: 720px;
      margin: 0;
      padding: 0;
      overflow: hidden;
      background: #ffffff;
    }}
  </style>
  <style>{deck_css}</style>
  <style>
    /* After deck CSS: the fixed-frame document owns its OWN box (WM-01).
       The html/body rule above is emitted BEFORE the deck, so a deck-authored
       `body {{ padding: 48px 0; gap: 48px }}` — real generator output — used to win
       on order and translate the WHOLE slide down: `.slide` measured at y=48, and
       the .pptx carried that offset on every positioned component (dy 46-48 px)
       including the background rectangle, whose bottom then sat at 768 inside a
       720 frame. So: a 48 px unpainted band at the top of every exported slide and
       48 px of content pushed past the clip.
       Restated HERE, after the deck, exactly as the frontend preview surfaces
       already do it (SLIDE_PREVIEW_RESET_STYLE is appended after the deck CSS in
       buildSlideDocument), so the export agrees with what the user saw on screen.
       Deliberately NOT added to the shared SLIDE_ROOT_RESET_STYLE: that constant is
       also injected into the standalone MULTI-slide export, whose scrolling layout
       depends on `body {{ padding: 40px 20px }}`.
       No `!important`, matching the frontend rule: it wins by ORDER at equal
       specificity, so both surfaces treat a deck's `!important` body padding the
       same way and cannot drift apart. That ORDER now spans separate `<style>`
       elements — the deck has a stylesheet of its own so its leading `@import`
       stays valid (WF-03) — and the cascade orders separate sheets by DOCUMENT
       ORDER, so this later sheet still wins exactly as it did inside one block. */
    html, body {{
      margin: 0;
      padding: 0;
    }}
    /* After deck CSS: flatten the slide root (outer margin / radius / shadow) —
       inside this fixed 1280x720 overflow:hidden document a root margin
       shifts content past the clip and truncates the export's bottom edge
       (same neutralization as every other surface). */
    {SLIDE_ROOT_RESET_STYLE}
  </style>
</head>
<body>
{raw_slide_html}
  <script>
    // Chart initialization (client-side capture now used instead of server-side)
    (function() {{
      function initCharts() {{
        console.log('[CHART_INIT] Starting chart initialization process...');

        // Step 1: Wait for Chart.js to be fully loaded and ready
        function waitForChartJs(callback, maxAttempts = 200) {{
          let attempts = 0;
          const check = () => {{
            attempts++;
            // Check if Chart.js is loaded AND has the Chart constructor
            if (typeof Chart !== 'undefined' && typeof Chart.prototype !== 'undefined') {{
              console.log('[CHART_INIT] Chart.js loaded after ' + attempts + ' attempts');
              // Additional check: ensure Chart.js is fully initialized
              try {{
                // Test if Chart constructor works
                const testCanvas = document.createElement('canvas');
                testCanvas.width = 1;
                testCanvas.height = 1;
                const testCtx = testCanvas.getContext('2d');
                if (testCtx) {{
                  // Chart.js is ready, wait a bit more for stability
                  setTimeout(callback, 500);
                }} else {{
                  setTimeout(check, 50);
                }}
              }} catch (e) {{
                console.warn('[CHART_INIT] Chart.js test failed, retrying...', e);
                setTimeout(check, 100);
              }}
            }} else if (attempts < maxAttempts) {{
              setTimeout(check, 50); // Check more frequently
            }} else {{
              console.error('[CHART_INIT] Chart.js failed to load after ' + maxAttempts + ' attempts');
              // Try manual load as fallback
              const script = document.createElement('script');
              script.src = 'https://cdn.jsdelivr.net/npm/chart.js@4/dist/chart.umd.js';
              script.crossOrigin = 'anonymous';
              script.onload = () => {{
                console.log('[CHART_INIT] Chart.js loaded manually, waiting for initialization...');
                setTimeout(callback, 1000);
              }};
              script.onerror = () => {{
                console.error('[CHART_INIT] Failed to load Chart.js manually');
                // Still try to proceed - maybe it's already loaded
                setTimeout(callback, 1000);
              }};
              document.head.appendChild(script);
            }}
          }};
          check();
        }}

        // Step 2: Initialize charts after Chart.js is ready
        waitForChartJs(() => {{
          try {{
            console.log('[CHART_INIT] Chart.js ready, setting up canvases...');

            // Find all canvas elements
            const canvases = document.querySelectorAll('canvas');
            console.log('[CHART_INIT] Found ' + canvases.length + ' canvas elements');

            if (canvases.length === 0) {{
              console.warn('[CHART_INIT] No canvas elements found');
              return;
            }}

            // Step 3: Set canvas dimensions BEFORE Chart.js initialization
            // This is critical - Chart.js needs non-zero dimensions
            canvases.forEach((canvas, idx) => {{
              // A canvas with a width or height attribute (from its markup, or
              // set by the slide's own script, as one drawing at 2x for a sharp
              // display does) already has the size its author gave it. Leave it
              // alone: resizing a canvas clears what is drawn on it.
              if (canvas.hasAttribute('width') || canvas.hasAttribute('height')) {{
                console.log('[CHART_INIT] Canvas ' + idx + ' (' + (canvas.id || 'unnamed') +
                            ') keeps its own size: ' + canvas.width + 'x' + canvas.height);
                return;
              }}

              const rect = canvas.getBoundingClientRect();
              const container = canvas.closest('.chart-container') || canvas.parentElement;

              // Determine dimensions from container, CSS, or defaults
              let targetWidth = 0;
              let targetHeight = 0;

              if (rect.width > 0 && rect.height > 0) {{
                targetWidth = Math.floor(rect.width);
                targetHeight = Math.floor(rect.height);
              }} else if (container) {{
                const containerRect = container.getBoundingClientRect();
                if (containerRect.width > 0 && containerRect.height > 0) {{
                  targetWidth = Math.floor(containerRect.width);
                  targetHeight = Math.floor(containerRect.height);
                }}
              }}

              // Use defaults if still no dimensions
              if (targetWidth === 0 || targetHeight === 0) {{
                targetWidth = 800;
                targetHeight = 400;
                console.log('[CHART_INIT] Using default dimensions for canvas ' + idx);
              }}

              // Set dimensions explicitly (Chart.js will respect these).
              // Only when they differ: assigning a canvas dimension clears its
              // bitmap, even to the same value.
              if (canvas.width !== targetWidth) canvas.width = targetWidth;
              if (canvas.height !== targetHeight) canvas.height = targetHeight;

              // Also set CSS dimensions to match (for responsive behavior)
              canvas.style.width = targetWidth + 'px';
              canvas.style.height = targetHeight + 'px';

              console.log('[CHART_INIT] Canvas ' + idx + ' (' + (canvas.id || 'unnamed') + '): ' +
                         targetWidth + 'x' + targetHeight + ' (rect: ' + rect.width + 'x' + rect.height + ')');
            }});

            // Step 4: Wait for layout to settle, then initialize charts
            // Use requestAnimationFrame for better timing
            requestAnimationFrame(() => {{
              setTimeout(() => {{
                try {{
                  console.log('[CHART_INIT] Executing chart scripts...');

                  // Execute chart initialization scripts
                  // These are already IIFE-wrapped, so execute directly
                  {deck_scripts}

                  console.log('[CHART_INIT] Chart scripts executed successfully');

                  // Step 5: Verify charts are rendering
                  let checkCount = 0;
                  const maxChecks = 30; // More checks for reliability
                  const checkInterval = setInterval(() => {{
                    checkCount++;
                    const canvasesAfter = document.querySelectorAll('canvas');
                    console.log('[CHART_INIT] Check ' + checkCount + ': ' + canvasesAfter.length + ' canvases');

                    let renderedCount = 0;
                    let allReady = true;

                    canvasesAfter.forEach((canvas, index) => {{
                      try {{
                        // Verify canvas has dimensions
                        if (canvas.width === 0 || canvas.height === 0) {{
                          console.warn('[CHART_INIT] Canvas ' + index + ' has zero dimensions, fixing...');
                          const rect = canvas.getBoundingClientRect();
                          if (rect.width > 0 && rect.height > 0) {{
                            canvas.width = Math.floor(rect.width);
                            canvas.height = Math.floor(rect.height);
                          }} else {{
                            canvas.width = 800;
                            canvas.height = 400;
                          }}
                          allReady = false;
                          return;
                        }}

                        // Check if canvas has content
                        const ctx = canvas.getContext('2d');
                        if (!ctx) {{
                          console.warn('[CHART_INIT] Canvas ' + index + ' context unavailable');
                          allReady = false;
                          return;
                        }}

                        // Sample a larger area for more reliable detection
                        const sampleWidth = Math.min(canvas.width, 400);
                        const sampleHeight = Math.min(canvas.height, 400);
                        const imageData = ctx.getImageData(0, 0, sampleWidth, sampleHeight);
                        const data = imageData.data;
                        let pixelCount = 0;
                        for (let i = 3; i < data.length; i += 4) {{
                          if (data[i] > 0) {{
                            pixelCount++;
                          }}
                        }}

                        const hasContent = pixelCount > 100; // Lower threshold for faster detection
                        console.log('[CHART_INIT] Canvas ' + index + ' (' + (canvas.id || 'unnamed') +
                                   '): ' + pixelCount + ' pixels, ready: ' + hasContent);

                        if (hasContent) {{
                          renderedCount++;
                        }} else {{
                          allReady = false;
                        }}
                      }} catch (e) {{
                        console.warn('[CHART_INIT] Error checking canvas ' + index + ':', e);
                        allReady = false;
                      }}
                    }});

                    console.log('[CHART_INIT] Progress: ' + renderedCount + '/' + canvasesAfter.length + ' charts rendered');

                    if (allReady && renderedCount === canvasesAfter.length && canvasesAfter.length > 0) {{
                      console.log('[CHART_INIT] All charts are ready!');
                      clearInterval(checkInterval);
                    }} else if (checkCount >= maxChecks) {{
                      console.warn('[CHART_INIT] Max checks reached (' + maxChecks + '), ' +
                                 renderedCount + '/' + canvasesAfter.length + ' charts rendered');
                      clearInterval(checkInterval);
                    }}
                  }}, 600); // Check every 600ms

                }} catch (scriptError) {{
                  console.error('[CHART_INIT] Error executing chart scripts:', scriptError);
                  console.error('[CHART_INIT] Stack:', scriptError.stack);
                }}
              }}, 200); // Short delay after dimensions are set
            }});

          }} catch (error) {{
            console.error('[CHART_INIT] Chart initialization error:', error);
            console.error('[CHART_INIT] Stack:', error.stack);
          }}
        }});
      }}

      // Start initialization when DOM is ready
      if (document.readyState === 'loading') {{
        document.addEventListener('DOMContentLoaded', initCharts);
      }} else {{
        // DOM already ready, start immediately
        initCharts();
      }}
    }})();
  </script>
</body>
</html>"""

    return complete_html


@router.post("/pptx")
async def export_to_pptx(request: ExportPPTXRequest):
    """Export current slide deck to PowerPoint format.

    Args:
        request: Export request with options

    Returns:
        FileResponse with PPTX file

    Raises:
        HTTPException: 404 if no slides, 500 on conversion error
    """
    # SDR-4437 HIGH-1: caller must hold CAN_VIEW on the deck being exported.
    _check_deck_permission_for_session(request.session_id, PermissionLevel.CAN_VIEW)
    await asyncio.to_thread(refuse_if_htmlit, request.session_id, export=True)
    logger.info(
        "PPTX export requested",
        extra={"session_id": request.session_id, "use_screenshot": request.use_screenshot},
    )

    try:
        # Get current slide deck
        chat_service = get_chat_service()
        slide_deck = chat_service.get_slides(request.session_id)

        if not slide_deck or not slide_deck.get("slides"):
            raise HTTPException(status_code=404, detail="No slides available")

        # Substitute {{image:ID}} + {{ds-asset:ID}} placeholders with base64 data URIs
        # so the PPTX converter can extract and embed the actual images/brand assets.
        # ds-asset resolution is scoped to the session's active design system so a
        # foreign handle cannot leak another system's bytes into the export.
        from src.api.services.chat_service import resolve_active_design_system_id
        from src.utils.ds_asset_utils import substitute_deck_dict_ds_assets
        from src.utils.image_utils import substitute_deck_dict_images
        from src.core.database import get_db_session
        ds_id = resolve_active_design_system_id(request.session_id)
        with get_db_session() as db:
            substitute_deck_dict_images(slide_deck, db)
            substitute_deck_dict_ds_assets(slide_deck, db, design_system_id=ds_id)

        # Initialize converter
        converter = HtmlToPptxConverterV3()

        # Prepare slides HTML
        slides_html = []
        html_files = []

        # Create temporary directory for HTML files (needed for screenshots)
        temp_dir = Path(tempfile.mkdtemp(prefix="pptx_export_"))

        try:
            for i, slide in enumerate(slide_deck.get("slides", [])):
                # Build complete HTML for each slide
                slide_html = build_slide_html(slide, slide_deck)
                slides_html.append(slide_html)

                # Create temporary HTML file for screenshot capture
                if request.use_screenshot:
                    html_file = temp_dir / f"slide_{i}.html"
                    html_file.write_text(slide_html, encoding='utf-8')
                    html_files.append(str(html_file))

                    lowered = slide_html.lower()
                    if 'chart.js' not in lowered and 'cdn.jsdelivr.net/npm/chart' not in lowered:
                        logger.warning("HTML file for slide %d does not contain Chart.js CDN link", i)
                else:
                    html_files.append(None)

            # Create temporary output file
            output_file = tempfile.NamedTemporaryFile(
                delete=False,
                suffix=".pptx",
                prefix="export_"
            )
            output_path = output_file.name
            output_file.close()

            # Prepare chart images per slide (if provided by client)
            chart_images_per_slide = None
            if request.chart_images:
                # Convert ChartImage objects to dicts
                chart_images_per_slide = [
                    {img.canvas_id: img.base64_data for img in slide_charts}
                    for slide_charts in request.chart_images
                ]

            # Convert to PPTX
            await converter.convert_slide_deck(
                slides=slides_html,
                output_path=output_path,
                use_screenshot=request.use_screenshot,
                html_source_paths=html_files if request.use_screenshot and not request.chart_images else None,
                chart_images_per_slide=chart_images_per_slide
            )

            # Generate filename
            title = slide_deck.get("title", "slides")
            # Sanitize filename
            safe_title = "".join(c if c.isalnum() or c in (' ', '-', '_') else '_' for c in title)
            filename = f"{safe_title.replace(' ', '_')}.pptx"

            logger.info(
                "PPTX export completed",
                extra={
                    "session_id": request.session_id,
                    "total_slides": len(slides_html),
                    "pptx_filename": filename,
                },
            )

            # Cleanup function for temporary files
            def cleanup():
                try:
                    Path(output_path).unlink()
                    # Cleanup HTML files
                    for html_file in html_files:
                        if html_file and Path(html_file).exists():
                            Path(html_file).unlink()
                    # Cleanup temp directory
                    if temp_dir.exists():
                        temp_dir.rmdir()
                except Exception as e:
                    logger.warning("Failed to cleanup temp files", exc_info=True, extra={"error": str(e)})

            # Use BackgroundTasks for cleanup
            background_tasks = BackgroundTasks()
            background_tasks.add_task(cleanup)

            return FileResponse(
                path=output_path,
                filename=filename,
                media_type="application/vnd.openxmlformats-officedocument.presentationml.presentation",
                background=background_tasks
            )

        except PPTXConversionError as e:
            logger.error("PPTX conversion failed", exc_info=True, extra={"error": str(e)})
            # Cleanup on error
            try:
                if temp_dir.exists():
                    for file in temp_dir.glob("*"):
                        file.unlink()
                    temp_dir.rmdir()
            except Exception:
                pass
            raise HTTPException(status_code=500, detail=f"PPTX conversion failed: {str(e)}")
        except Exception as e:
            logger.error("PPTX export failed", exc_info=True, extra={"error": str(e)})
            # Cleanup on error
            try:
                if temp_dir.exists():
                    for file in temp_dir.glob("*"):
                        file.unlink()
                    temp_dir.rmdir()
            except Exception:
                pass
            raise HTTPException(status_code=500, detail="Export failed")

    except HTTPException:
        raise
    except Exception as e:
        logger.error("PPTX export failed", exc_info=True, extra={"error": str(e)})
        raise HTTPException(status_code=500, detail="Export failed")


# =============================================================================
# Async PPTX Export Endpoints (polling-based for large decks)
# =============================================================================


class ExportJobResponse(BaseModel):
    """Unified response for async export jobs (PPTX and Google Slides)."""
    job_id: str
    status: str  # pending, running, completed, error
    progress: int = 0
    total_slides: int = 0
    error: Optional[str] = None
    status_message: Optional[str] = None
    # Google Slides specific (only populated for GSlides jobs)
    presentation_id: Optional[str] = None
    presentation_url: Optional[str] = None


@router.post("/pptx/async", response_model=ExportJobResponse)
async def start_pptx_export_async(request: ExportPPTXRequest):
    """Start async PPTX export for background processing.

    Use this endpoint for large slide decks that would timeout with the
    synchronous /pptx endpoint.

    Flow:
    1. POST /api/export/pptx/async -> returns job_id
    2. Poll GET /api/export/pptx/poll/{job_id} until status is completed/error
    3. GET /api/export/pptx/download/{job_id} to download the file

    Args:
        request: Export request with session_id and chart_images

    Returns:
        ExportJobResponse with job_id and initial status

    Raises:
        HTTPException: 404 if no slides available
    """
    # SDR-4437 HIGH-1: caller must hold CAN_VIEW on the deck being exported.
    _check_deck_permission_for_session(request.session_id, PermissionLevel.CAN_VIEW)
    await asyncio.to_thread(refuse_if_htmlit, request.session_id, export=True)
    from src.api.services.export_job_queue import (
        enqueue_export_job,
        generate_job_id,
    )
    from src.services.image_service import resolve_requesting_user

    import time
    start_time = time.time()

    chart_count = len(request.chart_images) if request.chart_images else 0
    chart_data_size = 0
    if request.chart_images:
        for slide_charts in request.chart_images:
            for img in slide_charts:
                chart_data_size += len(img.base64_data) if img.base64_data else 0

    logger.info(
        f"Received async PPTX export request (chart_images: {chart_count} slides, ~{chart_data_size // 1024}KB)",
        extra={"session_id": request.session_id},
    )

    try:
        # Get current slide deck - just validate it exists and get count
        # Don't build HTML here - that happens in the background worker
        # Use asyncio.to_thread to avoid blocking
        chat_service = get_chat_service()

        db_start = time.time()
        slide_deck = await asyncio.to_thread(chat_service.get_slides, request.session_id)
        db_time = time.time() - db_start

        if not slide_deck or not slide_deck.get("slides"):
            raise HTTPException(status_code=404, detail="No slides available")

        slides = slide_deck.get("slides", [])
        total_slides = len(slides)

        logger.info(
            f"Queueing async PPTX export for {total_slides} slides (DB: {db_time:.2f}s)",
            extra={
                "session_id": request.session_id,
                "total_slides": total_slides,
            },
        )

        # Prepare chart images per slide (if provided by client)
        # This is just converting the pydantic models to dicts - fast operation
        chart_images_per_slide = None
        if request.chart_images:
            chart_images_per_slide = [
                {img.canvas_id: img.base64_data for img in slide_charts}
                for slide_charts in request.chart_images
            ]

        # Generate job ID and queue for processing
        # Pass session_id - the worker will fetch and build HTML
        job_id = generate_job_id()

        await enqueue_export_job(
            job_id,
            {
                "session_id": request.session_id,
                # Acting user for {{image:ID}} ownership checks (F-CR-27): the
                # worker runs outside this request's user context.
                "user_identity": resolve_requesting_user(),
                "chart_images_per_slide": chart_images_per_slide,
                "title": slide_deck.get("title", "slides"),
                "total_slides": total_slides,
            },
        )

        total_time = time.time() - start_time
        logger.info(f"Export job queued in {total_time:.2f}s", extra={"job_id": job_id})

        return ExportJobResponse(
            job_id=job_id,
            status="pending",
            progress=0,
            total_slides=total_slides,
        )

    except HTTPException:
        raise
    except Exception as e:
        total_time = time.time() - start_time
        logger.error(f"Failed to start async export after {total_time:.2f}s: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to start export")


@router.get("/pptx/poll/{job_id}", response_model=ExportJobResponse)
async def poll_pptx_export(job_id: str):
    """Poll for PPTX export status and progress.

    Args:
        job_id: Job ID from start_pptx_export_async

    Returns:
        ExportJobResponse with current status and progress

    Raises:
        HTTPException: 404 if job not found
    """
    # SDR-4437: job-ID IDOR — possession of a job_id must not grant access.
    _require_export_job_access(job_id)
    from src.api.services.export_job_queue import build_export_job_response

    try:
        return ExportJobResponse(**build_export_job_response(job_id))
    except ValueError:
        raise HTTPException(status_code=404, detail="Export job not found")


@router.get("/pptx/download/{job_id}")
async def download_pptx_export(job_id: str):
    """Download completed PPTX export.

    Args:
        job_id: Job ID from start_pptx_export_async
    Returns:
        FileResponse with PPTX file

    Raises:
        HTTPException: 404 if job not found, 400 if not completed
    """
    # SDR-4437: job-ID IDOR — possession of a job_id must not grant access.
    _require_export_job_access(job_id)
    from src.api.services.export_job_queue import (
        get_export_job_status,
    )

    job = get_export_job_status(job_id)

    if not job:
        raise HTTPException(status_code=404, detail="Export job not found")

    if job["status"] != "completed":
        raise HTTPException(
            status_code=400,
            detail=f"Export not ready. Status: {job['status']}",
        )

    output_path = job.get("output_path")
    if not output_path or not Path(output_path).exists():
        raise HTTPException(status_code=404, detail="Export file not found")

    # Generate filename
    title = job.get("title", "slides")
    safe_title = "".join(c if c.isalnum() or c in (' ', '-', '_') else '_' for c in title)
    filename = f"{safe_title.replace(' ', '_')}.pptx"

    logger.info(
        "Serving PPTX download",
        extra={"job_id": job_id, "pptx_filename": filename},
    )

    return FileResponse(
        path=output_path,
        filename=filename,
        media_type="application/vnd.openxmlformats-officedocument.presentationml.presentation",
    )


# ---------------------------------------------------------------------------
# Editable PPTX export (Claude-Design-style DOM walker)
# ---------------------------------------------------------------------------

class ExportPPTXEditableRequest(BaseModel):
    """Request for the editable-PPTX export path.

    No chart_images field — the sidecar walks the live DOM, so rasterized
    chart snapshots from the client aren't needed.
    """
    session_id: str


@router.get("/pptx/editable/available")
async def editable_export_available() -> dict:
    """Tell the frontend whether the editable-PPTX path is available.

    The path used to depend on a Node sidecar (Puppeteer+pptxgenjs) that
    we couldn't install on Databricks Apps (non-root, memory-constrained).
    We now run the DOM walker in the user's browser and emit PPTX on the
    server with python-pptx, so the path is always available as long as
    python-pptx is installed.
    """
    try:
        import pptx  # noqa: F401
        return {"available": True, "strategy": "client-walker+python-pptx"}
    except Exception as e:
        return {"available": False, "error": str(e)}


class ExportPPTXFromRecordsRequest(BaseModel):
    """Request body for the client-walker editable-PPTX export path."""
    session_id: Optional[str] = None  # optional — title can be inferred
    title: Optional[str] = None
    slides: list[dict]  # [{nodes: [...], notes: "..."}]
    font_mode: Optional[str] = "universal"  # "universal" | "custom" | "google_slides"


@router.post("/pptx/editable/from-records")
async def export_pptx_editable_from_records(request: ExportPPTXFromRecordsRequest):
    """Accept DOM-walker records produced by the frontend and return a
    byte-complete editable ``.pptx``.

    See ``frontend/src/services/domWalker.ts`` for the extraction side.
    The contract is: each slide carries ``nodes`` (drawable records in
    slide-px coordinates) and ``notes`` (speaker-notes string). Nothing
    here talks to headless Chromium; the browser did that work already.
    """
    # SDR-4437 HIGH-1: when a session is referenced, the caller needs CAN_VIEW.
    if request.session_id:
        _check_deck_permission_for_session(request.session_id, PermissionLevel.CAN_VIEW)
    await asyncio.to_thread(refuse_if_htmlit, request.session_id, export=True)
    from src.services.pptx_from_records import build_pptx

    title = request.title or "slides"
    if not request.slides:
        raise HTTPException(status_code=400, detail="No slides supplied")
    font_mode = request.font_mode or "universal"
    if font_mode not in ("universal", "custom", "google_slides"):
        font_mode = "universal"
    try:
        pptx_bytes = build_pptx(title, request.slides, font_mode=font_mode)
    except Exception as e:
        logger.exception(f"Editable PPTX emission failed: {e}")
        raise HTTPException(status_code=500, detail="Editable PPTX export failed")

    safe = "".join(c if c.isalnum() or c in "-_" else "_" for c in title).strip("_") or "slides"
    from fastapi.responses import Response
    return Response(
        content=pptx_bytes,
        media_type="application/vnd.openxmlformats-officedocument.presentationml.presentation",
        headers={"Content-Disposition": attachment_disposition(f"{safe}_editable.pptx")},
    )


def slide_notes_text(slide: dict) -> str:
    """Notes pane text: the talk track, then "Notes:", then the notes.

    ``speaker_notes`` wins whenever it is a str, even "" (a cleared note never
    comes back from a stale ``notes`` key). ``notes`` is read only when
    ``speaker_notes`` is absent or not a str. A non-str talk track counts as "".
    Each field is stripped. With one field empty, only the other is returned.
    """
    sn = slide.get("speaker_notes")
    notes = sn if isinstance(sn, str) else (slide.get("notes") or "")
    talk = slide.get("talk_track")
    talk = talk if isinstance(talk, str) else ""
    talk, notes = talk.strip(), notes.strip()
    if talk and notes:
        return f"{talk}\n\nNotes:\n{notes}"
    return talk or notes


class ExportPPTXFromImagesRequest(BaseModel):
    """Screenshot-mode export. Client captures each slide via html2canvas
    and POSTs PNG data URLs; we build a .pptx with one picture per slide.
    Not editable but pixel-identical to the preview.
    """
    session_id: Optional[str] = None
    title: Optional[str] = None
    images: list[str]  # per-slide data URLs (data:image/png;base64,...)
    width_px: int = 1280
    height_px: int = 720
    notes: Optional[list[str]] = None  # speaker notes, aligned with images


@router.post("/pptx/editable/from-images")
async def export_pptx_screenshot_from_images(request: ExportPPTXFromImagesRequest):
    """Screenshot-based .pptx — each slide is a single embedded image.
    Pixel-perfect fidelity, but nothing is editable."""
    # SDR-4437 HIGH-1: when a session is referenced, the caller needs CAN_VIEW.
    if request.session_id:
        _check_deck_permission_for_session(request.session_id, PermissionLevel.CAN_VIEW)
    await asyncio.to_thread(refuse_if_htmlit, request.session_id, export=True)
    import base64, io, re
    from pptx import Presentation
    from pptx.util import Emu

    if not request.images:
        raise HTTPException(status_code=400, detail="No images supplied")

    PX_TO_EMU = 9525
    prs = Presentation()
    prs.slide_width = Emu(request.width_px * PX_TO_EMU)
    prs.slide_height = Emu(request.height_px * PX_TO_EMU)
    blank = prs.slide_layouts[6]

    for i, src in enumerate(request.images):
        slide = prs.slides.add_slide(blank)
        if request.notes and i < len(request.notes) and request.notes[i]:
            slide.notes_slide.notes_text_frame.text = request.notes[i]
        m = re.match(r"data:image/[^;]+;base64,(.+)", src or "")
        if not m:
            continue
        try:
            raw = base64.b64decode(m.group(1))
        except Exception:
            continue
        slide.shapes.add_picture(
            io.BytesIO(raw),
            Emu(0), Emu(0),
            Emu(request.width_px * PX_TO_EMU),
            Emu(request.height_px * PX_TO_EMU),
        )

    buf = io.BytesIO()
    prs.save(buf)
    title = request.title or "slides"
    safe = "".join(c if c.isalnum() or c in "-_" else "_" for c in title).strip("_") or "slides"
    from fastapi.responses import Response
    return Response(
        content=buf.getvalue(),
        media_type="application/vnd.openxmlformats-officedocument.presentationml.presentation",
        headers={"Content-Disposition": attachment_disposition(f"{safe}_screenshot.pptx")},
    )


@router.post("/pptx/editable")
async def export_pptx_editable(request: ExportPPTXEditableRequest):
    """Export a slide deck to an editable PPTX via the DOM-walker sidecar.

    Synchronous (no job queue) — the sidecar is fast (<30s for typical decks)
    and the existing async path is kept intact for the raster exporter.
    """
    # SDR-4437 HIGH-1: caller must hold CAN_VIEW on the deck being exported.
    _check_deck_permission_for_session(request.session_id, PermissionLevel.CAN_VIEW)
    await asyncio.to_thread(refuse_if_htmlit, request.session_id, export=True)
    from src.services.html_editable_exporter import (
        export as export_editable,
        EditableExportError,
    )

    chat_service = get_chat_service()
    slide_deck = chat_service.get_slides(request.session_id)
    if not slide_deck or not slide_deck.get("slides"):
        raise HTTPException(status_code=404, detail="No slides available")

    try:
        pptx_bytes = export_editable(slide_deck)
    except EditableExportError as e:
        # 503 — editable path not installed / sidecar broken. Client can
        # fall back to the raster export, but we never silently do so:
        # hiding a missing Chromium install makes it invisible to operators.
        logger.warning(f"Editable PPTX export failed: {e}")
        raise HTTPException(status_code=503, detail=str(e))

    safe_title = (slide_deck.get("title") or "slides").replace(" ", "_")
    safe_title = "".join(c if c.isalnum() or c in "-_" else "_" for c in safe_title)

    from fastapi.responses import Response
    return Response(
        content=pptx_bytes,
        media_type="application/vnd.openxmlformats-officedocument.presentationml.presentation",
        headers={
            "Content-Disposition": attachment_disposition(f"{safe_title}_editable.pptx"),
        },
    )


# ---------------------------------------------------------------------------
# Huashu pipeline — the snapshot engine's editable PPTX export
# ---------------------------------------------------------------------------
# Server-side Playwright + Chromium reads each slide as the browser laid it out
# and pptxgenjs writes it (services/pptx-emit-huashu, render_slide.cjs). The
# gate in pptx_from_html_huashu.is_available() serves it only where the sidecar
# is installed: HUASHU_PIPELINE_ENABLED=1 on Databricks Apps (setup.sh at boot)
# or local dev. Surfaced as an export mode in the frontend modal.


# How long the admin diagnostics below may run their node scripts. Each runs
# through run_sidecar_process, so a run past it is ended with every process it
# started, the browser or installer children included.
HUASHU_INSTALL_CHROMIUM_TIMEOUT_SECONDS = 300
HUASHU_PROBE_LAUNCH_TIMEOUT_SECONDS = 60

# What a Chrome export answers when its worker has no room for it just now
# (HuashuBusyError): a 429 whose detail the frontend shows as it is. It must not
# read as "unavailable" (a 503, or "huashu pipeline not available"), which the
# frontend answers by falling back to the records pipeline without a word.
EXPORTS_BUSY_DETAIL = "Exports are busy right now. Please try again in a minute."
EXPORTS_BUSY_RETRY_AFTER_SECONDS = 60


# The PPTX route's X-Huashu-Failures header, which names a partly exported deck's
# failed slides for the frontend's toast. Proxies refuse a response whose headers
# are too large, and a failure's text can be long (measured: a browser that
# crashed at its launch failed its slide with 14,424 characters of Chromium's
# launch log). So each text is cut at HUASHU_FAILURE_TEXT_LIMIT characters, the
# cut marked with HUASHU_FAILURE_TEXT_ELISION, and the whole header is at most
# HUASHU_FAILURES_HEADER_LIMIT bytes of ASCII JSON (huashu_failures_header). A
# failure list in a body, the 422's or the Google Slides route's, keeps each
# message whole.
HUASHU_FAILURE_TEXT_LIMIT = 300
HUASHU_FAILURES_HEADER_LIMIT = 4096
HUASHU_FAILURE_TEXT_ELISION = "…"


def _failures_json(failures: list[dict], limit: int) -> str:
    """``failures`` as compact ASCII JSON, each ``error`` cut at ``limit`` characters."""
    cut = []
    for failure in failures:
        entry = dict(failure)
        if "error" in entry:
            text = str(entry["error"])
            if len(text) > limit:
                text = text[:limit] + HUASHU_FAILURE_TEXT_ELISION
            entry["error"] = text
        cut.append(entry)
    return json.dumps(cut, ensure_ascii=True, separators=(",", ":"))


def huashu_failures_header(failures: list[dict]) -> str:
    """The ``X-Huashu-Failures`` value: ``failures`` as JSON, at most the header's bound in bytes.

    Each entry keeps its keys, its ``error`` cut at ``HUASHU_FAILURE_TEXT_LIMIT``
    characters. When the whole is still too long, every error is cut at the
    longest length at which it fits (the length only grows with the cut, so it
    is searched by halves); and when even errors of the elision alone do not
    fit, the first entries that fit are kept. ASCII, so its length is its bytes.
    """
    header = _failures_json(failures, HUASHU_FAILURE_TEXT_LIMIT)
    if len(header) <= HUASHU_FAILURES_HEADER_LIMIT:
        return header
    fitting = None
    shortest, longest = 0, HUASHU_FAILURE_TEXT_LIMIT - 1
    while shortest <= longest:
        limit = (shortest + longest) // 2
        candidate = _failures_json(failures, limit)
        if len(candidate) <= HUASHU_FAILURES_HEADER_LIMIT:
            fitting, shortest = candidate, limit + 1
        else:
            longest = limit - 1
    if fitting is not None:
        return fitting
    kept: list[dict] = []
    for failure in failures:
        if len(_failures_json([*kept, failure], 0)) > HUASHU_FAILURES_HEADER_LIMIT:
            break
        kept.append(failure)
    return _failures_json(kept, 0)


def exports_busy(error: Exception, *, route: str) -> HTTPException:
    """The 429 a Chrome export route answers ``HuashuBusyError`` with; the reason is logged."""
    logger.warning("%s export refused, its worker busy: %s", route, error)
    return HTTPException(
        status_code=429,
        detail=EXPORTS_BUSY_DETAIL,
        headers={"Retry-After": str(EXPORTS_BUSY_RETRY_AFTER_SECONDS)},
    )


# Where the sidecar's setup.sh logs its bootstrap (services/pptx-emit-huashu/setup.sh):
# HUASHU_SETUP_LOG when the app's environment sets it, as setup.sh reads it, else this.
HUASHU_SETUP_LOG_ENV = "HUASHU_SETUP_LOG"
HUASHU_SETUP_LOG = Path("/tmp/huashu-setup.log")
# How many of the setup log's last lines the diagnostics carry.
HUASHU_SETUP_LOG_TAIL_LINES = 40


@router.get("/pptx/editable/huashu/available", dependencies=[Depends(require_admin)])
async def export_pptx_huashu_available() -> dict:
    """Tell the frontend whether the huashu pipeline is available.

    Returns the boolean plus a slim set of per-check booleans, among them
    ``font_bundle``: whether the sidecar's fontconfig (the font bundle,
    ``fonts/fonts.conf``) is in place. Full diagnostics (paths, env, log tails,
    directory listings, the font bundle's config path, its Liberation face count
    and setup's font lines) are logged server-side only (SDR-4437 MEDIUM-1). The
    bundle does not decide availability: without it the export lays text out in
    the base image's faces.
    """
    import os
    import shutil

    from src.services.pptx_from_html_huashu import (
        SIDECAR_DIR, SIDECAR_FONTCONFIG_FILE, SIDECAR_SCRIPT, _has_chromium, is_available,
    )

    home = Path.home()
    chromium_paths = [
        str(p) for p in (
            home / "Library" / "Caches" / "ms-playwright",
            home / ".cache" / "ms-playwright",
        )
        if p.exists()
    ]
    setup_log_path = Path(os.environ.get(HUASHU_SETUP_LOG_ENV) or HUASHU_SETUP_LOG)
    setup_log_tail = None
    setup_log_size = None
    setup_log_font_lines: list[str] = []
    if setup_log_path.exists():
        try:
            setup_log_size = setup_log_path.stat().st_size
            with open(setup_log_path) as f:
                lines = f.readlines()
            setup_log_tail = "".join(lines[-HUASHU_SETUP_LOG_TAIL_LINES:])
            # The font step's own lines: Chromium's download output fills the tail.
            setup_log_font_lines = [
                line.rstrip("\n")
                for line in lines
                if line.startswith("[setup]") and "fonts" in line
            ]
        except Exception as e:  # noqa: BLE001
            setup_log_tail = f"(error reading log: {e})"
    font_bundle = SIDECAR_FONTCONFIG_FILE.is_file()
    liberation_faces = len(
        list((SIDECAR_FONTCONFIG_FILE.parent / "liberation").glob("Liberation*.ttf"))
    )
    checks_full = {
        "huashu_pipeline_enabled": os.environ.get("HUASHU_PIPELINE_ENABLED") == "1",
        "databricks_app_name": os.environ.get("DATABRICKS_APP_NAME") or None,
        "environment": os.environ.get("ENVIRONMENT"),
        "node_on_path": shutil.which("node") is not None,
        "sidecar_dir": str(SIDECAR_DIR),
        "sidecar_script_exists": SIDECAR_SCRIPT.exists(),
        "playwright_node_modules": (SIDECAR_DIR / "node_modules" / "playwright").exists(),
        "pptxgenjs_node_modules": (SIDECAR_DIR / "node_modules" / "pptxgenjs").exists(),
        "chromium_cache": _has_chromium(),
        "chromium_cache_paths": chromium_paths,
        "home": str(home),
        "playwright_browsers_path_env": os.environ.get("PLAYWRIGHT_BROWSERS_PATH"),
        "font_bundle": font_bundle,
        "fontconfig_file": str(SIDECAR_FONTCONFIG_FILE),
        "liberation_faces": liberation_faces,
        "setup_log_path_exists": setup_log_path.exists(),
        "setup_log_size": setup_log_size,
        "setup_log_font_lines": setup_log_font_lines,
        "setup_log_tail": setup_log_tail,
    }
    logger.info("huashu availability diagnostics: %s", checks_full)
    return {
        "available": is_available(),
        "checks": {
            "huashu_pipeline_enabled": os.environ.get("HUASHU_PIPELINE_ENABLED") == "1",
            "node_on_path": shutil.which("node") is not None,
            "sidecar_script_exists": SIDECAR_SCRIPT.exists(),
            "playwright_node_modules": (SIDECAR_DIR / "node_modules" / "playwright").exists(),
            "pptxgenjs_node_modules": (SIDECAR_DIR / "node_modules" / "pptxgenjs").exists(),
            "chromium_cache": _has_chromium(),
            "font_bundle": font_bundle,
        },
    }


@router.post("/pptx/editable/huashu/install-chromium", dependencies=[Depends(require_admin)])
async def export_pptx_huashu_install_chromium() -> dict:
    """Synchronously run `npx playwright install chromium`.

    Diagnostic-only: lets us see exactly why the boot-time background install
    is silently failing on the Databricks Apps container. Full output is
    logged server-side; the response is slim (SDR-4437 MEDIUM-1).
    """
    import subprocess
    from pathlib import Path

    from src.services.pptx_from_html_huashu import (
        SIDECAR_DIR,
        run_sidecar_process,
        sidecar_subprocess_env,
    )

    env = sidecar_subprocess_env()
    env.setdefault("HOME", str(Path.home()))
    cli = SIDECAR_DIR / "node_modules" / "playwright" / "cli.js"
    if not cli.exists():
        logger.warning("huashu install-chromium: playwright cli not found at %s", cli)
        return {"ok": False, "error": "playwright cli not found"}
    try:
        # In a worker thread, as the exports run theirs: the event loop stays free.
        result = await asyncio.to_thread(
            run_sidecar_process,
            ["node", str(cli), "install", "chromium"],
            input=b"",
            timeout=HUASHU_INSTALL_CHROMIUM_TIMEOUT_SECONDS,
            cwd=str(SIDECAR_DIR),
            env=env,
        )
        logger.info(
            "huashu install-chromium: rc=%s stdout_tail=%s stderr_tail=%s",
            result.returncode,
            result.stdout.decode("utf-8", errors="replace")[-4000:],
            result.stderr.decode("utf-8", errors="replace")[-4000:],
        )
        return {"ok": result.returncode == 0, "returncode": result.returncode}
    except subprocess.TimeoutExpired as e:
        logger.warning(
            "huashu install-chromium timed out: stdout_tail=%s stderr_tail=%s",
            (e.stdout or b"").decode("utf-8", errors="replace")[-4000:],
            (e.stderr or b"").decode("utf-8", errors="replace")[-4000:],
        )
        return {"ok": False, "error": "timeout"}
    except Exception as e:  # noqa: BLE001
        logger.warning("huashu install-chromium failed: %s: %s", type(e).__name__, e)
        return {"ok": False, "error": "install failed"}


@router.post("/pptx/editable/huashu/probe-launch", dependencies=[Depends(require_admin)])
async def export_pptx_huashu_probe_launch() -> dict:
    """Spawn chromium with our standard launch options. No slide, no pptxgenjs.

    De-risks the rest of the sidecar: if this exits 0 with PROBE_OK on the
    deployed app, chromium-on-Apps is solid and the full export will work.
    Full output is logged server-side; the response is slim (SDR-4437 MEDIUM-1).
    """
    import subprocess
    from pathlib import Path

    from src.services.pptx_from_html_huashu import (
        SIDECAR_DIR,
        run_sidecar_process,
        sidecar_subprocess_env,
    )

    probe_js = SIDECAR_DIR / "probe_launch.mjs"
    if not probe_js.exists():
        logger.warning("huashu probe-launch: probe_launch.mjs not found at %s", probe_js)
        return {"ok": False, "error": "probe script not found"}

    env = sidecar_subprocess_env()
    env.setdefault("HOME", str(Path.home()))
    try:
        # In a worker thread, as the exports run theirs: the event loop stays free.
        result = await asyncio.to_thread(
            run_sidecar_process,
            ["node", str(probe_js)],
            input=b"",
            timeout=HUASHU_PROBE_LAUNCH_TIMEOUT_SECONDS,
            cwd=str(SIDECAR_DIR),
            env=env,
        )
        logger.info(
            "huashu probe-launch: rc=%s stdout=%s stderr=%s",
            result.returncode,
            result.stdout.decode("utf-8", errors="replace")[-2000:],
            result.stderr.decode("utf-8", errors="replace")[-2000:],
        )
        return {"ok": result.returncode == 0, "returncode": result.returncode}
    except subprocess.TimeoutExpired as e:
        logger.warning(
            "huashu probe-launch timed out: stdout_tail=%s stderr_tail=%s",
            (e.stdout or b"").decode("utf-8", errors="replace")[-2000:],
            (e.stderr or b"").decode("utf-8", errors="replace")[-2000:],
        )
        return {"ok": False, "error": "timeout"}
    except Exception as e:  # noqa: BLE001
        logger.warning("huashu probe-launch failed: %s: %s", type(e).__name__, e)
        return {"ok": False, "error": "probe failed"}


# A plain def: FastAPI runs it in its threadpool, so its blocking work (the deck
# read, the sidecar) holds no event loop.
@router.post("/pptx/editable/huashu/from-html")
def export_pptx_huashu_from_html(request: ExportPPTXEditableRequest):
    """Export the deck's slides to an editable .pptx through the snapshot engine.

    Returns 503 if the gate (``pptx_from_html_huashu.is_available``) doesn't
    pass, 504 if the sidecar ran past its timeout, 500 if it failed otherwise,
    and 429 with ``Retry-After`` when the worker has no room for another
    export just now (``HuashuBusyError``, ``exports_busy``). On a partial
    success (some slides reject, others pass), still returns the .pptx
    with an ``X-Huashu-Failures`` header carrying the per-slide error
    JSON so the frontend can surface what huashu objected to.
    """
    # SDR-4437 HIGH-1: caller must hold CAN_VIEW on the deck being exported.
    _check_deck_permission_for_session(request.session_id, PermissionLevel.CAN_VIEW)
    refuse_if_htmlit(request.session_id, export=True)
    from src.services.pptx_from_html_huashu import (
        HuashuBusyError,
        HuashuExportError,
        HuashuTimeoutError,
        HuashuUnavailableError,
        build_pptx_huashu,
        is_available,
    )

    if not is_available():
        raise HTTPException(
            status_code=503,
            detail=(
                "huashu pipeline not available. It runs on Databricks Apps "
                "with HUASHU_PIPELINE_ENABLED=1 once the boot's setup.sh has "
                "installed the sidecar, or locally with ENVIRONMENT=development, "
                "services/pptx-emit-huashu/ node_modules installed and "
                "`npx playwright install chromium` run."
            ),
        )

    chat_service = get_chat_service()
    slide_deck = chat_service.get_slides(request.session_id)
    if not slide_deck or not slide_deck.get("slides"):
        raise HTTPException(status_code=404, detail="No slides available")

    slides_with_html: list[dict] = []
    for slide in slide_deck["slides"]:
        complete_html = build_slide_html(slide, slide_deck)
        slides_with_html.append({
            "html": complete_html,
            "notes": slide_notes_text(slide),
        })

    title = slide_deck.get("title") or "slides"

    try:
        # bypass_validation=True so slides that violate huashu's strict
        # design rules (overflow > 100px, text-near-bottom-edge, layout
        # dimension mismatch, etc.) still ship in the PPTX. AI-generated
        # decks routinely fail those rules; without bypass the user gets
        # a 422 "all slides failed validation" instead of a working file.
        # Mirrors the Google Slides /from-huashu route's behaviour.
        # Per-slide failure metadata still comes back in `failures` and
        # rides on the X-Huashu-Failures response header for the frontend.
        pptx_bytes, failures = build_pptx_huashu(
            title, slides_with_html, bypass_validation=True
        )
    except HuashuBusyError as e:
        raise exports_busy(e, route="PPTX") from e
    except HuashuUnavailableError as e:
        # The gate passed above and failed here: the frontend falls back on it.
        logger.error("Huashu pipeline unavailable: %s", e)
        raise HTTPException(status_code=503, detail=str(e)) from e
    except HuashuTimeoutError as e:
        logger.error("Huashu sidecar timed out: %s", e)
        raise HTTPException(status_code=504, detail=str(e)) from e
    except HuashuExportError as e:
        logger.exception("Huashu sidecar hard-failed")
        raise HTTPException(status_code=500, detail=str(e)) from e

    if not pptx_bytes:
        # All slides rejected by huashu validation — return a structured
        # 422 so the frontend can render the per-slide errors instead of
        # downloading an empty file.
        raise HTTPException(
            status_code=422,
            detail={
                "message": "All slides failed huashu validation",
                "failures": failures,
            },
        )

    safe_title = "".join(c if c.isalnum() or c in "-_" else "_" for c in title).strip("_") or "slides"

    headers = {
        "Content-Disposition": attachment_disposition(f"{safe_title}_huashu.pptx"),
        "X-Huashu-Total-Slides": str(len(slides_with_html)),
        "X-Huashu-Succeeded": str(len(slides_with_html) - len(failures)),
    }
    if failures:
        # Bounded JSON, each failure's text cut (huashu_failures_header): the
        # frontend parses it for the "N slides failed" toast.
        headers["X-Huashu-Failures"] = huashu_failures_header(failures)

    from fastapi.responses import Response
    return Response(
        content=pptx_bytes,
        media_type="application/vnd.openxmlformats-officedocument.presentationml.presentation",
        headers=headers,
    )


HTMLIT_EXPORT_SLIDES_DETAIL = "This is a slides deck. Its export is in the Export menu."


# A plain def, as the route above: the sidecar and its wait hold no event loop.
@router.post("/pptx/editable/huashu/htmlit")
def export_pptx_huashu_htmlit(request: ExportPPTXEditableRequest):
    """Export an html-it deck to an editable .pptx, one slide per topic.

    Each topic is the deck opened on that topic settled, with the deck's chrome hidden, and the huashu sidecar
    writes it (``htmlit_deck.export_documents``). Answers 409 on a Tellr slides deck, 503 where the pipeline
    cannot run, 504 past its timeout, 500 on another failure and 429 when busy, as the route above does.
    """
    from src.services import htmlit_deck
    from src.services.pptx_from_html_huashu import (
        HuashuBusyError,
        HuashuExportError,
        HuashuTimeoutError,
        HuashuUnavailableError,
        build_pptx_huashu,
        is_available,
    )

    # SDR-4437 HIGH-1: caller must hold CAN_VIEW on the deck being exported.
    _check_deck_permission_for_session(request.session_id, PermissionLevel.CAN_VIEW)
    if htmlit_deck.session_kind(request.session_id) != "htmlit":
        raise HTTPException(status_code=409, detail=HTMLIT_EXPORT_SLIDES_DETAIL)
    if not is_available():
        raise HTTPException(
            status_code=503,
            detail=(
                "huashu pipeline not available. It runs on Databricks Apps "
                "with HUASHU_PIPELINE_ENABLED=1 once the boot's setup.sh has "
                "installed the sidecar, or locally with ENVIRONMENT=development."
            ),
        )
    loaded = htmlit_deck.load(request.session_id)
    # load() answers the stored row: the story sits under "story", beside its version.
    story = loaded.get("story") if loaded else None
    if not story:
        raise HTTPException(status_code=404, detail="No html-it deck available")
    try:
        documents = htmlit_deck.export_documents(story)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e

    title = story.get("title") or "slides"
    try:
        # bypass_validation=True, as the route above: a topic that breaks huashu's design rules still ships.
        pptx_bytes, failures = build_pptx_huashu(title, documents, bypass_validation=True)
    except HuashuBusyError as e:
        raise exports_busy(e, route="PPTX") from e
    except HuashuUnavailableError as e:
        logger.error("Huashu pipeline unavailable for html-it export: %s", e)
        raise HTTPException(status_code=503, detail=str(e)) from e
    except HuashuTimeoutError as e:
        logger.error("Huashu sidecar timed out for html-it export: %s", e)
        raise HTTPException(status_code=504, detail=str(e)) from e
    except HuashuExportError as e:
        logger.exception("Huashu sidecar hard-failed for html-it export")
        raise HTTPException(status_code=500, detail=str(e)) from e

    if not pptx_bytes:
        raise HTTPException(
            status_code=422,
            detail={"message": "All slides failed huashu validation", "failures": failures},
        )

    safe_title = "".join(c if c.isalnum() or c in "-_" else "_" for c in title).strip("_") or "slides"
    headers = {
        "Content-Disposition": attachment_disposition(f"{safe_title}_htmlit.pptx"),
        "X-Huashu-Total-Slides": str(len(documents)),
        "X-Huashu-Succeeded": str(len(documents) - len(failures)),
    }
    if failures:
        headers["X-Huashu-Failures"] = huashu_failures_header(failures)

    from fastapi.responses import Response
    return Response(
        content=pptx_bytes,
        media_type="application/vnd.openxmlformats-officedocument.presentationml.presentation",
        headers=headers,
    )
