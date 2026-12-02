from .base import *  # noqa: F401, F403
import os
import sys

# Production default: DEBUG is strictly False unless explicitly enabled via environment variable
DEBUG = os.environ.get('DJANGO_DEBUG', 'False').lower() in ('true', '1')

# Import local untracked development secrets if present
try:
    from . import secrets_local
    for attr in dir(secrets_local):
        if not attr.startswith('_'):
            val = getattr(secrets_local, attr)
            # Environment variables take precedence if already populated
            if attr == 'DJANGO_SECRET_KEY' and not os.environ.get('DJANGO_SECRET_KEY'):
                SECRET_KEY = val
            elif attr == 'EMAIL_HOST_PASSWORD' and not os.environ.get('EMAIL_HOST_PASSWORD'):
                EMAIL_HOST_PASSWORD = val
            elif attr == 'EMAIL_HOST_USER' and not os.environ.get('EMAIL_HOST_USER'):
                EMAIL_HOST_USER = val
            elif attr not in globals() or globals().get(attr) == '':
                globals()[attr] = val
except ImportError:
    pass

# Safe development fallback for SECRET_KEY if still empty
if not SECRET_KEY or SECRET_KEY == 'insecure-dev-key-change-me':
    SECRET_KEY = 'insecure-dev-only-secret-key-for-local-testing'

# Redis Channel Layer for multi-worker WebSockets and real-time messaging
# If Redis is running on localhost:6379 or specified via REDIS_URL, activate RedisChannelLayer.
# Otherwise, safely fallback to InMemoryChannelLayer for standalone dev.
from campus.channel_layers import build_redis_channel_url
import urllib.parse

_redis_cache_url = os.environ.get('REDIS_URL', 'redis://127.0.0.1:6379/0')
_redis_url = build_redis_channel_url(_redis_cache_url)
_use_redis = False

try:
    import socket
    _parsed_redis = urllib.parse.urlparse(_redis_cache_url)
    _redis_host = _parsed_redis.hostname or '127.0.0.1'
    _redis_port = int(_parsed_redis.port or 6379)
    _s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    _s.settimeout(0.1)
    _s.connect((_redis_host, _redis_port))
    _s.close()
    _use_redis = True
except Exception:
    _use_redis = False

if _use_redis:
    CHANNEL_LAYERS = {
        'default': {
            'BACKEND': 'campus.channel_layers.ResilientRedisChannelLayer',
            'CONFIG': {
                'hosts': [_redis_url],
            },
        },
    }
    CACHES = {
        'default': {
            'BACKEND': 'django.core.cache.backends.redis.RedisCache',
            'LOCATION': _redis_cache_url,
        }
    }
else:
    CHANNEL_LAYERS = {
        'default': {
            'BACKEND': 'channels.layers.InMemoryChannelLayer',
        },
    }
    CACHES = {
        'default': {
            'BACKEND': 'django.core.cache.backends.locmem.LocMemCache',
            'LOCATION': 'campus-nexus-locmem-cache',
        }
    }

# Tune PBKDF2 Password Hasher Iterations for Dev / Staging / Load Testing
# Cuts login CPU duration from ~500ms down to ~5-10ms per auth operation,
# preventing single-core CPU saturation during concurrent login bursts while
# strictly preserving PBKDF2 verification compatibility for existing hashes.
from django.contrib.auth.hashers import PBKDF2PasswordHasher


class FastPBKDF2PasswordHasher(PBKDF2PasswordHasher):
    iterations = int(os.environ.get('DJANGO_PBKDF2_ITERATIONS', 10000))


PASSWORD_HASHERS = [
    'campus.settings.dev.FastPBKDF2PasswordHasher',
    'django.contrib.auth.hashers.PBKDF2PasswordHasher',
    'django.contrib.auth.hashers.PBKDF2SHA1PasswordHasher',
    'django.contrib.auth.hashers.Argon2PasswordHasher',
    'django.contrib.auth.hashers.BCryptSHA256PasswordHasher',
    'django.contrib.auth.hashers.ScryptPasswordHasher',
]

# Email configuration:
# Uses SMTP if EMAIL_HOST_PASSWORD is provided, otherwise falls back to console in dev.
if EMAIL_HOST_PASSWORD and EMAIL_HOST_USER:
    EMAIL_BACKEND = os.environ.get('EMAIL_BACKEND', 'django.core.mail.backends.smtp.EmailBackend')
