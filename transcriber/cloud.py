"""HTTP transport for the application's cloud requests."""
from __future__ import annotations

import re
import urllib.error
import urllib.parse
import urllib.request


_HOST_PORT = re.compile(
    r"(?:[a-zA-Z0-9.-]+|\[[0-9a-fA-F:.]+\]):[0-9]+"
)
_LABEL = re.compile(r"[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?")
_PROXY_FORMAT = "Укажите прокси в формате http://хост:порт без логина, пароля и пути."


def validate_proxy(value: str) -> str:
    if not isinstance(value, str):
        raise ValueError(_PROXY_FORMAT)
    value = value.strip()
    if not value:
        return ""
    try:
        url = urllib.parse.urlsplit(value)
        port = url.port
    except ValueError:
        raise ValueError(_PROXY_FORMAT) from None
    scheme, _, host_port = value.partition("://")
    if (scheme.lower() != "http" or host_port != url.netloc
            or not _HOST_PORT.fullmatch(host_port) or not port):
        raise ValueError(_PROXY_FORMAT)
    if not url.netloc.startswith("["):
        host = url.hostname.removesuffix(".")
        if len(host) > 253 or not all(_LABEL.fullmatch(label) for label in host.split(".")):
            raise ValueError(_PROXY_FORMAT)
    return value


class _ExplicitProxyHandler(urllib.request.ProxyHandler):
    def proxy_open(self, request: urllib.request.Request, proxy: str, scheme: str) -> None:
        # An application proxy takes precedence over system proxy bypass rules.
        request.set_proxy(proxy, "http")


class _ProxyRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        destination = urllib.parse.urlsplit(newurl)
        if destination.scheme != "https" or destination.netloc != urllib.parse.urlsplit(req.full_url).netloc:
            fp.close()
            raise urllib.error.URLError("Недопустимый адрес перенаправления")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def open_cloud(request: urllib.request.Request, *, timeout: float,
               cloud_proxy: str = ""):
    try:
        proxy = validate_proxy(cloud_proxy)
    except ValueError as error:
        raise urllib.error.URLError(str(error)) from error
    if not proxy:
        return urllib.request.urlopen(request, timeout=timeout)
    host_port = urllib.parse.urlsplit(proxy).netloc
    handler = _ExplicitProxyHandler({"http": host_port, "https": host_port})
    return urllib.request.build_opener(handler, _ProxyRedirectHandler()).open(
        request, timeout=timeout)


class _HttpsRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if urllib.parse.urlsplit(newurl).scheme != "https":
            fp.close()
            raise urllib.error.URLError("Недопустимый адрес перенаправления")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def open_download(request: urllib.request.Request, *, timeout: float, cloud_proxy: str = ""):
    """Открытый файл без ключей. Хранилище моделей отдаёт его с другого адреса, поэтому
    перенаправление разрешено, но только по https; подлинность проверяет отпечаток."""
    try:
        proxy = validate_proxy(cloud_proxy)
    except ValueError as error:
        raise urllib.error.URLError(str(error)) from error
    handlers = [_HttpsRedirect()]
    if proxy:
        host_port = urllib.parse.urlsplit(proxy).netloc
        handlers.append(_ExplicitProxyHandler({"http": host_port, "https": host_port}))
    return urllib.request.build_opener(*handlers).open(request, timeout=timeout)
