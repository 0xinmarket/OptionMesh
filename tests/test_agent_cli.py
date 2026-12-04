import json
import secrets

import pytest

from app import agent_cli
from app.core import agent_access


def test_read_proof_is_bound_to_engine_method_route_and_query(monkeypatch):
    key = secrets.token_bytes(32)
    path = agent_access.ROUTES["option-chain"]
    target = (path + "?symbol=ETH&view=quotes").encode()
    signed = agent_access.proof(key, target)

    def verify(key=key, method="GET", route=path, raw=target, signature=signed):
        return agent_access.authorize(key, method, route, raw, signature)

    assert verify() == agent_access.receipt(key, signed)
    assert verify(key=secrets.token_bytes(32)) is None
    assert verify(method="POST") is None
    assert verify(raw=target.replace(b"ETH", b"BTC")) is None
    for route in ["/api/desktop/health", "/api/desktop/shutdown", "/api/v1/health"]:
        assert verify(route=route, raw=route.encode(), signature=agent_access.proof(key, route.encode())) is None
    for query in ["view=FULL", "view=quotes&history_from=2025-01-01", "view=quotes&view=FULL"]:
        raw = (path + "?" + query).encode()
        assert verify(raw=raw, signature=agent_access.proof(key, raw)) is None
    monkeypatch.setattr(agent_access.time, "time", lambda: int(signed.split(".")[0]) + 31)
    assert verify() is None


def test_chain_transport_preserves_omitted_fields_null_and_zero():
    payload = {"meta": {"complete": False}, "records": [[0, None], [None, 0]],
               "record_columns": ["bid", "ask"]}
    result = agent_cli.page(payload, "records", 0, 1)
    assert result["records"] == [{"bid": 0, "ask": None}]
    assert "mark" not in result["records"][0]
    assert result["meta"] == {"complete": False}
    assert result["page"]["next_offset"] == 1
    with pytest.raises(agent_cli.ReadError) as error:
        agent_cli.page({"record_columns": ["bid"], "records": [[]]}, "records", 0, 1)
    assert error.value.code == 6


@pytest.mark.parametrize("args", [
    ["status", "--secret", "private-argument"], ["orders"], ["notes"],
    ["live-flow", "--limit", "0"], ["option-chain", "--symbol", "BTC", "--venue", "deribit"],
    ["volatility-index", "--symbol", "BTC", "--target-days", "nan"],
])
def test_argument_errors_are_structured_and_do_not_echo_input(args, capsys):
    assert agent_cli.main(args) == 2
    stdout, stderr = capsys.readouterr()
    assert "private-argument" not in stdout and not stderr
    result = json.loads(stdout)
    assert result["data"] is None and result["error"]["code"] == "invalid_arguments"


def test_discovery_never_connects_to_an_engine(monkeypatch, capsys):
    monkeypatch.setattr(agent_cli, "read_engine", lambda _: pytest.fail("unexpected engine access"))
    assert agent_cli.main(["capabilities"]) == 0
    data = json.loads(capsys.readouterr().out)["data"]
    assert set(data["commands"]) == set(agent_access.ROUTES) | {"capabilities"}
    assert data["commands"]["live-flow"]["parameters"]["--days"]["maximum"] == 90