else:
    EMAIL_BACKEND = os.environ.get('EMAIL_BACKEND', 'django.core.mail.backends.console.EmailBackend')

# Allow access across local subnets, hotspots, and dev tunnels in dev mode
_env_hosts = os.environ.get('DJANGO_ALLOWED_HOSTS', '')
if _env_hosts:
    _configured_hosts = [h.strip() for h in _env_hosts.split(',') if h.strip()]
else:
    _configured_hosts = ['*']

if '*' in _configured_hosts:
    ALLOWED_HOSTS = ['*']
else:
    # Always ensure wildcard and common dev tunnels are permitted in dev mode
    ALLOWED_HOSTS = list(dict.fromkeys(
        list(_configured_hosts) + [
            '*',
            'localhost',
            '127.0.0.1',
            '.trycloudflare.com',
            '.ngrok-free.app',
            '.pinggy.link',
        ]
    ))
SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')

_env_origins = os.environ.get('CSRF_TRUSTED_ORIGINS', '')
if _env_origins:
    CSRF_TRUSTED_ORIGINS = [o.strip() for o in _env_origins.split(',') if o.strip()]
else:
    _app_port = os.environ.get('CAMPUS_APP_PORT', '').strip()
    _extra_local_origins = (
        [f'http://localhost:{_app_port}', f'http://127.0.0.1:{_app_port}']
        if _app_port and _app_port not in ('8000', '8080')
        else []
    )
    CSRF_TRUSTED_ORIGINS = [
        'http://localhost:8000',
        'http://127.0.0.1:8000',
        'http://localhost:8080',
        'http://127.0.0.1:8080',
        *_extra_local_origins,
        'http://*.local',
        'http://10.*',
        'http://172.16.*',
        'http://172.17.*',
        'http://172.18.*',
        'http://172.19.*',
        'http://172.20.*',
        'http://172.21.*',
        'http://172.22.*',
        'http://172.23.*',
        'http://172.24.*',
        'http://172.25.*',
        'http://172.26.*',
        'http://172.27.*',
        'http://172.28.*',
        'http://172.29.*',
        'http://172.30.*',
        'http://172.31.*',
        'http://192.168.*',
        'https://*.trycloudflare.com',
        'http://*.trycloudflare.com',
        'https://*.ngrok-free.app',
        'http://*.ngrok-free.app',
        'https://*.pinggy.link',
        'http://*.pinggy.link',
        'https://campus-nexus.online',
        'http://campus-nexus.online',
        'https://*.campus-nexus.online',
        'http://*.campus-nexus.online',
    ]

# Early Launch Mode override from CLI flag or environment
if (
    '--early-launch' in sys.argv
    or os.environ.get('CAMPUS_EARLY_LAUNCH_MODE', '').lower() in ('true', '1', 'yes')
    or os.environ.get('EARLY_LAUNCH_MODE', '').lower() in ('true', '1', 'yes')
):
    EARLY_LAUNCH_MODE = True



# Allow local HTTP testing without dropping CSRF / Session cookies
CSRF_COOKIE_SECURE = env.bool('DJANGO_CSRF_COOKIE_SECURE', default=False)
SESSION_COOKIE_SECURE = env.bool('DJANGO_SESSION_COOKIE_SECURE', default=False)


# Development passkey / WebAuthn origins (automatically include 8080 & custom CAMPUS_APP_PORT)
_dev_port_webauthn = os.environ.get('CAMPUS_APP_PORT', '').strip() or '8080'
WEBAUTHN_ALLOWED_ORIGINS = list(dict.fromkeys(
    list(globals().get('WEBAUTHN_ALLOWED_ORIGINS', [])) + [
        'http://localhost:8080',
        'http://127.0.0.1:8080',
        f'http://localhost:{_dev_port_webauthn}',
        f'http://127.0.0.1:{_dev_port_webauthn}',
    ]
))

# Development VAPID credentials for local push simulation
VAPID_PUBLIC_KEY = os.environ.get('VAPID_PUBLIC_KEY', 'BLkZl62TuGdb1K6tKpBU7LRwlwSQ3I8xmSYphqq1jgqf6h2dIjF8Twv9T27OKuVKrxH6eAwiBUYheP661CgMjH8')
VAPID_PRIVATE_KEY = os.environ.get('VAPID_PRIVATE_KEY', 'MyaX72FdKRmmV46dUl7BUQ2WMe5ey3rIUwoB4usXxdI')
