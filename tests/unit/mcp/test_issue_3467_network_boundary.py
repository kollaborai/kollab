"""MCP authorization discovery cannot redirect the engine to private hosts."""

import asyncio
import datetime
import ipaddress
import socket
import ssl
from pathlib import Path

import httpx2
import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID

from kollabor_agent.mcp_network import MCPNetworkTransport


def _answers(*addresses):
    return [(socket.AF_INET6 if ':' in address else socket.AF_INET, socket.SOCK_STREAM, 6, '', (address, 443))
            for address in addresses]


@pytest.mark.asyncio
async def test_discovery_pins_public_addresses_and_blocks_private(monkeypatch):
    loop = asyncio.get_running_loop()
    lookups = []

    async def resolve(host, port, **_kwargs):
        lookups.append(host)
        if host == 'server.example':
            return _answers('10.1.2.3')  # The server was explicitly selected.
        if host == 'auth.example':
            # A later lookup could rebind to a private address.
            return _answers('10.2.3.4', '8.8.8.8') if lookups.count(host) == 1 else _answers('127.0.0.1')
        return _answers('127.0.0.1', '::1', '224.0.0.1')

    seen = []

    async def respond(request):
        seen.append((request.url.host, request.headers['host'], request.extensions['sni_hostname']))
        return httpx2.Response(200, text='ok')

    monkeypatch.setattr(loop, 'getaddrinfo', resolve)
    monkeypatch.setattr(httpx2, 'AsyncHTTPTransport', lambda **_kwargs: httpx2.MockTransport(respond))
    monkeypatch.setattr('urllib.request.getproxies', lambda: {})
    async with httpx2.AsyncClient(transport=MCPNetworkTransport('https://server.example/mcp')) as client:
        assert (await client.get('https://server.example/mcp')).text == 'ok'
        assert (await client.get('https://auth.example/token')).text == 'ok'
        assert (await client.get('https://auth.example/token')).text == 'ok'
        with pytest.raises(httpx2.ConnectError, match='not permitted'):
            await client.get('https://private.example/secret')
    assert seen == [
        ('10.1.2.3', 'server.example', 'server.example'),
        ('8.8.8.8', 'auth.example', 'auth.example'),
        ('8.8.8.8', 'auth.example', 'auth.example'),
    ]
    assert lookups.count('auth.example') == 1


@pytest.mark.asyncio
async def test_connect_failure_falls_back_but_started_request_is_not_retried(monkeypatch):
    loop = asyncio.get_running_loop()

    async def resolve(_host, _port, **_kwargs):
        return _answers('8.8.8.8', '1.1.1.1')

    calls = []
    started = False

    class FixtureTransport(httpx2.AsyncBaseTransport):
        async def handle_async_request(self, request):
            calls.append(request.url.host)
            if started:
                await request.aread()
                raise httpx2.ConnectError('failed after reading body', request=request)
            if request.url.host == '8.8.8.8':
                raise httpx2.ConnectError('connection failed', request=request)
            assert await request.aread() == b'payload'
            return httpx2.Response(200)

    monkeypatch.setattr(loop, 'getaddrinfo', resolve)
    monkeypatch.setattr(httpx2, 'AsyncHTTPTransport', lambda **_kwargs: FixtureTransport())
    monkeypatch.setattr('urllib.request.getproxies', lambda: {})
    async with httpx2.AsyncClient(transport=MCPNetworkTransport('https://server.example')) as client:
        assert (await client.post('https://auth.example/token', content=b'payload')).status_code == 200
        assert calls == ['8.8.8.8', '1.1.1.1']
        calls.clear()
        started = True
        with pytest.raises(httpx2.ConnectError):
            await client.post('https://auth.example/token', content=b'payload')
        assert calls == ['8.8.8.8']


@pytest.mark.asyncio
async def test_inflight_request_does_not_block_another_and_cancellation_is_not_retried(monkeypatch):
    loop = asyncio.get_running_loop()
    first_started, second_started = asyncio.Event(), asyncio.Event()
    calls = []

    async def resolve(_host, _port, **_kwargs):
        return _answers('8.8.8.8', '1.1.1.1')

    class FixtureTransport(httpx2.AsyncBaseTransport):
        async def handle_async_request(self, request):
            calls.append(request.url.path)
            if request.url.path == '/first':
                first_started.set()
                await asyncio.Event().wait()
            second_started.set()
            return httpx2.Response(200)

    monkeypatch.setattr(loop, 'getaddrinfo', resolve)
    monkeypatch.setattr(httpx2, 'AsyncHTTPTransport', lambda **_kwargs: FixtureTransport())
    monkeypatch.setattr('urllib.request.getproxies', lambda: {})
    async with httpx2.AsyncClient(transport=MCPNetworkTransport('https://server.example')) as client:
        first = asyncio.create_task(client.post('https://auth.example/first'))
        await asyncio.wait_for(first_started.wait(), timeout=10)
        second = asyncio.create_task(client.get('https://auth.example/second'))
        await asyncio.wait_for(second_started.wait(), timeout=10)
        assert (await second).status_code == 200
        first.cancel()
        with pytest.raises(asyncio.CancelledError):
            await first
    assert calls == ['/first', '/second']


