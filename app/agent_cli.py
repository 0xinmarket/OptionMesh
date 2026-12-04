"""OptionMesh command-line reader. Only Python's standard library is needed."""
from __future__ import annotations

import argparse
import hmac
import http.client
import json
import os
from pathlib import Path
import re
import sys
from urllib.parse import urlencode

from app.core import agent_access as access
from app.core.capabilities import ContractDataState, DataState

MAX_BYTES = 64 * 1024 * 1024
COMMANDS = {
    "status": "Read engine health, source states and observation age.",
    "capabilities": "Discover commands, parameters, exit codes and data states offline.",
    "sources": "Read venue capabilities, availability and last observation times.",
    "catalog": "Page through the engine's listed instruments and source coverage.",
    "live-flow": "Read a cursor page of observed RAW option trades.",
    "option-chain": "Read a page of contract quotes for one underlying.",
    "volatility-index": "Read the consolidated volatility index and venue contributions.",
}
ERRORS = {
    2: ("invalid_arguments", "Invalid parameters. See command --help."),
    3: ("engine_unavailable", "Open OptionMesh Terminal for this Windows profile and wait for startup."),
    4: ("access_denied", "Select the running profile with OPTIONMESH_CLI_PROFILE or reopen OptionMesh Terminal."),
    5: ("engine_error", "The engine could not serve this market read."),
    6: ("invalid_response", "The engine response exceeded the size limit or did not match the read contract."),
    7: ("timeout", "The market read timed out. Retry after the engine has finished synchronizing."),
}


class ReadError(Exception):
    def __init__(self, code: int, *, http_status: int | None = None):
        self.code = code
        self.http_status = http_status


class Parser(argparse.ArgumentParser):
    def error(self, message):
        # argparse's default includes the original argv, which may contain a
        # credential entered by mistake. Only publish fixed error messages.
        raise ReadError(2)


def contract():
    parser = Parser(prog="optionmesh", description="Read public market data from the running local OptionMesh engine.",
                    allow_abbrev=False)
    subs = parser.add_subparsers(dest="command", required=True)
    commands = {}
    for name, description in COMMANDS.items():
        sub = subs.add_parser(name, help=description, description=description, allow_abbrev=False)
        params = {}
        commands[name] = {"description": description, "parameters": params}

        def option(flag, help_text, *, kind=str, default=None, choices=None, bounds=None, many=False, required=False):
            spec = {"type": {str: "string", int: "integer", float: "number"}[kind],
                    "description": help_text, "default": default, "required": required, "repeatable": many}
            if choices:
                spec["choices"] = choices
            if bounds:
                spec["minimum"], spec["maximum"] = bounds
                help_text += f" Range: {bounds[0]}..{bounds[1]}."
            if default is not None:
                help_text += f" Default: {default}."
            params[flag] = spec
            sub.add_argument(flag, type=kind, default=default, choices=choices, required=required,
                             help=help_text, action="append" if many else "store")

        if name in {"live-flow", "option-chain", "volatility-index"}:
            flow = name == "live-flow"
            option("--symbol", "Public option underlying." + (" ALL selects the market." if flow else ""),
                   default="ALL" if flow else None, required=not flow)
            option("--venue", "Select one RAW venue. Repeat to combine venues.", many=True)
            if not flow:
                option("--mode", "Market scope. Venue selection requires RAW.", default="AGGREGATED",
                       choices=["RAW", "AGGREGATED"])
        if name in {"catalog", "option-chain"}:
            option("--offset", "First row in this snapshot.", kind=int, default=0, bounds=(0, 2147483647))
            option("--limit", "Maximum output rows.", kind=int, default=50, bounds=(1, 1000))
        if name == "live-flow":
            option("--days", "Lookback in days.", kind=int, default=1, bounds=(1, 90))
            option("--limit", "Requested engine page size.", kind=int, default=300, bounds=(50, 20000))
            option("--cursor", "Opaque next_cursor from the preceding response.")
        if name == "volatility-index":
            option("--target-days", "Index target tenor in days.", kind=float, default=30.0, bounds=(7, 90))
    return parser, commands


def request_options(args, commands):
    values = {k: v for k, v in vars(args).items() if k != "command" and v is not None}
    for flag, spec in commands[args.command]["parameters"].items():
        value = values.get(flag[2:].replace("-", "_"))
        if value is not None and "minimum" in spec and not (spec["minimum"] <= value <= spec["maximum"]):
            raise ReadError(2)
    if "symbol" in values:
        if not re.fullmatch(r"[a-zA-Z0-9_-]{1,24}", values["symbol"]):
            raise ReadError(2)
        values["symbol"] = values["symbol"].upper()
    if "venue" in values:
        venues = values.pop("venue")
        if (values.get("mode") == "AGGREGATED" or len(venues) > 32
                or any(not re.fullmatch(r"[a-zA-Z0-9_-]{1,40}", venue) for venue in venues)):
            raise ReadError(2)
        values["venues"] = list(dict.fromkeys(venue.lower() for venue in venues))
    if "cursor" in values and not re.fullmatch(r"[A-Za-z0-9_=-]{1,2048}", values["cursor"]):
        raise ReadError(2)
    return values


