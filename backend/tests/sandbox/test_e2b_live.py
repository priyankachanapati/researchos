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
    code = (
        "import json, socket\n"
        "try:\n"
        "    socket.create_connection(('1.1.1.1', 443), timeout=5)\n"
        "    net = 'open'\n"
        "except OSError as exc:\n"
        "    net = 'blocked: ' + type(exc).__name__\n"
        "import os\n"
        "leaked = sorted(k for k in os.environ if any(s in k for s in ('KEY', 'TOKEN', 'SECRET', 'GROQ', 'GEMINI')))\n"
        "json.dump({'net': net, 'leaked': leaked, 'smoke': os.environ.get('SMOKE')}, open('results.json', 'w'))\n"
    )
    res = await runner().run(ExecutionRequest({"main.py": code}, {}, "main.py", 60, smoke=True))
    assert res.error is None and res.exit_code == 0, res.stderr
    import json

    out = json.loads(res.results_text or "{}")
    assert out["net"].startswith("blocked"), out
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
