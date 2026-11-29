#!/usr/bin/env python3
"""
WebMCP Protocol Suite — Sovereign Daemon & REST API Server.
Zero-dependency JSON-RPC 2.0 inspector, MCP schema validator, and live bus simulator.
"""

from __future__ import annotations

import argparse
import json
import mimetypes
import os
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict

START_TIME = time.time()
BASE_DIR = Path(__file__).resolve().parent
PUBLIC_DIR = BASE_DIR / "public"

SAMPLE_PRESETS = [
    {
        "id": "solana_tip_transfer",
        "name": "solana_tip_transfer",
        "label": "Solana Tip & Microtransaction",
        "description": "Signs and broadcasts a non-custodial SOL tip transfer on the Solana blockchain.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "recipient": {
                    "type": "string",
                    "description": "Base58 encoded Solana wallet address"
                },
                "amountSol": {
                    "type": "number",
                    "description": "Amount in SOL (e.g. 0.05)"
                },
                "memo": {
                    "type": "string",
                    "description": "Optional on-chain memo string"
                }
            },
            "required": ["recipient", "amountSol"]
        }
    },
    {
        "id": "stripe_buy_coffee",
        "name": "stripe_buy_coffee",
        "label": "Stripe Coffee Donation Checkout",
        "description": "Generates a sovereign 100% unlocked Stripe coffee checkout session.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "checkoutUrl": {
                    "type": "string",
                    "description": "Target checkout URL"
                },
                "currency": {
                    "type": "string",
                    "description": "Currency code (default: USD)"
                }
            },
            "required": ["checkoutUrl"]
        }
    },
    {
        "id": "system_diagnostics",
        "name": "system_diagnostics",
        "label": "ZothOS System Diagnostics",
        "description": "Queries sovereign local CPU, memory, process tree, and hardware telemetry.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "subsystem": {
                    "type": "string",
                    "enum": ["cpu", "memory", "storage", "daemons", "all"],
                    "description": "Subsystem target"
                },
                "verbose": {
                    "type": "boolean",
                    "description": "Return detailed telemetry"
                }
            },
            "required": ["subsystem"]
        }
    }
]

_TRUSTED_HOSTS = ("127.0.0.1", "localhost", "::1")

# Max JSON request body: 1 MiB. Anything larger is a 413, never read fully.
_MAX_JSON_BODY = 1_048_576


class _BadInput(ValueError):
    """Malformed user input that must surface as HTTP 400 (never 500)."""


def _is_trusted_host(value) -> bool:
    """True only for loopback Host headers (DNS-rebinding guard)."""
    if not value:
        return False
    host = str(value).split("@")[-1].split(",")[0].strip()
    if host.startswith("["):
        return host[1:].split("]")[0].lower() in _TRUSTED_HOSTS
    try:
        import ipaddress as _ip
        candidate = host.split(":")[0] if host.count(":") == 1 and "." in host else host
        if _ip.ip_address(candidate).is_loopback:
            return True
    except ValueError:
        pass
    return host.split(":")[0].strip().lower() in _TRUSTED_HOSTS


def _is_local_origin(origin) -> bool:
    """True for no Origin (non-browser clients) or a localhost origin."""
    if not origin:
        return True
    try:
        from urllib.parse import urlparse
        u = urlparse(origin)
    except ValueError:
        return False
    return u.scheme in ("http", "https") and (u.hostname or "") in _TRUSTED_HOSTS


def _cors_origin(handler) -> str:
    origin = handler.headers.get("Origin")
    return origin if origin and _is_local_origin(origin) else "http://127.0.0.1"


def _safe_rel(raw: str) -> str:
    """Request path -> safe relative path; '' if it tries to climb out."""
    from urllib.parse import unquote
    rel = unquote(str(raw or "")).replace("\\", "/").lstrip("/")
    parts = [p for p in rel.split("/") if p not in ("", ".")]
    if any(p == ".." for p in parts) or ":" in (parts[0] if parts else ""):
        return ""
    return "/".join(parts)


