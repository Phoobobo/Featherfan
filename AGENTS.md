# Featherfan development

Chuanmen is stateless. Pane addresses are operator-supplied. Every runtime operation must be scoped to an explicitly authorized target. Zhangluo owns order state, plans, revision checks and delivery receipts. Shaohua owns the Dots messaging port. Keep each module usable independently.

## Checks

Use the explicit checks in ci/check.sh. Never run tests/run.sh, lock, kill, concurrency, capacity or fault probes or recreate them on another host. Do not run install.sh, uninstall.sh, plugin links, change default CLIs or production bridge/state, read or transfer credentials, or operate on other sessions. For Mac acceptance use a fresh temporary directory, dedicated configuration and only new explicit targets.

## pstack with Codex

Use the large budget. Role and effort choices for new project sessions:

| Role | Model and effort |
| --- | --- |
| feature, refactoring | gpt-6.2-astra, xhigh |
| bug-fix | gpt-6.2-astra, xhigh |
| perf-issue | gpt-6.2-astra, xhigh |
| hillclimb | gpt-6.2-astra, xhigh |
| judgment and prose | gpt-6.2-astra, xhigh |
| arena runners | gpt-6.2-astra high, gpt-6.2-sol high |
| arena cross-judge pool | empty; no second vendor configured |
| swarm workers | gpt-6.2-sol, high |
| interrogate reviewers | gpt-6.2-astra high, gpt-6.2-sol high |

Keep each worker's edits within its assigned files. Use the official GitHub PR path. Explain motivation and verification in commits and PRs and include an Agent-Session trailer in agent commits.
