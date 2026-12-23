"""Live sandbox escape tests against real E2B (skipped unless E2B_API_KEY is set in the
environment). They prove the properties the platform relies on: no outbound network,
hard timeouts, no secrets inside the sandbox, results read back, sandbox destroyed."""

import os

import pytest

from app.sandbox.runner import E2BRunner, ExecutionRequest

KEY = os.environ.get("E2B_API_KEY")
pytestmark = [pytest.mark.skipif(not KEY, reason="E2B_API_KEY not set"), pytest.mark.e2b]


def runner() -> E2BRunner:
    assert KEY
    return E2BRunner(api_key=KEY)


async def test_network_is_blocked_and_results_are_returned() -> None:
    """No data can be exchanged with the internet. Note: E2B's egress layer completes the TCP
    handshake to outside IPs and then drops the connection, so a bare connect() "succeeds";
    what matters is that no bytes come back (HTTP, TLS, UDP DNS, name resolution)."""
    code = (
        "import json, os, socket, ssl, urllib.request\n"
        "out = {}\n"
        "def probe(name, fn):\n"
        "    try:\n"
        "        out[name] = 'OPEN: ' + str(fn())[:80]\n"
        "    except Exception as exc:\n"
        "        out[name] = 'blocked: ' + type(exc).__name__\n"
        "probe('https_host', lambda: urllib.request.urlopen('https://example.com', timeout=8).status)\n"
        "probe('http_ip', lambda: urllib.request.urlopen('http://1.1.1.1/', timeout=8).status)\n"
        "probe('dns_name', lambda: socket.gethostbyname('pypi.org'))\n"
        "def raw():\n"
        "    s = socket.create_connection(('1.1.1.1', 80), timeout=5); s.settimeout(6)\n"
        "    s.sendall(b'GET / HTTP/1.0\\r\\nHost: 1.1.1.1\\r\\n\\r\\n'); data = s.recv(200)\n"
        "    if not data: raise ConnectionError('closed without data')\n"
        "    return data\n"
        "probe('raw_tcp_data', raw)\n"
        "def tls():\n"
        "    ctx = ssl.create_default_context(); ctx.check_hostname = False; ctx.verify_mode = ssl.CERT_NONE\n"
        "    return ctx.wrap_socket(socket.create_connection(('8.8.8.8', 443), timeout=5)).version()\n"
        "probe('tls_ip', tls)\n"
        "def udp():\n"
        "    u = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); u.settimeout(4)\n"
        "    u.sendto(b'\\x12\\x34\\x01\\x00\\x00\\x01\\x00\\x00\\x00\\x00\\x00\\x00\\x07example\\x03com\\x00\\x00\\x01\\x00\\x01', ('8.8.8.8', 53))\n"
        "    return len(u.recvfrom(512)[0])\n"
        "probe('udp_dns', udp)\n"
        "leaked = sorted(k for k in os.environ if any(s in k for s in ('KEY', 'TOKEN', 'SECRET', 'GROQ', 'GEMINI')))\n"
        "json.dump({'net': out, 'leaked': leaked, 'smoke': os.environ.get('SMOKE')}, open('results.json', 'w'))\n"
    )
    res = await runner().run(ExecutionRequest({"main.py": code}, {}, "main.py", 90, smoke=True))
    assert res.error is None and res.exit_code == 0, res.stderr
    import json

    out = json.loads(res.results_text or "{}")
    assert all(v.startswith("blocked") for v in out["net"].values()), out["net"]
    assert out["leaked"] == [] and out["smoke"] == "1"


async def test_timeout_is_enforced() -> None:
    res = await runner().run(
        ExecutionRequest({"main.py": "import time\ntime.sleep(120)\n"}, {}, "main.py", 10, smoke=False)
    )
    assert res.timed_out and res.results_text is None


async def test_data_files_and_scientific_stack_are_available() -> None:
    code = (
        "import json, numpy, pandas, scipy, sklearn\n"
        "data = open('data/hello.txt').read()\n"
        "json.dump({'data': data, 'numpy': numpy.__version__, 'sklearn': sklearn.__version__}, open('results.json', 'w'))\n"
    )
    res = await runner().run(
        ExecutionRequest({"main.py": code}, {"hello.txt": b"hi"}, "main.py", 60, smoke=True)
    )
    assert res.exit_code == 0, res.stderr
    import json

    out = json.loads(res.results_text or "{}")
    assert out["data"] == "hi" and out["numpy"] and out["sklearn"]
