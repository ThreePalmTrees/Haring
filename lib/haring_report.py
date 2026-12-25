"""Turn an OpenCode run's events.jsonl into the report.json haring's readers already read.

    python3 haring_report.py <run-folder> [schema-file|-] [--final] [--no-answer]

OpenCode has no flag that holds a run to a schema, so the worker is told the schema in
its first message, and its final message is the report. This reads that message back,
parses it as JSON and checks it against the schema. The report.json it writes has the
shape haring-report, haring-stats and haring-kill read: structured_output,
result, session_id, is_error, num_turns, duration_ms, modelUsage.

A schema of `-`, or no schema at all, is the no-schema mode: the final text is a
success with no structured_output. haring-watch uses it for an adopted agent-kind run,
which has no report shape to match.

Exits 0 with report.json written when the report parsed and matched. Exits 1 with the
problem on standard output, and nothing written, when it did not and --final is not
given — the launcher sends the problem back to the same session and asks again. With
--final a report that never matched is written anyway, without structured_output and
with is_error set, so the orchestrator reads the raw text rather than nothing. Exits 2,
writing nothing, when the stream holds no answer at all — a run that never started, or
one stopped before it said anything — which leaves report.json empty, the signal
haring-kill and haring-watch already read as "no report". --no-answer writes that report
instead, with is_error set and an empty result, so a caller that must not retry gets one.
The no-schema mode writes the same no-answer report rather than exiting 2.

A run whose last word is an error — a failed login, a rate limit, no network — is not a
report that missed its schema. Its report.json carries that error as run_error, and the
one problem named is the error.
"""
import json, os, subprocess, sys
import haring_adopt
import haring_events
import haring_question
import haring_runs
import haring_workflow

TYPES = {
    "string": str, "boolean": bool, "object": dict, "array": list,
    "integer": int, "number": (int, float), "null": type(None),
}


# How the one problem of a run that ended on an error opens; bin/haring-agent's runner reads
# it to ask for the rest of the work rather than for the report alone.
ERROR_PROBLEM = "the run ended on an error before its report"


def problems(value, schema, where="report"):
    """Every way value fails schema, as sentences. Covers what haring's schemas use:
    type, enum, required, properties, additionalProperties false, and items."""
    out = []
    kinds = schema.get("type")
    if kinds is not None:
        kinds = kinds if isinstance(kinds, list) else [kinds]
        ok = any(isinstance(value, TYPES[k]) and not (k in ("integer", "number")
                                                      and isinstance(value, bool))
                 for k in kinds if k in TYPES)
        if not ok:
            return [f"{where} must be {' or '.join(kinds)}, not {type(value).__name__}"]
    if "enum" in schema and value not in schema["enum"]:
        out.append(f"{where} must be one of {schema['enum']}, not {value!r}")
    if isinstance(value, dict):
        props = schema.get("properties", {})
        for name in schema.get("required", []):
            if name not in value:
                out.append(f"{where} is missing the required field '{name}'")
        if schema.get("additionalProperties") is False:
            for name in value:
                if name not in props:
                    out.append(f"{where} has a field the schema does not list: '{name}'")
        for name, sub in props.items():
            if name in value:
                out.extend(problems(value[name], sub, f"{where}.{name}"))
    if isinstance(value, list) and isinstance(schema.get("items"), dict):
        for i, item in enumerate(value):
            out.extend(problems(item, schema["items"], f"{where}[{i}]"))
    return out


def parse_result(text):
    """The JSON object a final message holds and the last decode error on failure.
    A clean object is the contract; a fenced one or one with words around it is taken too, since the fields are what the orchestrator needs and refusing them over a fence costs a whole extra turn.
    The error is the decoder error from the last failed attempt when no candidate parsed as JSON, and None when a candidate was valid JSON but not an object."""
    text = text.strip()
    candidates = [text]
    if text.startswith("```"):
        body = text.split("\n", 1)[1] if "\n" in text else ""
        candidates.append(body.rsplit("```", 1)[0])
    start, end = text.find("{"), text.rfind("}")
    if 0 <= start < end:
        candidates.append(text[start:end + 1])
    last_error = None
    parsed_json = False
    for c in candidates:
        try:
            value = json.loads(c)
        except ValueError as error:
            last_error = error
            continue
        parsed_json = True
        if isinstance(value, dict):
            return value, None
    return None, None if parsed_json else last_error


