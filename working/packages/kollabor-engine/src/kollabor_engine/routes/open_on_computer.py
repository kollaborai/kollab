"""Open a computer-local web address after a phone user's request."""

import ipaddress
import webbrowser
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

router = APIRouter(tags=["computer-links"])


class OpenAddress(BaseModel):
    url: str


@router.post("/open-on-computer")
def open_on_computer(address: OpenAddress):
    url = address.url
    try:
        parsed = urlsplit(url)
        host = parsed.hostname or ""
        _ = parsed.port  # Validate the port, even when it is not otherwise needed.
        if any(ord(char) <= 32 or ord(char) == 127 for char in url):
            raise ValueError("Whitespace or control character")
        if parsed.scheme not in ("http", "https") or parsed.username is not None or parsed.password is not None:
            raise ValueError("Not a local web address")
        if host != "localhost" and not host.endswith(".localhost"):
            ip = ipaddress.ip_address(host)
            local_ips = (ipaddress.ip_address("0.0.0.0"), ipaddress.ip_address("::"), ipaddress.ip_address("::1"))
            if ip not in ipaddress.ip_network("127.0.0.0/8") and ip not in local_ips:
                raise ValueError("Not a local address")
    except ValueError:
        raise HTTPException(status_code=400, detail="Not a computer-local web address") from None
    try:
        opened = webbrowser.open(url)
    except Exception:
        opened = False
    if not opened:
        raise HTTPException(status_code=500, detail="Could not open address")
    return {"opened": True}
