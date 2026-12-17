"""Local OpenAI `/v1/decisions` & `/v1/systemone` multimodal protocol bridge.

Allows third-party Skydive / OpenAI Decisions / Open Skydive clients to connect
directly to an APUS-Reflex server via `rdive bridge`.
"""

from __future__ import annotations

import json
import math
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import urlsplit

from .reflex import ReflexClient, ReflexError


class BridgeError(ValueError):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


MAX_BODY_BYTES = 24 * 1024 * 1024


def _extract_image_url(part: dict[str, Any]) -> str | None:
    raw = part.get("image_url")
    if isinstance(raw, str) and raw.strip():
        return raw.strip()
    if isinstance(raw, dict):
        nested = raw.get("url")
        if isinstance(nested, str) and nested.strip():
            return nested.strip()
    return None


def _parse_decision_input(raw_input: Any) -> tuple[Any, list[str]]:
    if isinstance(raw_input, str):
        return raw_input, []
    if not isinstance(raw_input, list):
        raise BridgeError("`input` must be a string or an array of messages", 400)

    texts: list[str] = []
    jsons: list[Any] = []
    images: list[str] = []

    for item in raw_input:
        if isinstance(item, str):
            texts.append(item)
            continue
        if not isinstance(item, dict):
            raise BridgeError("Each input entry must be an object or string", 400)
        content = item.get("content")
        if isinstance(content, str):
            texts.append(content)
            continue
        if not isinstance(content, list):
            raise BridgeError("Input message content must be a string or list of parts", 400)
        for part in content:
            if not isinstance(part, dict):
                raise BridgeError("Input content part must be an object", 400)
            ptype = part.get("type")
            if ptype in ("input_text", "text"):
                if part.get("text") is not None:
                    texts.append(str(part["text"]))
            elif ptype == "input_json":
                if "data" in part:
                    jsons.append(part["data"])
            elif ptype in ("input_image", "image_url"):
                url = _extract_image_url(part)
                if not url:
                    raise BridgeError("Missing image_url in input_image part", 400)
                images.append(url)
            else:
                raise BridgeError(f"Unsupported input content part type: {ptype!r}", 400)

    joined = "\n".join(t for t in texts if t)
    if jsons and joined:
        state: Any = {"text": joined, "context": jsons[0] if len(jsons) == 1 else jsons}
    elif jsons:
        state = jsons[0] if len(jsons) == 1 else jsons
    else:
        state = joined
    return state, images