@pytest.mark.asyncio
async def test_pinned_tls_preserves_hostname_and_rejects_mismatch(monkeypatch, tmp_path: Path):
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'localhost')])
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(now - datetime.timedelta(days=1))
            .not_valid_after(now + datetime.timedelta(days=1))
            .add_extension(x509.SubjectAlternativeName([x509.DNSName('localhost')]), critical=False)
            .sign(key, hashes.SHA256()))
    cert_path, key_path = tmp_path / 'cert.pem', tmp_path / 'key.pem'
    cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    key_path.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                           serialization.NoEncryption()))
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(cert_path, key_path)
    seen = []
    context.set_servername_callback(lambda _socket, hostname, _context: seen.append(hostname))

    async def serve(reader, writer):
        try:
            await reader.readuntil(b'\r\n\r\n')
            writer.write(b'HTTP/1.1 200 OK\r\nContent-Length: 2\r\nConnection: close\r\n\r\nok')
            await writer.drain()
        finally:
            writer.close()
            try:
                await writer.wait_closed()
            except ConnectionError:
                pass

    listener = await asyncio.start_server(serve, '127.0.0.1', 0, ssl=context)
    port = listener.sockets[0].getsockname()[1]
    monkeypatch.setenv('SSL_CERT_FILE', str(cert_path))
    monkeypatch.setattr('urllib.request.getproxies', lambda: {})
    async with listener:
        async with httpx2.AsyncClient(transport=MCPNetworkTransport(f'https://localhost:{port}')) as client:
            assert (await client.get(f'https://localhost:{port}/')).text == 'ok'
            assert seen == ['localhost']
        targets = []
        proxy_closed = asyncio.Event()

        async def proxy(reader, writer):
            first = (await reader.readuntil(b'\r\n\r\n')).splitlines()[0].decode()
            method, target, _version = first.split(' ')
            assert method == 'CONNECT'
            targets.append(target)
            host, target_port = target.rsplit(':', 1)
            upstream_reader, upstream_writer = await asyncio.open_connection(host, int(target_port))
            writer.write(b'HTTP/1.1 200 Connection established\r\n\r\n')
            await writer.drain()

            async def pump(source, destination):
                try:
                    while data := await source.read(65536):
                        destination.write(data)
                        await destination.drain()
                except (ConnectionError, OSError):
                    pass
                finally:
                    destination.close()

            try:
                await asyncio.gather(pump(reader, upstream_writer), pump(upstream_reader, writer))
            finally:
                proxy_closed.set()

        proxy_server = await asyncio.start_server(proxy, '127.0.0.1', 0)
        proxy_port = proxy_server.sockets[0].getsockname()[1]
        loop = asyncio.get_running_loop()
        resolve = loop.getaddrinfo

        async def local_ipv4(host, target_port, **kwargs):
            if host == 'localhost':
                return await resolve('127.0.0.1', target_port, **kwargs)
            return await resolve(host, target_port, **kwargs)

        monkeypatch.setattr(loop, 'getaddrinfo', local_ipv4)
        monkeypatch.setattr('urllib.request.getproxies', lambda: {'https': f'http://127.0.0.1:{proxy_port}'})
        monkeypatch.setattr('urllib.request.proxy_bypass', lambda _host: False)
        async with proxy_server:
            async with httpx2.AsyncClient(transport=MCPNetworkTransport(f'https://localhost:{port}')) as client:
                assert (await client.get(f'https://localhost:{port}/')).text == 'ok'
                assert targets == [f'127.0.0.1:{port}']
                assert seen[-1] == 'localhost'
            await asyncio.wait_for(proxy_closed.wait(), timeout=10)
        monkeypatch.setattr('urllib.request.getproxies', lambda: {})
        async with httpx2.AsyncClient(transport=MCPNetworkTransport(f'https://127.0.0.1:{port}')) as client:
            with pytest.raises(httpx2.ConnectError, match='CERTIFICATE_VERIFY_FAILED'):
                await client.get(f'https://127.0.0.1:{port}/')


def test_public_address_rejects_special_and_multicast():
    from kollabor_agent.mcp_network import _public_address

    for value in (
        '127.0.0.1', '10.0.0.1', '169.254.169.254', '224.0.0.1',
        '::1', '::ffff:127.0.0.1', '64:ff9b::7f00:1', 'fec0::1',
    ):
        assert not _public_address(ipaddress.ip_address(value))
    assert _public_address(ipaddress.ip_address('8.8.8.8'))
