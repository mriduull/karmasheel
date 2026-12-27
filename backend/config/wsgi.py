"""
WSGI config for config project.

It exposes the WSGI callable as a module-level variable named ``application``.

For more information on this file, see
https://docs.djangoproject.com/en/6.0/howto/deployment/wsgi/
"""

import os

from django.core.wsgi import get_wsgi_application

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')

application = get_wsgi_application()

# With --preload, Gunicorn imports this module in its master process, where loading
# the embedding model would hang the workers. Its workers use gunicorn.conf.py instead.
if not os.environ.get("SERVER_SOFTWARE", "").startswith("gunicorn"):
    from taxonomy import semantic_warmup

    semantic_warmup.start()
