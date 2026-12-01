"""Rebuild comparative summaries from saved results and human reviews."""

import argparse
from collections import Counter
from pathlib import Path

from benchmark import evaluate, generalization
from finanalyst_agent.agent_harness import HARNESSES

REPLAY_REFERENCE = {
    "baseline": "p3-e001/replay-v1",
    "langgraph": "p3-e002/langgraph-replay",
    "pev": "p3-e003/pev-replay",
    "pev-assisted": "p3-e005/v1-replay",
}


def v1_summary(root, mode, harness):
    directory = root / mode / harness
    manifest = evaluate.read_json(directory / "manifest.json")
    if mode == "v1-replay":
        results = evaluate.read_json(directory / "results.json")
        original = evaluate.read_json(Path("outputs") / REPLAY_REFERENCE[harness] / "summary.json")
        reference = {(item["case"], item["repetition"]): item for item in original["results"]}
        review = {}
        for item in results:
            prior = reference[item["case"], item["repetition"]]
            if prior["review"]:
                answer = Path(item["directory"]) / "answer.md"
                original_answer = Path(prior["directory"]) / "answer.md"
                if (directory / answer).read_bytes() != (Path("outputs") / REPLAY_REFERENCE[harness] / original_answer).read_bytes():
                    raise ValueError(f"Replay answer changed: {harness} {answer}")
                review[item["run_id"]] = prior["review"]
        evaluate.write_json(directory / "review.json", review)
    else:
        results = [evaluate.read_json(directory / f'{case["id"]}-01' / "result.json") for case in manifest["cases"]]
        review = evaluate.read_json(directory / "review.json")
        evaluate.write_json(directory / "results.json", results)
    summary = evaluate.score(manifest, results, review)
    evaluate.write_json(directory / "summary.json", summary)
    if summary["overall"]["pending_review"]:
        raise ValueError(f"Missing v1 reviews: {mode} {harness}")
    return summary["overall"]


def v2_summary(root, harness):
    directory = root / "live" / "v2" / harness
    cases = evaluate.read_json(generalization.CASES)["cases"]
    review = evaluate.read_json(root / "v2-review.json")[harness]
    if set(review) != {case["id"] for case in cases}:
        raise ValueError(f"Missing or unexpected v2 review: {harness}")
    rows = []
    for case in cases:
        item = evaluate.read_json(directory / case["id"] / "result.json")
        human = review[case["id"]]
        if type(human["pass"]) is not bool or not human["note"]:
            raise ValueError(f"Invalid v2 review: {harness} {case['id']}")
        rows.append({
            **item, "review": human,
            "frozen_verdict": "pass" if all(item["frozen_checks"].values()) else "fail",
            "common_verdict": "pass" if all(item["common_checks"].values()) and human["pass"] else "fail",
        })
    summary = {}
    for split in ("development", "holdout", "overall"):
        subset = [row for row in rows if split == "overall" or row["split"] == split]
        summary[split] = {
            rubric: evaluate.aggregate([{**row, "verdict": row[f"{rubric}_verdict"]} for row in subset])
            for rubric in ("frozen", "common")
        }
    summary["frozen_failures"] = dict(Counter(key for row in rows for key, ok in row["frozen_checks"].items() if not ok))
    summary["common_failures"] = dict(Counter(
        key for row in rows
        for key, ok in {**row["common_checks"], "answer": row["review"]["pass"]}.items() if not ok
    ))
    evaluate.write_json(directory / "summary.json", {"summary": summary, "results": rows})
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    root = args.directory
    results = {
        "v1_replay": {name: v1_summary(root, "v1-replay", name) for name in HARNESSES},
        "v1_live": {name: v1_summary(root, "live/v1", name) for name in HARNESSES},
        "v2_live": {name: v2_summary(root, name) for name in HARNESSES},
    }
    # Reject comparison of any separately collected replay against a different frozen fixture or rubric.
    live = evaluate.read_json(root / "live" / "manifest.json")
    for name in HARNESSES:
        replay = evaluate.read_json(root / "v1-replay" / name / "manifest.json")
        for path in ("benchmark/tasks.json", "benchmark/sec_fy2024_2026.json", "uv.lock"):
            if replay["sha256"][path] != live["sha256"][path]:
                raise ValueError(f"Comparison inputs differ: {name} {path}")
    evaluate.write_json(root / "summary.json", results)


if __name__ == "__main__":
    main()
