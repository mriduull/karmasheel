"""Keep stored photo files in step with the database.

A file is removed only after the change that dropped it has committed, and only
if no profile refers to it. Anything that goes wrong here leaves an unused file
behind, never a profile without its photo. ``normalize_profile_photos`` lists
unused files.
"""

import logging
from contextlib import contextmanager
from contextvars import ContextVar

from django.db import DatabaseError, transaction

logger = logging.getLogger(__name__)

_new_photos = ContextVar("new_photos", default=None)


def remove_photo_file(storage, name):
    try:
        storage.delete(name)
    except OSError:
        logger.exception("Could not remove an unused profile photo")


def delete_unused_photo(model, name, using):
    """Delete a stored photo unless a profile still refers to it."""

    if not name:
        return
    try:
        if model._base_manager.using(using).filter(profile_photo=name).exists():
            return
    except DatabaseError:
        logger.exception("Could not check whether a profile photo is still used")
        return
    remove_photo_file(model._meta.get_field("profile_photo").storage, name)


def delete_photo_after_commit(model, name, using):
    if name:
        transaction.on_commit(
            lambda: delete_unused_photo(model, name, using), using=using
        )


def note_new_photo(name):
    """Record a file written inside ``discard_new_photos_on_error``."""

    names = _new_photos.get()
    if names is not None:
        names.append(name)


@contextmanager
def discard_new_photos_on_error(model, using="default"):
    """Remove photos written by a surrounding transaction that rolls back.

    Files are not part of the transaction, so this must wrap it from outside.
    """

    names = []
    token = _new_photos.set(names)
    try:
        yield
    except BaseException:
        for name in names:
            delete_unused_photo(model, name, using)
        raise
    finally:
        _new_photos.reset(token)
