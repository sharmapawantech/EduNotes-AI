"""ORM model package.

Defines the business entities the Service Layer persists through
:mod:`app.repositories`: :class:`~app.database.models.user.User`,
:class:`~app.database.models.course.Course`,
:class:`~app.database.models.video.Video`,
:class:`~app.database.models.transcript.Transcript`,
:class:`~app.database.models.chunk.Chunk`, and
:class:`~app.database.models.artifact.Artifact`. Each subclasses
:class:`app.database.base.Base` and lives in its own module.

Quiz, quiz-attempt, flashcard, and flashcard-progress data are
intentionally *not* modeled here: that data's authoritative store is
the legacy Postgres tables owned directly by
:mod:`app.gateways.quiz`, :mod:`app.gateways.flashcards`,
:mod:`app.gateways.review`, and :mod:`app.gateways.attempts` (each
opens its own connection via its wrapped legacy module's
``connect_db()``). Modeling them a second time here would create two
disagreeing sources of truth for the same rows; the corresponding
repositories (``QuizRepository``, ``FlashcardRepository``) remain
available in :mod:`app.repositories` for a future phase that
introduces a service-layer-owned copy of that data, but no service in
this phase constructs one.
"""

from app.database.models.artifact import Artifact
from app.database.models.chunk import Chunk
from app.database.models.conversation import ChatConversation, ChatMessage
from app.database.models.course import Course
from app.database.models.folder import Folder
from app.database.models.transcript import Transcript
from app.database.models.user import User
from app.database.models.video import Video

__all__ = [
    "User",
    "Course",
    "Folder",
    "Video",
    "Transcript",
    "Chunk",
    "Artifact",
    "ChatConversation",
    "ChatMessage",
]
