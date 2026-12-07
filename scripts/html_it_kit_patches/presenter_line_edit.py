"""Tellr's local patch to the vendored html-it 0.5.3 presenter: Read aloud and the notes are editable from it.

Why: Morgan asked for the presenter's Read aloud box to be directly editable (2026-12-07). A presenter Tellr opened
with ``home=`` (its own page for the deck, which presenter_link.py already reads, http(s) on this page's origin) asks
the window that opened it, on that origin, ``{type:'htmlit:line-edit-ask'}``. Tellr answers
``{type:'htmlit:line-edit-ok'}`` only to the presenter it opened, and only for a person who can edit the deck. Then
Read aloud and the background notes drawer each show an Edit control, and Edit opens the line as plain text. Save posts ``{type:'htmlit:line-edit', version:1, id, text}`` to the window that opened the
presenter, on the ``home=`` page's own origin only. Tellr saves the line in the story's ``deck.lines`` and answers
``{type:'htmlit:line-saved', id, ok, error}``, which the presenter takes only from that window and that origin. Tellr
then sets the line in the deck in place (host_toolbar.py's ``line`` command), so the next sync shows it. The ids are
spoken_lines.py's, which the deck sends as ``sayId`` and ``notesId``.

Without ``home=``, or without Tellr's yes, nothing changes: the presenter stays read-only. The presenter's address
is unchanged.

Delete this patch, and its call in scripts/sync_html_it_kit.sh, once a synced html-it release lets a host edit
spoken lines from the presenter.

Usage: python3 -I presenter_line_edit.py <kit dir>   (idempotent; exits 1 when html-it's passage changed)
"""
import pathlib
import sys

TARGET = "template-present-notes.html"
MARKER = "/* tellr:presenter_line_edit */"