def decisions_to_systemone(
    payload: dict[str, Any], *, upstream_model: str
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    if not isinstance(payload, dict) or "input" not in payload or "questions" not in payload:
        raise BridgeError("Request requires `input` and `questions`", 400)
    raw_questions = payload["questions"]
    if not isinstance(raw_questions, list) or not raw_questions:
        raise BridgeError("`questions` must be a non-empty array", 400)

    state, images = _parse_decision_input(payload["input"])
    sys_questions: dict[str, dict[str, Any]] = {}
    meta: list[dict[str, Any]] = []

    for idx, q in enumerate(raw_questions):
        if not isinstance(q, dict):
            raise BridgeError("Each question must be an object", 400)
        qtype = q.get("type")
        qname = q.get("name")
        qid = qname if isinstance(qname, str) and qname else f"q_{idx}"
        if qid in sys_questions or any(m["qid"] == qid for m in meta):
            qid = f"{qid}__{idx}"
        instructions = str(q.get("instructions") or "")

        if qtype == "predicate":
            sys_questions[qid] = {"type": "noul", "instructions": instructions}
            meta.append({"qid": qid, "name": qname, "type": "predicate"})
        elif qtype == "choice":
            choices = q.get("choices")
            if not isinstance(choices, list) or len(choices) < 2:
                raise BridgeError(f"Choice question {qid!r} needs at least 2 choices", 400)
            criteria: dict[str, str | None] = {}
            value_map: dict[str, Any] = {}
            order: list[str] = []
            for opt in choices:
                if isinstance(opt, dict):
                    if "value" not in opt:
                        raise BridgeError(f"Choice option in {qid!r} missing `value`", 400)
                    raw_val = opt["value"]
                    desc = opt.get("description")
                    desc_str = None if desc is None or desc == "" else str(desc)
                else:
                    raw_val = opt
                    desc_str = None
                key = str(raw_val)
                if key in criteria:
                    raise BridgeError(f"Duplicate choice value {key!r} in {qid!r}", 400)
                criteria[key] = desc_str
                value_map[key] = raw_val
                order.append(key)
            sys_questions[qid] = {
                "type": "choice",
                "instructions": instructions,
                "criteria": criteria,
            }
            meta.append(
                {
                    "qid": qid,
                    "name": qname,
                    "type": "choice",
                    "value_map": value_map,
                    "order": order,
                }
            )
        elif qtype == "score":
            levels = q.get("levels")
            if not isinstance(levels, list) or not 2 <= len(levels) <= 10:
                raise BridgeError(f"Score question {qid!r} requires 2 to 10 levels", 400)
            labels: list[str] = []
            criteria_list: list[str] = []
            for i, lv in enumerate(levels):
                if isinstance(lv, dict):
                    label = str(lv.get("label", i))
                    desc = str(lv.get("description") or "").strip()
                    criteria_list.append(f"{label}: {desc}" if desc else label)
                else:
                    label = str(lv)
                    criteria_list.append(label)
                labels.append(label)
            sys_questions[qid] = {
                "type": "score",
                "instructions": instructions,
                "criteria": criteria_list,
            }
            meta.append({"qid": qid, "name": qname, "type": "score", "labels": labels})
        elif qtype == "bbox":
            meta.append({"qid": qid, "name": qname, "type": "bbox", "skipped": True})
        else:
            raise BridgeError(f"Unsupported question type: {qtype!r}", 400)

    if not sys_questions:
        raise BridgeError(
            "APUS-Reflex grounds discrete candidate controls via `choice` rather than raw `bbox`",
            501,
        )

    body: dict[str, Any] = {
        "model": upstream_model,
        "state": state,
        "questions": sys_questions,
    }
    if images:
        body["images"] = images
    if payload.get("cache_salt"):
        body["cache_salt"] = payload["cache_salt"]
    return body, meta


def _finite(val: Any, label: str) -> float:
    if isinstance(val, bool) or not isinstance(val, (int, float)) or not math.isfinite(val):
        raise ReflexError(f"Non-finite {label}")
    return float(val)


def systemone_to_decisions(
    reply: dict[str, Any], meta: list[dict[str, Any]], *, fallback_model: str
) -> dict[str, Any]:
    raw_answers = reply.get("answers")
    if not isinstance(raw_answers, dict):
        raise ReflexError("Upstream reply missing `answers`")
    answers: list[dict[str, Any]] = []
    for item in meta:
        qid = item["qid"]
        name = item["name"]
        qtype = item["type"]
        if item.get("skipped") and qtype == "bbox":
            answers.append({"type": "bbox", "name": name, "bbox": None, "point": None, "confidence": 0.0})
            continue
        row = raw_answers.get(qid)
        if not isinstance(row, dict):
            raise ReflexError(f"Missing answer for {qid!r}")
        if qtype == "predicate":
            answers.append(
                {"type": "predicate", "name": name, "probability": _finite(row.get("noul"), "noul")}
            )
        elif qtype == "choice":
            raw_choice = str(row.get("choice", ""))
            vmap = item["value_map"]
            if raw_choice not in vmap:
                raise ReflexError(f"Invalid choice {raw_choice!r}")
            probs_dict = row.get("probabilities") or {}
            plist = [
                {"value": vmap[k], "probability": _finite(probs_dict.get(k), f"prob[{k}]")}
                for k in item["order"]
            ]
            conf = row.get("confidence")
            answers.append(
                {
                    "type": "choice",
                    "name": name,
                    "choice": vmap[raw_choice],
                    "probabilities": plist,
                    "confidence": _finite(conf, "confidence")
                    if conf is not None
                    else max(p["probability"] for p in plist),
                }
            )
        elif qtype == "score":
            score_val = _finite(row.get("score"), "score")
            probs_dict = row.get("probabilities") or {}
            plist = [
                {
                    "value": i,
                    "label": lbl,
                    "probability": _finite(probs_dict.get(str(i)), f"score[{i}]"),
                }
                for i, lbl in enumerate(item["labels"])
            ]
            conf = row.get("confidence")
            answers.append(
                {
                    "type": "score",
                    "name": name,
                    "score": score_val,
                    "probabilities": plist,
                    "confidence": _finite(conf, "confidence")
                    if conf is not None
                    else max(p["probability"] for p in plist),
                }
            )
    usage = reply.get("usage") if isinstance(reply.get("usage"), dict) else {}
    in_tok = int(usage.get("input_tokens") or 0)
    out_tok = int(usage.get("output_tokens") or 0)
    return {
        "model": reply.get("model") or fallback_model,
        "answers": answers,
        "usage": {
            "input_tokens": in_tok,
            "output_tokens": out_tok,
            "total_tokens": in_tok + out_tok,
        },
    }


def serve_bridge(
    client: ReflexClient,
    *,
    host: str = "127.0.0.1",
    port: int = 8787,
    quiet: bool = False,
) -> ThreadingHTTPServer:
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt: str, *args: Any) -> None:
            if not quiet:
                super().log_message(fmt, *args)

        def _send(self, status: int, body: dict[str, Any]) -> None:
            raw = json.dumps(body, ensure_ascii=False, allow_nan=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def _read_json(self) -> dict[str, Any]:
            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                raise BridgeError("Invalid Content-Length", 400) from None
            if not 1 <= length <= MAX_BODY_BYTES:
                raise BridgeError("Request body empty or too large", 413 if length > MAX_BODY_BYTES else 400)
            try:
                data = json.loads(self.rfile.read(length))
            except ValueError:
                raise BridgeError("Invalid JSON body", 400) from None
            if not isinstance(data, dict):
                raise BridgeError("Request body must be a JSON object", 400)
            return data

        def do_GET(self) -> None:
            path = urlsplit(self.path).path.rstrip("/")
            if path in ("/health", "/v1/health"):
                ok, models, ms = client.health()
                if ok:
                    self._send(
                        200, {"status": "ok", "model": client.model, "models": models, "ms": round(ms, 1)}
                    )
                else:
                    self._send(502, {"status": "unreachable"})
            elif path == "/v1/models":
                try:
                    data, _ = client._request_json("GET", "/v1/models")
                    self._send(200, data)
                except ReflexError as exc:
                    self._send(502, {"error": {"message": str(exc)}})
            else:
                self._send(404, {"error": {"message": "Not found"}})

        def do_POST(self) -> None:
            path = urlsplit(self.path).path.rstrip("/")
            t0 = time.perf_counter()
            try:
                payload = self._read_json()
                if path == "/v1/decisions":
                    sys_body, meta = decisions_to_systemone(payload, upstream_model=client.model)
                    try:
                        reply, _ = client._request_json("POST", "/v1/systemone", sys_body)
                    except ReflexError as exc:
                        if "cache_salt" in sys_body and "HTTP 422" in str(exc):
                            sys_body = {k: v for k, v in sys_body.items() if k != "cache_salt"}
                            reply, _ = client._request_json("POST", "/v1/systemone", sys_body)
                        else:
                            raise
                    self._send(200, systemone_to_decisions(reply, meta, fallback_model=client.model))
                elif path == "/v1/systemone":
                    sys_body = {
                        "model": client.model,
                        "state": payload["state"],
                        "questions": payload["questions"],
                    }
                    for k in ("images", "videos", "audio", "instructions", "cache_salt", "joint"):
                        if k in payload and payload[k] is not None:
                            sys_body[k] = payload[k]
                    try:
                        reply, _ = client._request_json("POST", "/v1/systemone", sys_body)
                    except ReflexError as exc:
                        if "cache_salt" in sys_body and "HTTP 422" in str(exc):
                            sys_body = {k: v for k, v in sys_body.items() if k != "cache_salt"}
                            reply, _ = client._request_json("POST", "/v1/systemone", sys_body)
                        else:
                            raise
                    self._send(200, reply)
                else:
                    self._send(404, {"error": {"message": "Not found"}})
                    return
                if not quiet:
                    print(
                        f"[rdive bridge] {path} 200 ({(time.perf_counter() - t0) * 1000:.1f} ms)", flush=True
                    )
            except BridgeError as exc:
                self._send(exc.status, {"error": {"message": str(exc)}})
            except (KeyError, ReflexError) as exc:
                self._send(502, {"error": {"message": str(exc)}})

    server = ThreadingHTTPServer((host, port), Handler)
    server.daemon_threads = True
    return server
