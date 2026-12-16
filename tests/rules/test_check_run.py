#!/usr/bin/env python3
"""cg_check.py run: the request the current model accepts, and the usage log (16 Dec 2026).

Offline: the API call is replaced by canned answers, so no key and no network are needed.
Checks that the request sends no temperature and max_tokens 3000, that thinking blocks are skipped,
that a max_tokens stop, a refusal and an HTTP error each leave a readable error, and that usage is
logged per rule and in DIR/usage.json.
Usage: python3 tests/rules/test_check_run.py
"""
import argparse, io, json, os, sys, tempfile, urllib.error
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import cg_check  # noqa: E402

ok = True


def check(cond, what):
    global ok
    print(("ok    " if cond else "FAIL  ") + what)
    ok = ok and cond


def usage(i, o):
    return {"input_tokens": i, "output_tokens": o, "cache_creation_input_tokens": 0, "cache_read_input_tokens": None}


THINK = {"type": "thinking", "thinking": "", "signature": "x"}
ANSWERS = {  # canned answers, one per made-up prompt
    "R1.1": {"content": [THINK, {"type": "text", "text": '{"verdict": "pass", "breaks": []}'}],
             "stop_reason": "end_turn", "usage": usage(1200, 340)},
    "R1.2": {"content": [THINK, {"type": "text", "text": '{"verdict": "fail", "breaks": [{"quote": "got a star", "why": "hides who gave it"}]}'}],
             "stop_reason": "end_turn", "usage": usage(1100, 410)},
    "R1.3": {"content": [THINK], "stop_reason": "max_tokens", "usage": usage(1000, 3000)},
    "R1.4": {"content": [], "stop_reason": "refusal", "stop_details": {"type": "refusal", "category": None}, "usage": usage(900, 0)},
}
sent = {}


class Answer(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def fake_urlopen(req, timeout=None):
    body = json.loads(req.data)
    code = body["messages"][0]["content"].split()[2].split(".prompt")[0]  # "Made-up prompt R1.3.prompt.md"
    sent[code] = body
    if code == "R1.5":
        raise urllib.error.HTTPError(req.full_url, 400, "Bad Request", {}, io.BytesIO(b'{"type":"error","error":{"message":"made-up refusal"}}'))
    return Answer(json.dumps(ANSWERS[code]).encode())


with tempfile.TemporaryDirectory(dir=ROOT / "tests/rules/runs", prefix="_run_test_") as t:
    t = Path(t)
    for code in list(ANSWERS) + ["R1.5"]:
        (t / f"{code}.prompt.md").write_text(f"Made-up prompt {code}.prompt.md\n", encoding="utf-8")
    os.environ["CG_CHECK_API_KEY"] = "made-up-key-for-the-offline-test"
    cg_check.urllib.request.urlopen = fake_urlopen
    cg_check.cmd_run(argparse.Namespace(dir=str(t), model="claude-sonnet-5-5"))

    check(len(sent) == 5, "run: one call per prompt")
    check(all("temperature" not in b for b in sent.values()), "request: no temperature")
    check(all(b["max_tokens"] == 3000 for b in sent.values()), "request: max_tokens 3000")
    v = {c: json.loads((t / f"{c}.json").read_text(encoding="utf-8")) for c in list(ANSWERS) + ["R1.5"]}
    check(v["R1.1"]["verdict"] == "pass", "answer after a thinking block: read as pass")
    check(v["R1.2"]["verdict"] == "fail" and v["R1.2"]["breaks"][0]["quote"] == "got a star", "fail keeps its break")
    check(v["R1.3"]["verdict"] == "error" and "max_tokens" in v["R1.3"].get("note", ""), "max_tokens stop: error that says so")
    check(v["R1.4"]["verdict"] == "error" and "refusal" in v["R1.4"].get("note", ""), "refusal: error that says so")
    check(v["R1.5"]["verdict"] == "error" and "400" in v["R1.5"].get("note", "") and "made-up refusal" in v["R1.5"].get("raw", ""),
          "HTTP 400: error with the API's reason, the run goes on")
    check(v["R1.1"]["usage"] == {"input_tokens": 1200, "output_tokens": 340, "cache_creation_input_tokens": 0,
                                 "cache_read_input_tokens": 0}, "usage per rule, a null count read as 0")
    u = json.loads((t / "usage.json").read_text(encoding="utf-8"))
    check(u["calls"] == 5 and u["input_tokens"] == 4200 and u["output_tokens"] == 3750, "usage.json: totals")
    check(set(u["per_rule"]) == set(v), "usage.json: one entry per rule")
    check(cg_check.parse_verdict((t / "R1.2.json").read_text(encoding="utf-8"), "R1.2")["verdict"] == "fail",
          "collect still reads a verdict file that carries usage")

print("\nrun test: " + ("every check passed" if ok else "FAILED"))
sys.exit(0 if ok else 1)
