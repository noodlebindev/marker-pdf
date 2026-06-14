#!/usr/bin/env python3
"""Trigger eval for an *installed* Claude Code skill.

Unlike skill-creator's run_eval.py (which registers a synthetic command and
only matches its own generated name), this tests the REAL installed skill by
detecting whether the model invokes `Skill(skill="<name>")` — or reads the
skill's SKILL.md — in response to each query.

It streams `claude -p` output and kills the process the moment the trigger is
detected, so a positive never proceeds to actually run the skill's tools.

Usage:
  python run_trigger_eval.py \
    --eval-set trigger-evals.json \
    --skill-name marker-pdf \
    --model claude-opus-4-8 \
    --runs 3 --workers 6 --timeout 120
"""
import argparse, json, os, select, subprocess, sys, time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path


def run_once(query: str, skill_name: str, model: str, timeout: float) -> bool:
    """Run one query; return True iff the model triggers the named skill first."""
    cmd = ["claude", "-p", query, "--output-format", "stream-json",
           "--verbose", "--include-partial-messages"]
    if model:
        cmd += ["--model", model]
    env = {k: v for k, v in os.environ.items() if k != "CLAUDECODE"}
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                            env=env, cwd=os.path.expanduser("~"))
    pending = None      # 'Skill' or 'Read' once the first tool block opens
    acc = ""            # accumulated tool-input JSON
    buffer = ""
    start = time.time()

    def hit(kind, text):
        if kind == "Skill":
            return f'"{skill_name}"' in text or skill_name in text
        return f"skills/{skill_name}" in text

    try:
        while time.time() - start < timeout:
            if proc.poll() is not None:
                rest = proc.stdout.read()
                if rest:
                    buffer += rest.decode("utf-8", "replace")
                # process whatever is left, then stop
                done = True
            else:
                ready, _, _ = select.select([proc.stdout], [], [], 1.0)
                if not ready:
                    continue
                chunk = os.read(proc.stdout.fileno(), 8192)
                if not chunk:
                    done = True
                else:
                    buffer += chunk.decode("utf-8", "replace")
                    done = False

            while "\n" in buffer:
                line, buffer = buffer.split("\n", 1)
                line = line.strip()
                if not line:
                    continue
                try:
                    e = json.loads(line)
                except json.JSONDecodeError:
                    continue

                if e.get("type") == "stream_event":
                    se = e.get("event", {})
                    t = se.get("type", "")
                    if t == "content_block_start":
                        cb = se.get("content_block", {})
                        if cb.get("type") == "tool_use":
                            name = cb.get("name", "")
                            if name in ("Skill", "Read"):
                                pending, acc = name, ""
                            else:
                                return False  # first action is some other tool
                    elif t == "content_block_delta" and pending:
                        d = se.get("delta", {})
                        if d.get("type") == "input_json_delta":
                            acc += d.get("partial_json", "")
                            if hit(pending, acc):
                                return True
                    elif t in ("content_block_stop", "message_stop"):
                        if pending:
                            return hit(pending, acc)
                        if t == "message_stop":
                            return False
                elif e.get("type") == "assistant":
                    for c in e.get("message", {}).get("content", []):
                        if c.get("type") != "tool_use":
                            continue
                        name, inp = c.get("name", ""), c.get("input", {})
                        if name == "Skill":
                            return skill_name in inp.get("skill", "")
                        if name == "Read":
                            return f"skills/{skill_name}" in inp.get("file_path", "")
                        return False
                elif e.get("type") == "result":
                    return False

            if 'done' in dir() and done:
                break
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
    return False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--eval-set", required=True)
    ap.add_argument("--skill-name", required=True)
    ap.add_argument("--model", default="")
    ap.add_argument("--runs", type=int, default=3)
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--timeout", type=float, default=120)
    ap.add_argument("--threshold", type=float, default=0.5)
    ap.add_argument("--out", default="")
    a = ap.parse_args()

    evals = json.loads(Path(a.eval_set).read_text())
    jobs = [(i, r) for i in range(len(evals)) for r in range(a.runs)]
    results = {i: [] for i in range(len(evals))}

    print(f"Testing skill '{a.skill_name}' — {len(evals)} queries × {a.runs} runs "
          f"= {len(jobs)} calls, {a.workers} parallel\n", flush=True)

    done = 0
    with ThreadPoolExecutor(max_workers=a.workers) as ex:
        fut = {ex.submit(run_once, evals[i]["query"], a.skill_name, a.model, a.timeout): i
               for i, _ in jobs}
        for f in as_completed(fut):
            i = fut[f]
            try:
                results[i].append(f.result())
            except Exception:
                results[i].append(False)
            done += 1
            if done % 10 == 0 or done == len(jobs):
                print(f"  ...{done}/{len(jobs)} calls complete", flush=True)

    tp = fp = tn = fn = 0
    rows = []
    for i, ev in enumerate(evals):
        trig = results[i]
        rate = sum(trig) / len(trig) if trig else 0.0
        fired = rate >= a.threshold
        want = ev["should_trigger"]
        ok = fired == want
        if want and fired: tp += 1
        elif want and not fired: fn += 1
        elif not want and fired: fp += 1
        else: tn += 1
        rows.append({"query": ev["query"], "should_trigger": want,
                     "trigger_rate": rate, "fired": fired, "correct": ok})

    recall = tp / (tp + fn) if (tp + fn) else 0.0
    precision = tp / (tp + fp) if (tp + fp) else 0.0
    acc = (tp + tn) / len(evals)

    print("\n" + "=" * 70)
    print(f"accuracy={acc:.0%}  precision={precision:.0%}  recall={recall:.0%}  "
          f"(TP={tp} FP={fp} TN={tn} FN={fn})")
    print("=" * 70)
    for r in sorted(rows, key=lambda x: (x["correct"], not x["should_trigger"])):
        mark = "OK  " if r["correct"] else "MISS"
        exp = "trigger " if r["should_trigger"] else "no-trig "
        print(f"  [{mark}] {exp} rate={r['trigger_rate']:.0%}  {r['query'][:64]}")

    if a.out:
        Path(a.out).write_text(json.dumps(
            {"accuracy": acc, "precision": precision, "recall": recall,
             "tp": tp, "fp": fp, "tn": tn, "fn": fn, "rows": rows}, indent=2))
        print(f"\nwrote {a.out}")


if __name__ == "__main__":
    main()
