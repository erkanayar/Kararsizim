from django.shortcuts import render

# Browser features the site never uses; turning them off means an injected
# script or a framed page can't ask for them either.
PERMISSIONS_POLICY = (
    "camera=(), microphone=(), geolocation=(), payment=(), usb=()"
)


class PermissionsPolicyMiddleware:
    """Send a Permissions-Policy header (Django has no setting for it)."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        response.headers.setdefault("Permissions-Policy", PERMISSIONS_POLICY)
        return response


class FriendlyMethodNotAllowedMiddleware:
    """Replace Django's empty "405 Method Not Allowed" body with a readable page.

    `require_POST` and friends return an empty response; browsers then show a
    blank page. JSON/XHR callers still get the same status code and `Allow` header.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        if response.status_code == 405 and not response.content:
            page = render(request, "405.html", status=405)
            if response.has_header("Allow"):
                page["Allow"] = response["Allow"]
            return page
        return response