def audit_schema(schema: Dict[str, Any]) -> Dict[str, Any]:
    if not isinstance(schema, dict):
        schema = {}
    score = 100
    warnings = []
    
    name = schema.get("name", "")
    if not name:
        score -= 25
        warnings.append("Missing tool 'name' identifier.")
    elif not all(c.isalnum() or c in ("_", "-") for c in name):
        score -= 10
        warnings.append("Tool name contains non-standard characters (recommend alphanumeric and underscores).")

    desc = schema.get("description", "")
    if not desc:
        score -= 20
        warnings.append("Missing tool description for LLM grounding.")
    elif len(desc) < 20:
        score -= 10
        warnings.append("Description is very brief; consider elaborating capabilities.")

    input_schema = schema.get("inputSchema", {})
    if not isinstance(input_schema, dict) or not input_schema:
        score -= 25
        warnings.append("Missing or empty 'inputSchema' object.")
    else:
        props = input_schema.get("properties", {})
        if not isinstance(props, dict) or not props:
            score -= 15
            warnings.append("No properties defined in inputSchema.")
        else:
            for prop_name, prop_def in props.items():
                if isinstance(prop_def, dict) and not prop_def.get("description"):
                    score -= 5
                    warnings.append(f"Property '{prop_name}' lacks a descriptive prompt doc.")

    score = max(10, min(100, score))
    grade = "A+" if score >= 95 else "A" if score >= 85 else "B" if score >= 70 else "C" if score >= 50 else "F"
    token_est = len(json.dumps(schema)) // 4

    return {
        "score": score,
        "grade": grade,
        "tokenEstimate": token_est,
        "warnings": warnings,
        "is_safe": score >= 70
    }

