"""Bounded, anonymous fetches from public HTTP sites."""
import asyncio
import ipaddress
import logging
import socket
from urllib.parse import urljoin, urlsplit

import httpx


# HTTPX request logging includes full URLs, which may carry signed CDN query parameters.
logging.getLogger("httpx").setLevel(logging.WARNING)


class FetchError(ValueError):
    pass


async def public_fetch(url: str, *, max_bytes: int, allowed_hosts: set[str] | None = None) -> httpx.Response:
    for _ in range(4):
        target = urlsplit(url)
        host = target.hostname
        if (
            target.scheme not in {"http", "https"} or not host or target.username or target.password
            or target.port not in {None, 80 if target.scheme == "http" else 443}
            or (allowed_hosts is not None and host not in allowed_hosts)
        ):
            raise FetchError("URL must use a permitted public HTTP(S) host")
        port = target.port or (443 if target.scheme == "https" else 80)
        loop = asyncio.get_running_loop()
        try:
            answers = await asyncio.wait_for(loop.getaddrinfo(host, port, type=socket.SOCK_STREAM), 5)
        except (OSError, TimeoutError):
            raise FetchError("Unable to resolve public host") from None
        addresses = [entry[4][0] for entry in answers]
        if not addresses or any(not ipaddress.ip_address(ip).is_global or ipaddress.ip_address(ip).is_multicast
                                for ip in addresses):
            raise FetchError("Private or reserved addresses cannot be ingested")
        pinned = httpx.URL(url).copy_with(host=addresses[0], fragment=None)
        try:
            async with httpx.AsyncClient(trust_env=False, follow_redirects=False, timeout=12) as client:
                async with client.stream("GET", pinned, headers={
                    "Host": target.netloc, "User-Agent": "AI-Business-Assistant-Crawler/1.0",
                    "Accept-Encoding": "identity",
                }, extensions={"sni_hostname": host}) as response:
                    if response.is_redirect:
                        location = response.headers.get("location")
                        if not location:
                            raise FetchError("Redirect lacked a destination")
                        url = urljoin(url, location)
                        continue
                    if response.status_code != 200:
                        raise FetchError(f"Public URL returned HTTP {response.status_code}")
                    body = bytearray()
                    async for block in response.aiter_bytes(chunk_size=65536):
                        body.extend(block)
                        if len(body) > max_bytes:
                            raise FetchError("Public response exceeded the download size limit")
                    return httpx.Response(200, content=bytes(body), headers=response.headers,
                                          request=httpx.Request("GET", url))
        except httpx.RequestError:
            raise FetchError("Public URL could not be reached") from None
    raise FetchError("Public URL exceeded the redirect limit")
