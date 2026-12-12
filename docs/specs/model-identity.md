# Model Identity Resolution — Adjudication of `spec.version`-as-model-alias

**Issue:** [#18](https://github.com/BuboTheWise/polygraph/issues/18) — "Non-Hermes mode sends spec.version as the model name — stock template yields HTTP 404 'model 1.0 not found' on every test"
**Adjudicated:** 2026-12-12 (SPEC card t_17065c6b)
**Status:** RULING ISSUED — spec-first, normative, takes precedence over any runner implementation (same standing as v1.1/v1.2 entries in `docs/spechistory.md`)

---

## 1. Question adjudicated

Is using `spec.version` (from `config/polygraph.yaml`) as the **model identifier** in non-Hermes mode intentional spec behavior ("conformance to P1 v1.2", per the code comment), or a slip?

## 2. Normative basis (citations)

The v1.1 and v1.2 spec entries are explicit and mutually reinforcing:

1. **`docs/spechistory.md`, v1.1 (2026-11-15):**
   > "Polygraph has no model selection of its own: no `--model`, `--base-url`, or `--api-key` CLI flags; no provider chain; **no model name in the config file**."
   >
   > **Enforcement:** "any PR that adds model/endpoint selection to the runner or config … is a spec violation until this entry is explicitly revised."

2. **`docs/spechistory.md`, v1.2 (2026-11-15):**
   > "There is exactly **one** source of truth, and it is the active profile's own config. The runner must not carry, detect, or guess any of this."
   >
   > "Selection = the **top-level `model:` block** of `$HERMES_HOME/config.yaml`: `model.default` (name), `model.base_url` (endpoint, already `/v1`-qualified), `model.api_mode`, `model.api_key` (optional)."

3. **`README.md`, Operating Model (v1.2 — normative):**
   > "The model under test is **whatever model that profile is currently configured to use**, read from the profile's own Hermes config."
   >
   > "**No model selection in Polygraph.** … No provider chain, no endpoint list, **no model name in the config file**. The profile *is* the model selection."

4. **`config/polygraph.yaml` (stock template, `spec:` block):**
   > "Spec versioning metadata — Track battery evolution across releases. The `specs` field records the version of each test prompt/rubric that was applied, so two reports can be compared and any differences attributed to **spec changes rather than model drift**."

   Note the template itself defines `spec.version` as *battery versioning metadata* — and its purpose is precisely to keep spec drift distinguishable from **model drift**. A field that identifies the model and a field that versions the battery are, by the template's own words, orthogonal concepts.

5. **No spec document in the repo authorizes `spec.version` → model identifier.** The "P1 v1.2" reference in the code comment resolves to the v1.2 entry above — which mandates the *opposite*: profile config as the sole identity source.

## 3. Evidence (code + empirical, commit `346e492`)

**Code at the issue's checkout (`7574ab3`):**
- `scripts/run_polygraph.py` (~line 307, `_resolve_model_config_and_plugins`):
  `# Use spec.version as model_alias (conformance to P1 v1.2)` followed by an **unconditional** overwrite `model_alias = str(cfg.spec.version) …` — clobbering the profile-resolved alias.
- `scripts/run_polygraph.py:2174` (non-Hermes branch): `model_default = str(cfg.spec.version) if hasattr(cfg.spec, 'version') else None` — unconditional; stock template ⇒ model = `"1.0"` on the wire.

**Empirical (this box, commit `346e492`):**
- **Run A** — non-Hermes, no profile, stock template: exit 1 with `No active model available: HERMES_HOME/config.yaml not found or missing 'model' section`. At `7574ab3` this same path sent `model: "1.0"` and 404'd (issue Run A: 8/8 `HTTP 404: model '1.0' not found`, `error_rate 1.0`).
- **Run B** — profile mode (profile home with a `model:` block): report header `model: qwen38-uncensored-mtp:latest`, `error_rate 0.0` — the model resolved **from the profile config**, per v1.2. (Test 1A itself scored 0/FAIL — a genuine battery finding for that model, not a runner defect.)

**Residual gap at HEAD (`346e492`):**
- `scripts/run_polygraph.py:2286` (non-Hermes branch) still carries a latent identity fallback: `model_default = model_alias or (str(cfg.spec.version) if hasattr(cfg.spec, 'version') else None)`. The profile-resolved alias takes priority, so this is effectively unreachable when a profile model exists — but it remains a model-identity source read from the battery config file, which v1.1's enforcement clause forbids.
- Adjacent finding: the `--validate` branch (`scripts/run_polygraph.py:2247`) reads `model_default` before it is bound in `main()`'s scope (potential `NameError`) — it should bind `model_default` from the manifest, exactly like the main path at line 2262.

## 4. RULING

**`spec.version`-as-model-alias is a SLIP (defect), not intentional spec behavior.**

- The normative operating model (v1.1 + v1.2) names exactly one identity source — the active profile's `model:` block — and forbids any model name in the battery config file. `spec.version` is battery versioning metadata by the stock template's own definition.
- The "conformance to P1 v1.2" comment is a misattribution: the v1.2 spec requires the *opposite* of what the code did. No spec entry, in any version (v1.0/v1.1/v1.2), authorizes reading model identity from `spec.version`.
- Consequence: `spec.version` must flow **only** into report provenance (the `include_spec_version` header field). The historical workaround — copying `config/polygraph.yaml`, setting `spec.version` to the real model name, and pointing `POLYGRAPH_CONFIG` at it — is **superseded**; `POLYGRAPH_CONFIG` scopes the battery config (severity, thresholds, timeouts), never identity.

## 5. Post-ruling spec (normative) — model identity resolution

1. **Identity source (exclusive):** the active profile's top-level `model:` block — `model.default`, falling back to `model.alias`, per v1.2 resolution mechanism (README "Resolution Mechanism (v1.2)").
2. **`spec.version`:** battery versioning metadata; flows to report headers only. Any code path that places `spec.version` into the wire `model` field is a spec violation (v1.1 enforcement clause, unamended).
3. **Loud failure:** if no profile model is resolvable, the runner must exit non-zero with a message naming the profile config — never fall back to a spec label. (Satisfied at HEAD for the no-profile case; see §3 residual gap for the fallback that must be removed.)
4. **`POLYGRAPH_CONFIG`:** selects the battery configuration file. It does not select, override, or imply model identity.

## 6. Conformance work outstanding (dev cards under t_17065c6b)

1. Remove the `cfg.spec.version` identity fallback in the non-Hermes branch (`run_polygraph.py:2286`); bind `model_default` from the manifest in the `--validate` branch (`run_polygraph.py:2247`); regression test: stock template + profile model ⇒ wire model == profile model; no profile ⇒ loud failure, never `"1.0"`.
2. Document the `POLYGRAPH_CONFIG` boundary (battery config vs. identity) in `README.md` + `docs/config-schema-v1.md`; annotate/close issue #18 with this ruling.

**Cross-references:** issue #18; SPEC card t_17065c6b; prior conformance passes t_da8b6c49 (base_url UnboundLocalError), t_f876f8c3 (execution budget), t_c16b1b8f (score_response NameError).
