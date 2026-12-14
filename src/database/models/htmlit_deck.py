"""An html-it deck: the html-it story a session's deck is built from.

A session whose design system is an html-it deck kind (see
``src/services/htmlit_deck.py``) has no Tellr slides. Its deck is ONE html-it
document, built on every read by html-it's own builder (vendored unchanged in
``src/vendor/html_it``) from the story stored here. Tellr stores the story,
not the built HTML, so a newer html-it kit rebuilds every deck in its own
current template, as another host app does with its point of view (POV) decks.

One row per deck owner session, keyed like ``session_slide_decks``. Save
points carry the story inside the save point's ``deck_json`` under
``htmlit_story``; ``SessionManager.restore_version`` writes it back here.
"""

from datetime import datetime

from sqlalchemy import Column, DateTime, ForeignKey, Integer, Text

from src.core.database import Base


class HtmlitDeck(Base):
    __tablename__ = "session_htmlit_decks"

    id = Column(Integer, primary_key=True)
    session_id = Column(
        Integer,
        ForeignKey("user_sessions.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
    )
    # The html-it demo_story.json (demo_story.schema.json), as JSON text.
    story_json = Column(Text, nullable=False)
    # Bumped on every story write, so the editor reloads the deck frame.
    version = Column(Integer, default=1, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, nullable=False)
