from analysis.cohorts import select_cohort
from analysis.distribution import arm_metrics, arm_phases, resource_inventory
from lab.catalog import scene_for
from lab.plan import ARMS
from lab.policy import METRICS, allowed_value


def compare_metric(metric, reference, candidate, rule):
    base = reference["median"]
    current = candidate["median"]
    limit = None if base is None else allowed_value(base, rule)
    delta = None
    percent = None
    state = "unmeasured"
    if base is not None and current is not None:
        delta = current - base
        percent = None if base == 0 else delta * 100 / base
        state = "within" if current <= limit else "over"
    return {
        "key": metric.key,
        "title": metric.title,
        "unit": metric.unit,
        "reference": reference,
        "candidate": candidate,
        "limit": limit,
        "margin": rule,
        "delta": delta,
        "percent": percent,
        "state": state,
    }


def evaluate_scene(plan, scene, tickets):
    selection = select_cohort(plan, tickets)
    cohort = selection.preferred
    arms = cohort.arms if cohort else {"reference": [], "candidate": []}
    reference = arm_metrics(arms["reference"])
    candidate = arm_metrics(arms["candidate"])
    comparisons = []
    for name, metric in METRICS.items():
        comparisons.append(compare_metric(
            metric, reference[name], candidate[name], plan["budget"][name],
        ))
    deficits = selection.uncovered(plan["minimum"])
    exceeded = [metric["key"] for metric in comparisons if metric["state"] == "over"]
    if any(deficits.values()):
        outcome = "insufficient"
        reason = "Comparable arms have not both reached the planned sample size."
    elif exceeded:
        outcome = "regression"
        reason = "Median exceeds the release margin for " + ", ".join(exceeded) + "."
    else:
        outcome = "eligible"
        reason = "Both arms cover the plan and every median fits its margin."
    return {
        "scene": scene,
        "outcome": outcome,
        "reason": reason,
        "metrics": comparisons,
        "samples": selection.document(),
        "missing": deficits,
        "exceeded": exceeded,
    }


def evaluate(plan, tickets):
    scenes = {
        scene: evaluate_scene(plan, scene, [t for t in tickets if t["scene"] == scene])
        for scene in plan["scenes"]
    }
    reports = list(scenes.values())
    if any(report["outcome"] == "regression" for report in reports):
        outcome = "regression"
    elif any(report["outcome"] == "insufficient" for report in reports):
        outcome = "insufficient"
    else:
        outcome = "eligible"
    if len(reports) == 1:
        reason = reports[0]["reason"]
    elif outcome == "eligible":
        reason = "Every scene covers the plan and each median fits its margin."
    else:
        reason = " ".join(
            f"{scene_for(scene).title}: {report['reason']}"
            for scene, report in scenes.items()
            if report["outcome"] != "eligible"
        )
    return {
        "experiment": plan["id"],
        "reference": plan["reference"],
        "candidate": plan["candidate"],
        "scenes": scenes,
        "outcome": outcome,
        "reason": reason,
        "missing": {
            arm: sum(report["missing"][arm] for report in reports)
            for arm in ARMS
        },
        "exceeded": [
            name for name in METRICS
            if any(name in report["exceeded"] for report in reports)
        ],
        "attempts": len(tickets),
    }


def inspect_costs(plan, tickets):
    breakdown = {}
    for scene in plan["scenes"]:
        selection = select_cohort(plan, [t for t in tickets if t["scene"] == scene])
        if not selection.preferred:
            continue
        breakdown[scene] = {}
        for arm, rows in selection.preferred.arms.items():
            breakdown[scene][arm] = {
                "samples": len(rows),
                "phases": arm_phases(rows),
                "resources": resource_inventory(rows),
                "reported_rows": [row["payload"]["output"]["shown"] for row in rows],
            }
    return breakdown
