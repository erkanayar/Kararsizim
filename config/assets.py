"""{% asset 'css/main.css' %}: a static URL with a version suffix (?v=...).

Static files are served under fixed names, so after a deploy browsers could
keep using an old main.css or vote.js from their cache. The suffix changes
whenever any file under static/ changes, so a new deploy always gets new URLs.

Deliberately not ManifestStaticFilesStorage: that one needs a manifest written
by collectstatic at run time, and if Vercel's function did not have it every
page would fail. This can never fail: without a version it is plain {% static %}.

Registered as a template builtin (settings.TEMPLATES), so no {% load %} needed.
"""
import hashlib
import os

from django import template
from django.conf import settings
from django.templatetags.static import static

register = template.Library()


def _compute_version():
    """Short hash of every file under STATICFILES_DIRS (names and contents)."""
    digest = hashlib.sha256()
    found = False
    for root in settings.STATICFILES_DIRS:
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames.sort()
            for name in sorted(filenames):
                path = os.path.join(dirpath, name)
                try:
                    with open(path, "rb") as f:
                        data = f.read()
                except OSError:
                    continue
                digest.update(os.path.relpath(path, root).replace(os.sep, "/").encode())
                digest.update(data)
                found = True
    if found:
        return digest.hexdigest()[:10]
    # Static sources not shipped with the function: fall back to the commit.
    return os.environ.get("VERCEL_GIT_COMMIT_SHA", "")[:10]


VERSION = _compute_version()


@register.simple_tag
def asset(path):
    url = static(path)
    return f"{url}?v={VERSION}" if VERSION else url
