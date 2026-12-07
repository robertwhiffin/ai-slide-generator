"""One refusal for every per-slide and export route on an html-it deck."""
from fastapi import HTTPException

from src.services import htmlit_deck

EDIT_DETAIL = "This is an html-it deck. Change it through the chat."
EXPORT_DETAIL = "This is an html-it deck. Export it from the deck's Print menu."


def refuse_if_htmlit(session_id, *, export: bool = False) -> None:
    """409 on an html-it deck. A failed lookup raises HtmlitKindUnavailableError (503), never a quiet pass."""
    if session_id and htmlit_deck.session_kind(session_id) == "htmlit":
        raise HTTPException(status_code=409, detail=EXPORT_DETAIL if export else EDIT_DETAIL)
