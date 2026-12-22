import argparse
import asyncio
import json
from datetime import datetime, timezone
from pathlib import Path
from src.config import DOMAIN_DELAY_SEC, GEMINI_MODEL
from src.graph import build_graph


async def run(domains: list[str], output_path: Path, trace_path: Path) -> None:
    app = build_graph()
    results = []

    for idx, domain in enumerate(domains):
        print(f"[{idx + 1}/{len(domains)}] Processing {domain} ...")
        try:
            final_state = await app.ainvoke(
                {
                    "domain": domain,
                    "prompt_tokens": 0,
                    "output_tokens": 0,
                    "thinking_tokens": 0,
                    "total_tokens": 0,
                }
            )
            res = final_state["result"]
        except Exception as exc:
            res_dict = {
                "domain": domain,
                "status": "failed",
                "errors": [f"Unhandled pipeline error: {exc}"],
                "confidence_score": 0.0,
            }
            results.append(res_dict)
            continue

        res_dict = res.model_dump()
        results.append(res_dict)

        trace_entry = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "model": GEMINI_MODEL,
            **res_dict,
        }
        with trace_path.open("a", encoding="utf-8") as tf:
            tf.write(json.dumps(trace_entry) + "\n")

        print(
            f"   -> {res.status.upper()} | pages={len(res.pages_fetched)} "
            f"| emails={len(res.contact_emails)} | leaders={len(res.leadership)} "
            f"| conf={res.confidence_score} | tokens={res.usage.total_tokens} "
            f"| est_paid_cost=${res.usage.estimated_paid_tier_cost_usd:.6f}"
        )

        if idx < len(domains) - 1:
            await asyncio.sleep(DOMAIN_DELAY_SEC)

    output_path.write_text(json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\nSaved structured output to {output_path} and JSONL trace to {trace_path}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Autonomous Lead Enrichment Agent")
    parser.add_argument(
        "--domains",
        nargs="+",
        default=["postman.com", "supabase.com", "vapi.ai"],
        help="Target company domains",
    )
    parser.add_argument("--out", default="output.json", help="Output JSON path")
    parser.add_argument("--trace", default="runs.jsonl", help="JSONL execution trace path")
    args = parser.parse_args()
    asyncio.run(run(args.domains, Path(args.out), Path(args.trace)))