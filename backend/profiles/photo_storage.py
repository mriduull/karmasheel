"""Keep stored photo files in step with the database.

A file is removed only after the change that dropped it has committed, or the
transaction that wrote it has rolled back, and only if no profile refers to it.
When it is not certain how a transaction ended, the file is kept.

The check and the removal are two steps. This is safe because every upload gets a
random name that only its own save writes, and ``WorkerProfile.save`` reads the
current name under a row lock instead of writing back an old one. It is not safe
for code that gives the same name to several profiles or writes names directly.

Django reports commits but not rollbacks, so a model cannot clean up after a
transaction that its caller rolls back. Code that saves a photo in a transaction
must use ``discard_rolled_back_photos``, as the admin and
``normalize_profile_photos`` do. Only photos saved with ``WorkerProfile.save`` are
covered, not ``FieldFile.save``, ``bulk_create``, queryset updates or direct use
of the storage. ``normalize_profile_photos`` lists unused files.
"""

import logging
from contextlib import contextmanager
from contextvars import ContextVar

from django.db import Error, IntegrityError, transaction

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


def require_no_transaction(using="default"):
    """Raise RuntimeError inside a transaction, which could still roll back later."""

    # Django's own check. It allows the transactions that TestCase adds.
    with transaction.atomic(using=using, durable=True):
        pass


def may_have_committed(error):
    """Whether a commit that raised ``error`` can still have succeeded.

    A lost connection leaves this open, and the change may become visible only
    later. A violated constraint is a clear refusal.
    """

    return not isinstance(error, IntegrityError)


def report_kept_photos(names):
    for name in names:
        logger.error(
            "Kept profile photo %s: the database did not confirm whether its "
            "change was committed",
            name,
        )


@contextmanager
def discard_rolled_back_photos(model, using="default"):
    """Run the block in a transaction, and remove its new photos if it rolls back.

    Also covers savepoints, and rollbacks without an exception. This must be the
    outermost transaction, otherwise it raises RuntimeError.
    """

    names = []
    token = _new_photos.set(names)
    finished = uncertain = False
    try:
        with transaction.atomic(using=using, durable=True):
            yield
            finished = True
    except BaseException as error:
        # After the block has finished, only the commit can fail.
        uncertain = finished and may_have_committed(error)
        raise
    finally:
        _new_photos.reset(token)
        if uncertain:
            report_kept_photos(names)
        else:
            for name in names:
                delete_unused_photo(model, name, using)
