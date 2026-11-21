-- Highest-scoring open alerts, across accounts and devices.

select
    alert_id,
    rule_name,
    subject_type,
    subject_id,
    score,
    window_start,
    window_end,
    evidence
from alerts
order by score desc, alert_id
limit 50;
