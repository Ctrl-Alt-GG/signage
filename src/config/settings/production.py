from django.core.exceptions import ImproperlyConfigured

from .base import *  # noqa: F403
from .base import BASE_DIR, env

DEBUG = False
SECRET_KEY = env("DJANGO_SECRET_KEY")
ALLOWED_HOSTS = env.list("DJANGO_ALLOWED_HOSTS")

# Keep refresh locks atomic across workers and snapshots persistent across restarts.
# The backend's default disk would unpickle data from the cache volume.
CACHES = {
    "default": {
        "BACKEND": "diskcache_community.DjangoCache",
        "DISK": "signage.cache.SignageDisk",
        "LOCATION": env("CACHE_DIR", default=str(BASE_DIR / "data" / "cache")),
        "SHARDS": 4,
        "DATABASE_TIMEOUT": 0.25,
        "OPTIONS": {"size_limit": 256 * 1024 * 1024},
    }
}

# The admin signs organizers in with a password and holds the upstream credentials, so it
# is only reachable over HTTPS: a plain request is redirected, and the cookies are never
# sent without TLS. The screens need no login. They may poll the API over plain HTTP on the
# venue network, which is why the API and the health check are exempt from the redirect.
LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "[::1]"})
INSECURE_LOCAL = env.bool("DJANGO_INSECURE_LOCAL", default=False)
if INSECURE_LOCAL and not set(ALLOWED_HOSTS) <= LOOPBACK_HOSTS:
    raise ImproperlyConfigured(
        "DJANGO_INSECURE_LOCAL serves the admin without TLS, which is only for trying the "
        "stack on this machine: DJANGO_ALLOWED_HOSTS may then only list localhost addresses."
    )

SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SECURE_SSL_REDIRECT = not INSECURE_LOCAL
SECURE_REDIRECT_EXEMPT = [r"^api/v1/", r"^health/"]
SESSION_COOKIE_SECURE = not INSECURE_LOCAL
CSRF_COOKIE_SECURE = not INSECURE_LOCAL
# Browsers that have seen the admin over HTTPS never ask its host name over plain HTTP
# again, so nobody on the venue network can strip TLS from a later visit. Screens that
# load the display over plain HTTP therefore use the IP address or another host name, one
# that isn't below the admin's (see the README).
SECURE_HSTS_SECONDS = env.int("DJANGO_SECURE_HSTS_SECONDS", default=31_536_000)
SECURE_HSTS_INCLUDE_SUBDOMAINS = True
# Preload lists only accept apex domains; signage runs on a dedicated subdomain.
SECURE_HSTS_PRELOAD = False
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"
# The overview in the admin shows every screen in a frame.
X_FRAME_OPTIONS = "SAMEORIGIN"
SILENCED_SYSTEM_CHECKS = ["security.W019", "security.W021"]