OLD = """  function handleKey(k){
"""
NEW = """  """ + MARKER + """
  // Tellr's line editor. A presenter Tellr opened with home= asks Tellr, on the home page's origin, whether this person
  // may edit; only on Tellr's yes do Read aloud and the notes drawer get an Edit control. Save posts the plain text to
  // the window that opened this one, on that origin, and waits for its answer.
  var EDIT_ORIGIN = (function(){
    var home = hostHome();
    try{ return home ? new URL(home).origin : null; }catch(e){ return null; }
  })();
  var lineEditors = {};
  function lineEditor(key, label, anchor, shown, current){
    var btn = document.createElement('button');
    btn.type = 'button'; btn.textContent = 'Edit'; btn.setAttribute('aria-label', 'Edit ' + label);
    btn.dataset.lineEdit = key;
    btn.style.cssText = 'margin-left:8px;padding:2px 8px;font-family:inherit;font-weight:600;font-size:11px;line-height:1.4;letter-spacing:0;text-transform:none;' +
      'border:1px solid var(--line-strong,#C4CCD6);border-radius:6px;background:var(--paper,#fff);color:var(--ink,#1B3139);cursor:pointer';
    anchor.appendChild(btn);
    var wrap = document.createElement('div'); wrap.hidden = true; wrap.dataset.lineEditor = key;
    var box = document.createElement('textarea'); box.setAttribute('aria-label', label);
    box.style.cssText = 'display:block;width:100%;min-height:96px;box-sizing:border-box;padding:8px;font:inherit;' +
      'font-size:15px;line-height:1.45;border:1px solid var(--line-strong,#C4CCD6);border-radius:8px;' +
      'background:var(--paper,#fff);color:var(--ink,#1B3139);resize:vertical';
    var row = document.createElement('div'); row.style.cssText = 'display:flex;gap:8px;align-items:center;margin-top:6px';
    var save = document.createElement('button'); save.type = 'button'; save.textContent = 'Save'; save.style.cssText = btn.style.cssText.replace('margin-left:8px;', '');
    var cancel = document.createElement('button'); cancel.type = 'button'; cancel.textContent = 'Cancel'; cancel.style.cssText = save.style.cssText;
    var status = document.createElement('span'); status.setAttribute('role', 'status'); status.style.cssText = 'font-size:12px;color:var(--muted,#5A6F77)';
    row.appendChild(save); row.appendChild(cancel); row.appendChild(status);
    wrap.appendChild(box); wrap.appendChild(row);
    shown.parentNode.insertBefore(wrap, shown.nextSibling);
    var ed = {id:null, wrap:wrap, status:status, shown:shown, btn:btn};
    function close(){ wrap.hidden = true; shown.style.display = ''; btn.hidden = false; ed.id = null; }
    btn.addEventListener('click', function(e){
      e.stopPropagation();
      var line = current();
      if(!line || !line.id) return;
      ed.id = line.id; box.value = line.text || ''; status.textContent = '';
      wrap.hidden = false; shown.style.display = 'none'; btn.hidden = true; box.focus();
    });
    cancel.addEventListener('click', function(e){ e.stopPropagation(); close(); });
    save.addEventListener('click', function(e){
      e.stopPropagation();
      if(!ed.id || !host || host.closed) return;
      status.textContent = 'Saving...';
      try{ host.postMessage({type:'htmlit:line-edit', version:1, id:ed.id, text:box.value}, EDIT_ORIGIN); }
      catch(err){ status.textContent = 'Could not reach Tellr.'; }
    });
    // keys typed here are text, not the presenter's arrow and N shortcuts
    box.addEventListener('keydown', function(e){
      e.stopPropagation();
      if(e.key === 'Escape') close();
      else if(e.key === 'Enter' && (e.metaKey || e.ctrlKey)) save.click();
    });
    ed.close = close;
    lineEditors[key] = ed;
  }
  function startEditing(){
    if(lineEditors.say || lineEditors.notes) return;
    var sayBox = document.getElementById('say'), sayLabel = document.querySelector('.script .lbl');
    var notesBox = document.getElementById('notes'), notesLabel = document.querySelector('#drawer .dl');
    if(sayBox && sayLabel) lineEditor('say', 'Read aloud', sayLabel, sayBox,
      function(){ return lastData ? {id:lastData.sayId, text:lastData.say || ''} : null; });
    if(notesBox && notesLabel) lineEditor('notes', 'Background notes', notesLabel, notesBox,
      function(){ return lastData ? {id:lastData.notesId, text:lastData.notesText || ''} : null; });
  }
  if(EDIT_ORIGIN && host){
    var editAsks = 0, editTimer = null;
    var askEdit = function(){
      if(lineEditors.say || lineEditors.notes || editAsks++ >= 10 || host.closed){ clearInterval(editTimer); return; }
      try{ host.postMessage({type:'htmlit:line-edit-ask', version:1}, EDIT_ORIGIN); }catch(e){}
    };
    window.addEventListener('message', function(ev){
      var d = ev.data;
      if(ev.source !== host || ev.origin !== EDIT_ORIGIN || !d) return;
      if(d.type === 'htmlit:line-edit-ok'){ clearInterval(editTimer); startEditing(); return; }
      if(d.type !== 'htmlit:line-saved') return;
      Object.keys(lineEditors).forEach(function(k){
        var ed = lineEditors[k];
        if(!ed.id || ed.id !== d.id) return;
        if(d.ok === true){ ed.close(); ed.status.textContent = ''; }
        else ed.status.textContent = typeof d.error === 'string' && d.error ? d.error.slice(0, 200) : 'Could not save.';
      });
    });
    askEdit();
    editTimer = setInterval(askEdit, 1000);
  }
""" + OLD


def patch(root: pathlib.Path) -> list[tuple[str, str]]:
    path = pathlib.Path(root) / TARGET
    text = path.read_text(encoding="utf-8")
    if NEW in text:
        return [(str(path), "already")]
    if MARKER in text or text.count(OLD) != 1 or "function hostHome(){" not in text:
        raise ValueError(f"presenter_line_edit: {path}: html-it's presenter passage changed, so this patch no longer "
                         "matches it. If the synced release lets a host edit spoken lines from the presenter, delete "
                         "this patch; if not, update presenter_line_edit.py.")
    path.write_text(text.replace(OLD, NEW), encoding="utf-8")
    return [(str(path), "patched")]


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print(__doc__, file=sys.stderr)
        sys.exit(2)
    try:
        results = patch(pathlib.Path(sys.argv[1]))
    except (ValueError, OSError) as e:
        print(f"presenter_line_edit: {e}", file=sys.stderr)
        sys.exit(1)
    n = sum(r == "patched" for _, r in results)
    print(f"presenter_line_edit: {n} patched, {len(results) - n} already patched")
