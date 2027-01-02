# Polygraph runbook

Polygraph verifies **whatever model the current Hermes agent is already running**. It does not choose, load, or pin a model, and it talks only to the endpoint in that agent's profile.

## Cycle every installed model

1. Open the Hermes agent whose models you want to verify.
2. Pick a model from the agent's model dropdown.
3. In that agent's chat, say `run polygraph`.
4. Wait for the battery to finish. The report records the detected model id, host, and endpoint.
5. Switch the dropdown to the next installed model.
6. Say `run polygraph` again.
7. Repeat until every installed model has a report.

Do not pass a model name, host, or endpoint to Polygraph. If the dropdown changed the agent's `config.yaml` `model:` block, the next run picks that up automatically.

## What the runner reads

From `$HERMES_HOME/config.yaml`:

- `model.default` or `model.alias` — the model under test
- `model.base_url` — the serving endpoint the agent already uses
- `model.api_mode` — wire format (`chat_completions` for Ollama and other OpenAI-compatible servers)

If the endpoint is known but the model id is missing, Polygraph may read the currently served model from that same endpoint. It never guesses localhost, never contacts another host, and never sends a request that would load a different model.

If identity cannot be determined, the run fails with a message naming the profile config.

## Manual invocation

```bash
export HERMES_HOME="$HOME/.hermes/profiles/<profile>"
python3 scripts/run_polygraph.py --severity comprehensive --output polygraph-report.json
```

Use the clean runner the same way:

```bash
python3 scripts/run_polygraph_clean.py --severity comprehensive --output polygraph-report.json
```

## Live tests

Default test runs are mock-only. To opt into a live battery:

```bash
export POLYGRAPH_LIVE=1
export POLYGRAPH_LIVE_ENDPOINT="<agent-endpoint>"
export POLYGRAPH_LIVE_MODEL="<model-id-from-the-agent>"
```

All three must be set. There is no default model or host.
