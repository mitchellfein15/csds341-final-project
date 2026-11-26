"""Score alerts against planted scenarios. This is the only step that reads ground_truth."""

from src.config import BENIGN_PATTERN, EXPECTED_RULES
from src.sqlutil import connect


SCENARIOS = """
with members as (
    select scenario_id, pattern, entity_type, entity_id
    from ground_truth
    where pattern <> %(benign)s
),
hit_rules as (
    select m.scenario_id, a.rule_name
    from members m
    join alerts a
      on a.subject_type = m.entity_type
     and a.subject_id = m.entity_id
    group by m.scenario_id, a.rule_name
),
scenarios as (
    select distinct scenario_id, pattern from members
)
select
    s.scenario_id,
    s.pattern,
    coalesce(
        array_agg(h.rule_name) filter (where h.rule_name is not null),
        '{}'::text[]
    ) as rules
from scenarios s
left join hit_rules h on h.scenario_id = s.scenario_id
group by s.scenario_id, s.pattern
order by s.scenario_id
"""

BY_RULE = """
with fraud as (
    select distinct entity_type, entity_id
    from ground_truth
    where pattern <> %(benign)s
)
select
    a.rule_name,
    count(*) as alerts,
    count(*) filter (
        where exists (
            select 1 from fraud f
            where f.entity_type = a.subject_type
              and f.entity_id = a.subject_id
        )
    ) as true_positives
from alerts a
group by a.rule_name
order by a.rule_name
"""

BENIGN_HITS = """
select count(*)
from alerts a
join ground_truth g
  on g.pattern = %(benign)s
 and g.entity_type = a.subject_type
 and g.entity_id = a.subject_id
where a.rule_name = 'shared_device'
"""

FPR_BY_SUBJECT = """
with subjects as (
    select 'account'::text as subject_type, account_id as subject_id
    from accounts
    union all
    select 'device'::text, device_id
    from devices
),
benign_subjects as (
    select s.subject_type, s.subject_id
    from subjects s
    where not exists (
        select 1
        from ground_truth g
        where g.entity_type = s.subject_type
          and g.entity_id = s.subject_id
          and g.pattern <> %(benign)s
    )
),
flagged_subjects as (
    select distinct subject_type, subject_id
    from alerts
)
select
    t.subject_type,
    count(f.subject_id) as benign_flagged,
    count(b.subject_id) as benign_total
from (values ('account'), ('device')) as t(subject_type)
left join benign_subjects b on b.subject_type = t.subject_type
left join flagged_subjects f
  on f.subject_type = b.subject_type
 and f.subject_id = b.subject_id
group by t.subject_type
order by t.subject_type
"""


def main():
    conn = connect()
    with conn.cursor() as cur:
        cur.execute(SCENARIOS, {"benign": BENIGN_PATTERN})
        scenarios = cur.fetchall()
        cur.execute(BY_RULE, {"benign": BENIGN_PATTERN})
        by_rule = cur.fetchall()
        cur.execute(BENIGN_HITS, {"benign": BENIGN_PATTERN})
        benign_hits = cur.fetchone()[0]
        cur.execute(FPR_BY_SUBJECT, {"benign": BENIGN_PATTERN})
        fpr_by_subject = cur.fetchall()
        cur.execute(
            """
            select pattern, count(distinct scenario_id)
            from ground_truth
            where pattern <> %s
            group by pattern
            order by pattern
            """,
            (BENIGN_PATTERN,),
        )
        planted = dict(cur.fetchall())
    conn.close()

    missed = []
    detected_any = 0
    detected_targeted = 0
    by_pattern = {pattern: {"n": 0, "targeted": 0} for pattern in EXPECTED_RULES}
    for scenario_id, pattern, rules in scenarios:
        found = set(rules or [])
        expected = set(EXPECTED_RULES[pattern])
        by_pattern[pattern]["n"] += 1
        if found:
            detected_any += 1
        if expected <= found:
            detected_targeted += 1
            by_pattern[pattern]["targeted"] += 1
        else:
            missed.append(
                f"scenario {scenario_id} ({pattern}) missing {sorted(expected - found)}; saw {sorted(found)}"
            )

    total = len(scenarios)
    alert_rows = []
    alerts_total = 0
    fp_total = 0
    for rule_name, alerts, true_positives in by_rule:
        false_positives = alerts - true_positives
        alerts_total += alerts
        fp_total += false_positives
        precision = true_positives / alerts if alerts else 0
        alert_rows.append(
            (rule_name, alerts, true_positives, false_positives, precision)
        )
    fpr_lines = []
    for subject_type, benign_flagged, benign_total in fpr_by_subject:
        rate = f"{benign_flagged / benign_total:.2%}" if benign_total else "N/A"
        fpr_lines.append(
            f"{subject_type.capitalize()} false-positive rate: "
            f"{benign_flagged}/{benign_total} = {rate}"
        )

    lines = [
        f"Planted fraud scenarios: {total}",
        "",
        "| Pattern | Planted | Detected by expected rules |",
        "| --- | ---: | ---: |",
    ]
    for pattern in EXPECTED_RULES:
        stats = by_pattern[pattern]
        lines.append(f"| {pattern} | {stats['n']} | {stats['targeted']} |")
    lines.extend(
        [
            "",
            f"Scenario detection rate (any alert on a member): {detected_any}/{total} = {detected_any / total:.1%}",
            f"Scenario detection rate (every expected rule fired): {detected_targeted}/{total} = {detected_targeted / total:.1%}",
            f"Alerts: {alerts_total}. Alerts on benign subjects: {fp_total}.",
            *fpr_lines,
            f"Shared-device alerts on benign multi-account devices: {benign_hits}.",
            "",
            "A false positive is an alert whose account or device is not a member of a planted fraud scenario. Benign device sharing is recorded in ground_truth and is not treated as fraud.",
            "",
            "| Rule | Alerts | True positives | False positives | Precision |",
            "| --- | ---: | ---: | ---: | ---: |",
        ]
    )
    for rule_name, alerts, true_positives, false_positives, precision in alert_rows:
        lines.append(
            f"| {rule_name} | {alerts} | {true_positives} | {false_positives} | {precision:.1%} |"
        )
    if missed:
        lines.extend(["", "Missed scenarios:"] + [f"- {item}" for item in missed])
    report = "\n".join(lines)
    print(report)
    if missed or fp_total or benign_hits:
        raise SystemExit("Evaluation failed: a planted scenario was missed or a false positive was raised.")
    if planted != {pattern: stats["n"] for pattern, stats in by_pattern.items()}:
        raise SystemExit(f"Planted pattern counts did not match the generator: {planted}")
    return report


if __name__ == "__main__":
    main()
