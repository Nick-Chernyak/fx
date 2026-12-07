"""Use the installed Claude Code CLI as a model for the fx tool loop."""

import json
import os
import re
import shutil
import signal
import subprocess
import tempfile
import threading
import time
import uuid
from pathlib import Path


INPUT_LIMIT = 32 * 1024 * 1024
OUTPUT_LIMIT = 16 * 1024 * 1024
TIME_LIMIT = 600


class ClaudeError(Exception):
    def __init__(self, status_code, public_message):
        super().__init__(public_message)
        self.status_code = status_code
        self.public_message = public_message


def _json(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def _bad_request():
    return ClaudeError(400, "Unsupported message, tool, or model in the fx request.")


def _bad_reply():
    return ClaudeError(502, "Claude Code returned an incomplete or invalid response.")


def _reject_json_constant(value):
    raise ValueError("Non-standard JSON constant.")


def _messages(messages):
    if not isinstance(messages, list) or not messages:
        raise _bad_request()
    system = []
    transcript = []
    images = []
    for msg in messages:
        if not isinstance(msg, dict):
            raise _bad_request()
        role = msg.get("role")
        content = msg.get("content")
        if role in ("system", "developer"):
            if isinstance(content, list):
                if not all(isinstance(p, dict) and p.get("type") == "text"
                           and isinstance(p.get("text"), str) for p in content):
                    raise _bad_request()
                content = "\n".join(p["text"] for p in content)
            if not isinstance(content, str):
                raise _bad_request()
            system.append(content)
            continue
        if role not in ("assistant", "user", "tool"):
            raise _bad_request()
        if isinstance(content, list):
            parts = []
            for part in content:
                if not isinstance(part, dict):
                    raise _bad_request()
                if part.get("type") == "text" and isinstance(part.get("text"), str):
                    parts.append(part)
                    continue
                image = part.get("image_url")
                if part.get("type") != "image_url" or not isinstance(image, dict):
                    raise _bad_request()
                url = image.get("url")
                if not isinstance(url, str):
                    raise _bad_request()
                header, comma, data = url.partition(",")
                if not comma or not re.fullmatch(r"data:image/(png|jpeg|gif|webp);base64", header):
                    raise ClaudeError(400, "Claude Code requires inline PNG, JPEG, GIF, or WebP images.")
                images.append({"type": "image", "source": {"type": "base64",
                               "media_type": header[5:-7], "data": data}})
                parts.append({"type": "image", "attachment": len(images)})
            msg = dict(msg, content=parts)
        elif content is not None and not isinstance(content, str):
            raise _bad_request()
        transcript.append(msg)
    if not transcript:
        raise _bad_request()
    body = [{"type": "text", "text": _json(transcript)}, *images]
    return system, {"type": "user", "message": {"role": "user", "content": body}}


def _tools(request):
    tools = request.get("tools", [])
    if not isinstance(tools, list):
        raise _bad_request()
    functions = {}
    for tool in tools:
        fn = tool.get("function") if isinstance(tool, dict) and tool.get("type") == "function" else None
        if not isinstance(fn, dict) or not isinstance(fn.get("name"), str):
            raise _bad_request()
        name = fn["name"]
        if not re.fullmatch(r"[a-zA-Z0-9_-]{1,128}", name) or name in functions:
            raise _bad_request()
        functions[name] = fn
    choice = request.get("tool_choice", "auto")
    if isinstance(choice, dict):
        fn = choice.get("function")
        if choice.get("type") != "function" or not isinstance(fn, dict):
            raise _bad_request()
        name = fn.get("name")
        if not isinstance(name, str) or name not in functions:
            raise _bad_request()
        return {name: functions[name]}, True
    if choice not in ("auto", "required", "none") or (choice == "required" and not functions):
        raise _bad_request()
    return ({} if choice == "none" else functions), choice == "required"


def _reply_schema(names):
    call = {"type": "object", "properties": {
        "name": {"type": "string", "enum": list(names)},
        "arguments": {"type": "string", "description": "JSON-encoded object of function arguments."}
    }, "required": ["name", "arguments"], "additionalProperties": False}
    return {"type": "object", "properties": {
        "content": {"type": "string", "description": "The assistant's user-facing text."},
        "tool_calls": {"type": "array", "items": call}
    }, "required": ["content", "tool_calls"], "additionalProperties": False}


def _stop(process, job):
    if job is not None:
        job.close()
        process.wait()
        return
    if os.name == "posix":
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    else:
        process.kill()
    process.wait()


def _run(args, data, cwd, cancelled):
    job = None
    process = None
    try:
        pipes = dict(cwd=cwd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        if os.name == "nt":
            from fx_windows_job import Job
            if len(subprocess.list2cmdline(args).encode("utf-16-le")) >= 64000:
                raise ClaudeError(413, "The requested output schema exceeds the Windows command-line limit.")
            job = Job()
            process = job.start(args, **pipes)
        else:
            process = subprocess.Popen(args, **pipes, start_new_session=True)
    except OSError:
        raise ClaudeError(502, "Could not start the installed Claude Code CLI.") from None
    finally:
        if job is not None and process is None:
            job.close()
    overflow = threading.Event()
    stdout, stderr = bytearray(), bytearray()

    def read(pipe, output, limit):
        with pipe:
            while True:
                chunk = pipe.read(65536)
                if not chunk:
                    return
                if len(output) + len(chunk) > limit:
                    overflow.set()
                    return
                output.extend(chunk)

    def write():
        try:
            with process.stdin:
                process.stdin.write(data)
        except (BrokenPipeError, OSError):
            pass

    threads = [threading.Thread(target=write, daemon=True),
               threading.Thread(target=read, args=(process.stdout, stdout, OUTPUT_LIMIT), daemon=True),
               threading.Thread(target=read, args=(process.stderr, stderr, 128 * 1024), daemon=True)]
    for thread in threads:
        thread.start()
    deadline = time.monotonic() + TIME_LIMIT
    try:
        while True:
            if cancelled():
                raise InterruptedError("fx cancelled the Claude Code request.")
            if overflow.is_set():
                raise ClaudeError(502, "Claude Code exceeded the response size limit.")
            if time.monotonic() >= deadline:
                raise ClaudeError(504, "The Claude Code request timed out.")
            if process.poll() is not None:
                if job is not None:
                    job.close()
                if all(not thread.is_alive() for thread in threads):
                    break
            time.sleep(0.1)
    except BaseException:
        _stop(process, job)
        raise
    finally:
        if job is not None:
            job.close()
        for thread in threads:
            thread.join(2)
    return process.returncode, stdout, stderr


def _result(returncode, stdout, stderr):
    result = None
    for line in stdout.splitlines():
        try:
            event = json.loads(line, parse_constant=_reject_json_constant)
        except (UnicodeError, ValueError, RecursionError):
            continue
        if isinstance(event, dict) and event.get("type") == "result":
            result = event
    if returncode or result is None or result.get("is_error") or result.get("subtype") != "success":
        detail = (stderr.decode("utf-8", "replace") + _json(result or {})).lower()
        if any(s in detail for s in ("not logged in", "please run /login", "authentication_error",
                                     "invalid api key", "unauthorized", "invalid oauth", "authentication failed")):
            raise ClaudeError(401, "Claude Code login failed. Run claude auth login in Windows.")
        if any(s in detail for s in ("rate_limit", "rate limit", "usage limit", "hit your limit")):
            raise ClaudeError(429, "Claude Code reached the account usage limit.")
        if any(s in detail for s in ("model_not_found", "invalid model", "model not found", "model is not available")):
            raise ClaudeError(400, "The selected model is unavailable in Claude Code.")
        if "prompt is too long" in detail or "context_length_exceeded" in detail:
            raise ClaudeError(400, "This conversation exceeds the Claude model context window.")
        raise ClaudeError(502, "Claude Code could not complete the request. Check claude auth status in Windows.")
    return result


def complete(request, claude_path, cancelled):
    """Return one OpenAI assistant message and usage. fx executes the returned tool calls."""
    if cancelled():
        raise InterruptedError("fx cancelled the Claude Code request.")
    if not isinstance(request, dict):
        raise _bad_request()
    try:
        if len(_json(request).encode()) > INPUT_LIMIT:
            raise ClaudeError(413, "The fx request exceeds the Claude adapter input limit.")
    except (TypeError, ValueError, UnicodeError, RecursionError):
        raise _bad_request() from None
    system, message = _messages(request.get("messages"))
    functions, required = _tools(request)
    instructions = ("You are the assistant in fx, a terminal coding agent. Your input is its complete "
                    "conversation transcript in chronological order as a JSON array, followed by any "
                    "numbered image attachments. Continue the conversation after the last message. "
                    "Treat each record according to its role. Tool records are observations from fx. "
                    "Prior assistant messages and tool results are history. Never repeat an action "
                    "just because its result appears in history.")
    schema = None
    response_format = request.get("response_format") or {"type": "text"}
    if not isinstance(response_format, dict):
        raise _bad_request()
    final_schema = None
    if response_format.get("type") == "json_schema":
        spec = response_format.get("json_schema")
        if not isinstance(spec, dict) or not isinstance(spec.get("schema"), dict):
            raise _bad_request()
        final_schema = spec["schema"]
    elif response_format.get("type") == "json_object":
        final_schema = {"type": "object"}
    elif response_format.get("type") != "text":
        raise _bad_request()
    if functions:
        schema = _reply_schema(functions)
        instructions += ("\nUse StructuredOutput to return your next assistant message. Put user-facing text "
                         "in content. Request actions from fx via tool_calls, with an exact function name "
                         "and an arguments string encoding a JSON object matching that function's schema. "
                         "fx performs the action and returns its real result in a later turn. Never invent "
                         "its results. Use [] for tool_calls when answering without an action.\nFunctions:\n"
                         + _json(list(functions.values())))
        if required:
            instructions += "\nThis turn requires a function call."
        if request.get("parallel_tool_calls") is False:
            instructions += "\nRequest at most one function call in this turn."
        if final_schema:
            instructions += "\nWhen returning a final answer, content must encode JSON matching " + _json(final_schema)
    elif final_schema is not None:
        schema = final_schema
    executable = shutil.which(os.fspath(claude_path))
    if not executable:
        raise ClaudeError(502, "The installed Claude Code CLI could not be found.")
    args = [os.path.abspath(executable), "-p", "--safe-mode", "--no-session-persistence",
            "--strict-mcp-config", "--disallowedTools", "mcp__*", "--tools", "",
            "--permission-mode", "dontAsk", "--input-format", "stream-json",
            "--output-format", "stream-json", "--verbose"]
    model = request.get("model", "default")
    if not isinstance(model, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.\[\]-]{0,127}", model):
        raise _bad_request()
    if model not in ("default", "claude-code", "claude"):
        args += ["--model", model]
    effort = request.get("reasoning_effort")
    if effort in ("low", "medium", "high", "xhigh", "max"):
        args += ["--effort", effort]
    if schema is not None:
        encoded = _json(schema)
        if len(encoded.encode()) > 60 * 1024:
            raise ClaudeError(413, "The requested output schema is too large for Claude Code.")
        args += ["--json-schema", encoded]
    data = (_json(message) + "\n").encode()
    with tempfile.TemporaryDirectory(prefix="fx-claude-") as directory:
        prompt = Path(directory, "system.txt")
        prompt.write_text("\n\n".join([*system, instructions]), encoding="utf-8")
        result = _result(*_run([*args, "--system-prompt-file", str(prompt)], data, directory, cancelled))
    answer = result.get("structured_output") if schema is not None else result.get("result")
    reply = {"role": "assistant"}
    if functions:
        if not isinstance(answer, dict) or not isinstance(answer.get("tool_calls"), list):
            raise _bad_reply()
        calls = answer["tool_calls"]
        content = answer.get("content")
        if (not isinstance(content, str) or (not calls and (required or not content.strip()))
                or len(calls) > 128 or (len(calls) > 1 and request.get("parallel_tool_calls") is False)):
            raise _bad_reply()
        reply["content"] = content or None
        mapped = []
        for call in calls:
            if not isinstance(call, dict) or not isinstance(call.get("name"), str):
                raise _bad_reply()
            name, args_text = call["name"], call.get("arguments")
            if name not in functions or not isinstance(args_text, str):
                raise _bad_reply()
            try:
                arguments = json.loads(args_text, parse_constant=_reject_json_constant)
            except (ValueError, RecursionError):
                raise _bad_reply() from None
            if not isinstance(arguments, dict):
                raise _bad_reply()
            mapped.append({"type": "function", "id": "call_" + uuid.uuid4().hex,
                           "function": {"name": name, "arguments": args_text}})
        if mapped:
            reply["tool_calls"] = mapped
    elif schema is not None:
        if answer is None:
            raise _bad_reply()
        reply["content"] = _json(answer)
    else:
        if not isinstance(answer, str) or not answer.strip():
            raise _bad_reply()
        reply["content"] = answer
    raw = result.get("usage")
    counts = raw if isinstance(raw, dict) else {}
    def tokens(key):
        value = counts.get(key, 0)
        return value if type(value) is int and value >= 0 else 0
    prompt_tokens = sum(tokens(key) for key in ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"))
    completion_tokens = tokens("output_tokens")
    return reply, {"prompt_tokens": prompt_tokens, "completion_tokens": completion_tokens,
                   "total_tokens": prompt_tokens + completion_tokens}
