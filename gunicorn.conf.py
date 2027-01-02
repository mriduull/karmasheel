"""Read automatically when Gunicorn starts in the repository root (Procfile, render.yaml)."""


def post_worker_init(worker):
    # Runs in each worker after the fork, also with --preload. Never load the
    # embedding model in the master process: its workers would hang.
    from taxonomy import semantic_warmup

    semantic_warmup.start()
