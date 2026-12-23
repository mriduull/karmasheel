"""Keep stored photo files in step with the database.

A file is removed only after the change that dropped it has committed, and only
if no profile refers to it. Anything that goes wrong here leaves an unused file
behind, never a profile without its photo. ``normalize_profile_photos`` lists
unused files.

Django reports commits but not rollbacks, so a model cannot clean up after a
transaction that its caller rolls back. Code that saves a new photo must do so
inside ``discard_rolled_back_photos``, as the API, the admin and
``normalize_profile_photos`` do.
"""

import logging
from contextlib import contextmanager
from contextvars import ContextVar

from django.db import Error, transaction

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
    except Error:
        logger.exception("Could not check whether a profile photo is still used")
        return
    remove_photo_file(model._meta.get_field("profile_photo").storage, name)


def delete_photo_after_commit(model, name, using):
    if name:
        transaction.on_commit(
            lambda: delete_unused_photo(model, name, using), using=using
        )


def note_new_photo(name):
    """Record a file written inside ``discard_rolled_back_photos``."""

    names = _new_photos.get()
    if names is not None:
        names.append(name)


@contextmanager
def discard_rolled_back_photos(model, using="default"):
    """Remove photos written inside this block that no profile refers to at its end.

    Covers transactions and savepoints that roll back, with or without an
    exception. Must wrap the outermost transaction: a caller's transaction could
    still roll back later, so being inside one raises RuntimeError.
    """

    # Django's own check. It allows the transactions that TestCase adds.
    with transaction.atomic(using=using, durable=True):
        pass
    names = []
    token = _new_photos.set(names)
    try:
        yield
    finally:
        _new_photos.reset(token)
        for name in names:
            delete_unused_photo(model, name, using)
