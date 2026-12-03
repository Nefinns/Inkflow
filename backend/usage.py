"""Resumen de las inferencias registradas en una ejecución editorial."""


def usage_summary(runs: list[dict]) -> dict:
    calls = [run for run in runs if run["role"] != "servicio"]
    measured = [run for run in calls if run.get("total_tokens") is not None]
    totals = {}
    for key in ("total_tokens", "input_tokens", "output_tokens", "cached_tokens", "reasoning_tokens"):
        values = [run.get(key) for run in measured]
        totals[key] = sum(values) if values and None not in values else None
    return {**totals, "measured": len(measured), "calls": len(calls),
            "models": sorted({run["model"] for run in calls if run.get("model")})}
