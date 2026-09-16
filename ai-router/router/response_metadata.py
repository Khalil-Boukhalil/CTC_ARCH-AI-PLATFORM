import json


def add_model_metadata(body: bytes, display_name: str | None) -> bytes:
    """Set the OpenAI-compatible response model without touching message content."""
    if not display_name:
        return body
    try:
        payload = json.loads(body)
    except (UnicodeDecodeError, json.JSONDecodeError):
        return body
    if not isinstance(payload, dict) or payload.get("error"):
        return body
    payload["model"] = display_name
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def _annotate_sse_event(event: bytes, display_name: str | None) -> bytes:
    if not display_name:
        return event
    try:
        text = event.decode("utf-8")
    except UnicodeDecodeError:
        return event

    lines = text.splitlines(keepends=True)
    for index, line in enumerate(lines):
        stripped = line.rstrip("\r\n")
        line_ending = line[len(stripped) :]
        if not stripped.startswith("data:"):
            continue
        raw_data = stripped[5:].strip()
        if raw_data == "[DONE]":
            continue
        try:
            payload = json.loads(raw_data)
        except json.JSONDecodeError:
            continue
        if not isinstance(payload, dict) or payload.get("error"):
            continue
        payload["model"] = display_name
        lines[index] = (
            "data: "
            + json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
            + line_ending
        )
    return "".join(lines).encode("utf-8")


async def add_model_metadata_to_sse(chunks, display_name: str | None):
    """Annotate complete SSE events while preserving chunked streaming semantics."""
    buffer = b""
    async for chunk in chunks:
        buffer += chunk
        while True:
            separators = [
                (position, separator)
                for separator in (b"\r\n\r\n", b"\n\n")
                if (position := buffer.find(separator)) >= 0
            ]
            if not separators:
                break
            position, separator = min(separators, key=lambda item: item[0])
            event_end = position + len(separator)
            event = buffer[:position]
            buffer = buffer[event_end:]
            yield _annotate_sse_event(event, display_name) + separator
    if buffer:
        yield _annotate_sse_event(buffer, display_name)