def profile_root():
    profile = os.environ.get("OPTIONMESH_CLI_PROFILE")
    if os.name != "nt" or not (profile or os.environ.get("APPDATA")):
        raise ReadError(3)
    if profile:
        return Path(profile)
    roaming = Path(os.environ["APPDATA"])
    # Electron can derive userData from its packaged product or package name.
    # Only examine our own two discovery records, never scan other profiles.
    roots = [roaming / name for name in ("OptionMesh Terminal", "optionmesh-desktop")]
    matches = [root for root in roots if (root / "config" / access.DESCRIPTOR).is_file()]
    if len(matches) > 1:
        raise ReadError(4)
    if not matches:
        raise ReadError(3)
    return matches[0]


def read_engine(target):
    try:
        port, key = access.discover(profile_root())
    except FileNotFoundError:
        raise ReadError(3) from None
    except (OSError, ValueError, TypeError):
        raise ReadError(4) from None

    signed = access.proof(key, target.encode("ascii"))
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=60)
    try:
        conn.request("GET", target, headers={access.HEADER: signed, "Accept": "application/json"})
        response = conn.getresponse()
        if response.status in (401, 403):
            raise ReadError(4, http_status=response.status)
        confirmation = response.getheader(access.RECEIPT, "")
        if not confirmation.isascii() or not hmac.compare_digest(confirmation, access.receipt(key, signed)):
            raise ReadError(4)
        if response.status != 200:
            raise ReadError(2 if response.status in (400, 422) else 5, http_status=response.status)
        if response.getheader("Content-Type", "").split(";")[0] != "application/json":
            raise ReadError(6)
        body = response.read(MAX_BYTES + 1)
        if len(body) > MAX_BYTES:
            raise ReadError(6)
        payload = json.loads(body)
        if not isinstance(payload, dict):
            raise ReadError(6)
        return payload
    except TimeoutError:
        raise ReadError(7) from None
    except (OSError, http.client.HTTPException):
        raise ReadError(3) from None
    except (ValueError, UnicodeError, RecursionError):
        raise ReadError(6) from None
    finally:
        conn.close()


def page(payload, field, offset, limit):
    rows = payload.get(field)
    if not isinstance(rows, list):
        raise ReadError(6)
    selected = rows[offset:offset + limit]
    columns = payload.get("record_columns")
    if columns is not None and field == "records":
        if not isinstance(columns, list) or not all(isinstance(c, str) for c in columns):
            raise ReadError(6)
        try:
            selected = [dict(zip(columns, row, strict=True)) if isinstance(row, list) else row for row in selected]
        except ValueError:
            raise ReadError(6) from None
        payload.pop("record_columns")
    if any(not isinstance(row, dict) for row in selected):
        raise ReadError(6)
    payload[field] = selected
    end = offset + len(selected)
    payload["page"] = {"offset": offset, "limit": limit, "total_rows": len(rows),
                       "returned_rows": len(selected), "next_offset": end if end < len(rows) else None}
    return payload


def execute(command, values, commands):
    if command == "capabilities":
        return {"commands": commands,
                "data_states": [s.value for s in DataState],
                "contract_states": [s.value for s in ContractDataState],
                "modes": ["RAW", "AGGREGATED"],
                "exit_codes": {"0": "ok", **{str(k): v[0] for k, v in ERRORS.items()}}}
    query = values.copy()
    if command in {"option-chain", "catalog"}:
        offset, limit = query.pop("offset"), query.pop("limit")
    if command == "option-chain":
        query["view"] = "quotes"
    if command == "volatility-index":
        query.update(history_scope="recorded", history_days=1)
    target = access.ROUTES[command]
    if query:
        target += "?" + urlencode(query, doseq=True)
    data = read_engine(target)
    if command in {"option-chain", "catalog"}:
        return page(data, "records" if command == "option-chain" else "instruments", offset, limit)
    return data


def main(argv=None):
    parser, commands = contract()
    command, values = None, {}
    envelope = {"schema_version": 1, "ok": False, "command": None, "request": {}, "data": None, "error": None}
    try:
        args = parser.parse_args(argv)
        command = args.command
        values = request_options(args, commands)
        data = execute(command, values, commands)
        envelope.update(ok=True, data=data)
        code = 0
    except ReadError as exc:
        code = exc.code
        kind, message = ERRORS[code]
        envelope["error"] = {"code": kind, "message": message, "http_status": exc.http_status}
    envelope.update(command=command, request=values)
    try:
        print(json.dumps(envelope, separators=(",", ":"), allow_nan=False))
    except (ValueError, RecursionError):
        code = 6
        envelope.update(ok=False, data=None, error={"code": ERRORS[6][0], "message": ERRORS[6][1], "http_status": None})
        print(json.dumps(envelope, separators=(",", ":")))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