def parse(text):
    """The JSON object a final message holds, or None."""
    return parse_result(text)[0]


def read_events(path, strict=False):
    rows = []
    try:
        with open(path) as f:
            for line in f:
                try:
                    rows.append(json.loads(line))
                except ValueError:
                    continue
    except OSError:
        if strict:
            raise
    return rows


def ended_on_error(worker, rows):
    """The error a stream ended on, or "" when the worker spoke after its last error.

    The worker's own summary() reads one event at a time from the end, so the first one
    that carries text or an error is the stream's last word, whatever harness wrote it.
    """
    for row in reversed(rows):
        if not isinstance(row, dict):
            continue
        last = worker.summary([row])
        if last["final"]:
            return ""
        if last["error"]:
            return str(last["error"])
    return ""


def build_report(run, s, meta, found, trouble, run_error=""):
    """The report.json body a run's stream and meta add up to.

    found and trouble are the schema's answer: a matching object, or the problems the
    final message has. A run with no structured output — the raw form of a known kind
    that did not match, and an agent-kind report that has no schema — carries neither
    structured_output nor a claim that one is missing.
    """
    model = meta.get("model", "?")
    started = haring_events.run_started(run, meta) * 1000
    t = s["tokens"]
    usage = {"inputTokens": t["input"], "outputTokens": t["output"],
             "cacheReadInputTokens": t["cache_read"], "cacheCreationInputTokens": t["cache_write"],
             "reasoningTokens": t["reasoning"], "costUSD": round(s["cost"], 6)}
    report = {
        "type": "result",
        "subtype": "error" if trouble else "success",
        "is_error": bool(trouble),
        "session_id": s["session"],
        "result": s["final"] or s["error"] or "",
        "num_turns": s["steps"],
        "duration_ms": max(0, int((s["last"] or started) - started)),
        "stop_reason": s["reason"],
        "modelUsage": {model: usage},
        "usage": {"input_tokens": t["input"], "output_tokens": t["output"],
                  "cache_read_input_tokens": t["cache_read"]},
    }
    if trouble:
        report["report_problems"] = trouble
        if run_error:
            report["run_error"] = run_error
    elif found is not None:
        report["structured_output"] = found
    return report


def write_report(run, report):
    """Replace the run's report.json with this body in one move.

    A chief or qa report that matched completes its observed workflow step once it is in
    place; reported catches its own faults, so a workflow problem never affects the
    report.
    """
    tmp = os.path.join(run, "report.json.tmp")
    with open(tmp, "w") as f:
        json.dump(report, f, indent=2)
        f.write("\n")
    os.replace(tmp, os.path.join(run, "report.json"))
    haring_workflow.reported(run, report)


