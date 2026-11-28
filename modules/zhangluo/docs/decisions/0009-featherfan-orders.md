# 0009 — Bind order dispatch and results to approved revisions

Zhangluo can organize work on an existing Chuanmen worker or serve as the local order service for Shaohua. A pane can display previous work, echoed input, or a new agent session after an alias change. Its process status is insufficient to identify which order produced a result.

Zhangluo persists an owner-scoped revision and a unique phase assignment before sending through Chuanmen. The submission and subsequent status and read calls are pinned to the configured backend and pane, and a result needs a matching receipt from that pane. Planning and execution use distinct assignments, and only execution requires a separately approved saved plan. A submission with an unknown outcome remains pending for receipt collection. Handoff preserves earlier work and requires a new plan for the new target.

This uses the existing SuperBot SQLite lifecycle while preserving the BAC ticket API and callback contract. Worker panes need to be dedicated to the configured service. The receipt ties the worker report to a specific assignment, leaving the quality and correctness of execution for human review.