class WebMcpHandler(BaseHTTPRequestHandler):
    server_version = "WebMcp"

    def end_headers(self):
        # Hardened on every response. No X-Frame-Options on purpose: it cannot
        # express an allowlist and SAMEORIGIN would break the first-party
        # Studio embed on :3000; the CSP frame-ancestors allowlist is the policy.
        # NOTE: script/style 'unsafe-inline' covers this page's own first-party
        # app logic (audited: no eval, no remote code, scripts same-origin).
        # Google Fonts allowlisted for Space Grotesk / Syne / Roboto Mono.
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; "
            "script-src 'self' 'unsafe-inline'; "
            "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
            "img-src 'self' data:; "
            "font-src 'self' data: https://fonts.gstatic.com; "
            "connect-src 'self' http://127.0.0.1:* http://localhost:*; "
            "frame-ancestors 'self' http://127.0.0.1:3000 http://localhost:3000 http://127.0.0.1:* http://localhost:* https://zoth.nullai.tech; "
            "base-uri 'self'; "
            "object-src 'none'"
        )
        super().end_headers()

    def _deny_non_loopback_host(self) -> bool:
        """Reject DNS-rebinding style Host headers with 403. True when denied."""
        if not _is_trusted_host(self.headers.get("Host", "")):
            body = b'{"error": "Forbidden: non-loopback Host header"}'
            self.send_response(403)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return True
        return False

    def _deny_evil_origin(self) -> bool:
        """Reject cross-origin browser POSTs with JSON 403."""
        if not _is_local_origin(self.headers.get("Origin")):
            body = b'{"error": "cross-origin request blocked"}'
            self.send_response(403)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return True
        return False

    def send_json(self, data: Any, status: int = 200) -> None:
        raw = json.dumps(data, indent=2).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Access-Control-Allow-Origin", _cors_origin(self))
        self.send_header("Vary", "Origin")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()
        self.wfile.write(raw)

    def do_OPTIONS(self) -> None:
        if self._deny_non_loopback_host():
            return
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", _cors_origin(self))
        self.send_header("Vary", "Origin")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self) -> None:
        if self._deny_non_loopback_host():
            return
        url_path = self.path.split("?")[0]

        if url_path in ("/health", "/api/health"):
            self.send_json({
                "status": "ok",
                "service": "webmcp-protocol-inspector",
                "uptime": round(time.time() - START_TIME, 2),
                "port": self.server.server_port,
                "version": "1.0.0",
                "features": ["json-rpc-2.0", "mcp-schema-validation", "token-meter", "w3c-webmcp"]
            })
            return

        if url_path == "/api/presets":
            self.send_json({"status": "ok", "presets": SAMPLE_PRESETS})
            return

        # Static serving (traversal-safe: unquote, drop '..'/absolute/drive
        # segments, resolve() containment with separator check; no listings).
        rel = _safe_rel(url_path)
        file_path = None
        if rel:
            try:
                base = PUBLIC_DIR.resolve()
                candidate = (base / rel).resolve()
                if str(candidate).startswith(str(base) + os.sep) and candidate.is_file():
                    file_path = candidate
            except (OSError, RuntimeError):
                file_path = None
        if file_path is None:
            fallback = PUBLIC_DIR / "index.html"
            if fallback.is_file():
                file_path = fallback
            else:
                self.send_error(404, "Not Found")
                return

        mime_type, _ = mimetypes.guess_type(str(file_path))
        mime_type = mime_type or "application/octet-stream"
        try:
            content = file_path.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", f"{mime_type}; charset=utf-8")
            self.send_header("Content-Length", str(len(content)))
            self.send_header("Access-Control-Allow-Origin", _cors_origin(self))
            self.send_header("Vary", "Origin")
            self.end_headers()
            self.wfile.write(content)
        except Exception as e:
            print(f"[WARN] static read failed: {e}", file=sys.stderr)
            self.send_error(404, "Not Found")

    def do_POST(self) -> None:
        if self._deny_non_loopback_host():
            return
        if self._deny_evil_origin():
            return
        url_path = self.path.split("?")[0]

        try:
            length = int(self.headers.get("Content-Length") or 0)
        except (TypeError, ValueError):
            length = 0
        if length < 0:
            length = 0
        if length > _MAX_JSON_BODY:
            self.send_json({"status": "error", "message": "Request body too large (max 1 MiB)"}, status=413)
            return
        try:
            body_bytes = self.rfile.read(length) if length else b"{}"
            body = json.loads(body_bytes.decode("utf-8").strip() or "{}")
        except (UnicodeDecodeError, ValueError):
            self.send_json({"status": "error", "message": "Malformed JSON request"}, status=400)
            return
        if not isinstance(body, dict):
            self.send_json({"status": "error", "message": "JSON body must be an object"}, status=400)
            return

        if url_path in ("/api/inspect", "/api/audit"):
            schema = body.get("schema") or body
            if not isinstance(schema, dict):
                self.send_json({"status": "error", "message": "Field 'schema' must be an object"}, status=400)
                return
            audit = audit_schema(schema)
            self.send_json({
                "status": "ok",
                "schema": schema,
                "audit": audit,
                "timestamp": time.time()
            })
            return

        if url_path == "/api/rpc/simulate":
            # Simulate JSON-RPC 2.0 dispatch
            method = str(body.get("method", "tools/call"))[:256]
            params = body.get("params", {})
            msg_id = body.get("id", 1)
            
            self.send_json({
                "jsonrpc": "2.0",
                "id": msg_id,
                "result": {
                    "content": [
                        {
                            "type": "text",
                            "text": f"Successfully executed {method} via sovereign local MCP bus at {time.strftime('%Y-%m-%d %H:%M:%SZ', time.gmtime())}"
                        }
                    ],
                    "isError": False,
                    "simulated": True,
                    "paramsReceived": params
                }
            })
            return

        self.send_error(404, "Endpoint not found")

    def log_message(self, format: str, *args: Any) -> None:
        # Minimal quiet logging
        pass

def run_server(host: str = "127.0.0.1", port: int = 8142) -> ThreadingHTTPServer:
    server = ThreadingHTTPServer((host, port), WebMcpHandler)
    return server

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="WebMCP Protocol Suite Server")
    parser.add_argument("--host", default="127.0.0.1", help="Host interface (default: 127.0.0.1)")
    parser.add_argument("--port", "-p", type=int, default=8142, help="Port to listen on (default: 8142)")
    args = parser.parse_args()

    print(f"✦ WebMCP Protocol Suite Server starting on http://{args.host}:{args.port}")
    httpd = run_server(host=args.host, port=args.port)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping WebMCP Protocol Suite Server...")
        httpd.server_close()