def write(run, schema_path="-", final=False, no_answer=False):
    """Write the report.json a run's stream and meta add up to.

    Returns (exit status, problem lines): 0 when a report was written, 1 with the
    schema problems when the report did not match and final is false, and 2 when the
    stream held no answer at all.
    """
    raw = schema_path == "-"
    schema = None
    if not raw and not no_answer:
        with open(schema_path) as f:
            schema = json.load(f)
    rows = read_events(os.path.join(run, "events.jsonl"))
    meta = {}
    try:
        meta = dict(l.strip().split("=", 1) for l in open(os.path.join(run, "meta")) if "=" in l)
    except OSError:
        pass
    worker = haring_events.worker_events(run)
    resumed_from = (meta.get("resumed_from") or "").strip()
    if len(resumed_from) > 1 and resumed_from[0] == resumed_from[-1] == "'":
        resumed_from = resumed_from[1:-1]
    base = None
    totals = getattr(worker, "totals", None)
    if resumed_from and totals:
        try:
            parent_rows = read_events(os.path.join(resumed_from, "events.jsonl"), True)
        except OSError:
            print(f"haring: cannot read parent run {resumed_from}: "
                  "events.jsonl is missing or unreadable", file=sys.stderr)
        else:
            base = totals(parent_rows)
    if base is None:
        s = worker.summary(rows)
    else:
        s = worker.summary(rows, base=base)
    if no_answer:
        empty = dict(s)
        empty["final"] = ""
        empty["error"] = None
        write_report(run, build_report(run, empty, meta, None,
                                       ["the run ended with no answer"]))
        return 0, []
    run_error = ended_on_error(worker, rows) or (
        "" if s["final"] else str(s["error"] or ""))
    error_trouble = [f"{ERROR_PROBLEM}: {run_error}"] if run_error else []
    # A run with no schema — a Claude Code subagent of an unknown kind — has no report
    # shape to match, so its raw final text is a success. A run that said nothing at all
    # gets one error report with an empty result, which ends the caller's retries.
    if raw:
        trouble = error_trouble or (
            [] if s["final"] else ["the run ended with no answer"])
        write_report(run, build_report(run, s, meta, None, trouble, run_error))
        return 0, []
    if not s["final"] and not s["error"]:
        return 2, []

    if s["final"]:
        found, parse_error = parse_result(s["final"])
    else:
        found, parse_error = None, None
    if found is None:
        if parse_error is not None:
            trouble = [f"the final message is not valid JSON: {parse_error}"]
        else:
            trouble = ["the final message is not a JSON object"]
    else:
        trouble = problems(found, schema)
        if not trouble and (meta.get("kind") or "").strip().strip("'") == "interrogator":
            name = found.get("conversation")
            trouble = haring_question.conversation_problems(run, name)
            if not trouble:
                project = haring_runs.project_of_run(os.path.abspath(run))
                found["transcript"] = os.path.abspath(os.path.join(
                    haring_question.questions_dir(project), name, "transcript.md"))
    if trouble and error_trouble:
        trouble = error_trouble
    if trouble and not final:
        return 1, trouble

    write_report(run, build_report(run, s, meta, found, trouble, run_error))
    return 0, []


def write_status(*args, **kwargs):
    """write()'s exit status, with a fault read as a failed subprocess returned 1."""
    try:
        return write(*args, **kwargs)[0]
    except SystemExit as exc:
        if exc.code in (None, 0):
            raise
        return 1
    except Exception:
        return 1


def no_answer_report(run):
    """Whether a run's report is exactly the fallback written when it had no answer."""
    try:
        with open(os.path.join(run, "report.json")) as f:
            report = json.load(f)
    except (OSError, ValueError, AttributeError):
        return False
    return (report.get("result") == "" and report.get("is_error") is True
            and report.get("report_problems") == ["the run ended with no answer"])


def write_subagent_report(run, meta, haring_root):
    """Write the report and stats for an adopted run from its whole events.jsonl.

    haring_root is the haring tree holding kinds/ and bin/haring-stats. A fault in the
    in-process writing is caught as a failed subprocess was: a failed first write is
    tried again with --final, and a report that still has not landed gets --no-answer.
    """
    kind = meta.get("kind") or "agent"
    if kind in haring_adopt.KINDS:
        schema = os.path.join(haring_root, "kinds", kind, "schema.json")
        if write_status(run, schema) != 0:
            write_status(run, schema, final=True)
        if not haring_adopt.landed(run):
            write_status(run, no_answer=True)
    else:
        write_status(run, "-")
    stats = subprocess.run([os.path.join(haring_root, "bin", "haring-stats"), run],
                           capture_output=True, text=True)
    with open(os.path.join(run, "stats.txt"), "w") as f:
        f.write(stats.stdout)


def main():
    args = [a for a in sys.argv[1:] if a not in ("--final", "--no-answer")]
    final = "--final" in sys.argv[1:]
    no_answer = "--no-answer" in sys.argv[1:]
    if len(args) not in (1, 2):
        print("usage: haring_report.py <run-folder> [schema-file|-] [--final] [--no-answer]",
              file=sys.stderr)
        sys.exit(2)
    run = args[0]
    schema_path = args[1] if len(args) == 2 else "-"
    status, trouble = write(run, schema_path, final, no_answer)
    if trouble:
        print("\n".join(trouble))
    sys.exit(status)


if __name__ == "__main__":
    main()
