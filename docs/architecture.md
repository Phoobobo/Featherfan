# Runtime boundaries

Chuanmen translates an operator-configured alias to an exact host target. Its inputs are an operation, the destination and, for sends, the text. A send returning successfully confirms terminal input delivery. Each call can run as a new process. The core needs neither a coordinator database nor a Dots subscription.

Zhangluo keeps the durable operator order. It records the proposed plan, revision, approval, current assignment, handoff and result. Its executor calls Chuanmen by argv. The worker's correlated response and the operator's final acceptance are separate facts. The older SuperBot/BAC executor is bundled as an optional path for workflows which create and watch managed agents.

Shaohua terminates the Dots protocol. Ordinary Bot-to-Dot messages use subscription and response identifiers. When explicitly enabled, assistant tools offer Chuanmen and Zhangluo through operator-defined scopes. Dots uses its own coordinator identity. Connector callers provide aliases and order IDs; the bridge binds local addresses and identity.

The checkout interface and installed Python CLI share the same client. All order writes go to the coordinator. `FEATHERFAN_ZHANGLUO_URL` selects its numeric loopback origin. Operator HTTP auth can be set with `SUPERBOT_TOKEN`. Optional bridge identity uses a separate credential. Never paste production credentials in commands, sample configs or verification records.

## Verification levels

Protocol tests exercise actual handlers and schemas with isolated dependencies. Install the three Python packages and Shaohua's dev extras in one virtual environment, run `npm ci --ignore-scripts` in the Zhangluo module, then run `sh ci/check.sh` at the repository root. GitHub Actions runs the same script on pull requests and pushes to `trunk` and `feat/**`. The workflow is in `.github/workflows/featherfan.yml`. Native Mac acceptance uses dedicated agent panes in the real runtimes and records the source revision. A live ChatGPT delivery requires a connected tunnel, a refreshed tool list, an active subscription and a reply from the Dot.
