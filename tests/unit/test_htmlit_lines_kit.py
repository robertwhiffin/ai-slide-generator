"""What the two kit patches say about a person's own lines (the browser half is test_htmlit_lines_browser.py).

* host_toolbar.py: ``line`` is heard only from the parent on the deck's own origin, with a string id and text; a line
  is set with ``setAttribute`` or, for notes, ``textContent``, never as markup from the message; ``htmlit:host-where``
  goes only to the deck's own origin and only after the host asked.
* presenter_line_edit.py: the controls exist only after Tellr's ``htmlit:line-edit-ok``, from the opener on the
  ``home=`` page's origin; the ask and each edit are posted to that origin, never to ``'*'``; an answer is taken
  only from the opener on that origin.
"""
from __future__ import annotations

from scripts.html_it_kit_patches import host_toolbar, presenter_line_edit
from src.services import htmlit_deck


def _line(text: str, needle: str) -> str:
    return next(line for line in text.splitlines() if needle in line)


def test_the_line_command_is_heard_only_from_the_parent_on_its_own_origin():
    line = _line(host_toolbar.NEW, "d.cmd === 'line'")
    assert line.strip().startswith("else if(")
    for guard in ("ev.origin === location.origin", "typeof d.id === 'string'", "typeof d.text === 'string'"):
        assert guard in line
    deck = (htmlit_deck.KIT / host_toolbar.TARGET).read_text(encoding="utf-8")
    guard = "      if(ev.source !== window.parent || !d || d.type !== 'htmlit:host-cmd') return;\n"
    assert guard + host_toolbar.NEW in deck


def test_a_line_is_set_as_plain_text_never_as_markup_from_the_message():
    new = host_toolbar.NEW
    apply = new[new.index("function applyLine("):new.index("function sayIdFor(")]
    assert "p.textContent = part" in apply and "t.el.setAttribute(t.name, text)" in apply
    # the only innerHTML write puts back the deck's own built notes, never the text
    writes = [l.strip() for l in apply.splitlines() if "innerHTML =" in l]
    assert writes == ["if(own){ t.el.innerHTML = lineDefaults[id]; return true; }   // html-it's own built notes, as served"]
    assert "LINE_MAX = 20000" in new


def test_where_goes_only_to_the_deck_s_own_origin_after_the_host_asked():
    new = host_toolbar.NEW
    where = new[new.index("function tellWhere(){"):new.index("document.addEventListener('htmlit:statechange', tellWhere);")]
    assert "if(!asked || exporting) return;" in where
    assert "}, HOST_TARGET); }catch(e){}" in where
    assert "'*'" not in where


def test_the_presenter_edits_only_on_tellr_s_yes_from_its_own_home_and_posts_only_there():
    new = presenter_line_edit.NEW
    assert "var home = hostHome();" in new                  # presenter_link's check: http(s) and this page's origin
    assert "host.postMessage({type:'htmlit:line-edit-ask', version:1}, EDIT_ORIGIN);" in new
    assert "if(d.type === 'htmlit:line-edit-ok'){ clearInterval(editTimer); startEditing(); return; }" in new
    assert new.index("if(ev.source !== host || ev.origin !== EDIT_ORIGIN || !d) return;") < new.index("startEditing(); return;")
    assert "host.postMessage({type:'htmlit:line-edit', version:1, id:ed.id, text:box.value}, EDIT_ORIGIN);" in new
    assert "'*'" not in new
    assert "if(d.type !== 'htmlit:line-saved') return;" in new
    assert "if(EDIT_ORIGIN && host){" in new
    assert "innerHTML" not in new
    assert "ed.status.textContent = typeof d.error === 'string'" in new
