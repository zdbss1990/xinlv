# Phase 1.1 — Live DeepSeek Acceptance Report v1.0

Date: 2026-12-04  
Repository: `zdbss1990/xinlv`  
Branch: `workspace-integration`  
Acceptance harness commit: `c4bb0b3441ef7a551ff3ddcdf34c7dc8855a948f`

## 1. Executive result

**LIVE MODEL ACCEPTANCE: PASS for the synthetic end-to-end fixture.**

GitHub Actions executed a real request against the configured DeepSeek OpenAI-compatible endpoint. The Actions log masked the configured API key and endpoint values. The test exercised the application's real rewrite route and real `rewrite_candidate → model_reply → model_gateway` path; it did not mock the model call.

Live workflow run:  
https://github.com/zdbss1990/xinlv/actions/runs/47343042408

Quality gates run:  
https://github.com/zdbss1990/xinlv/actions/runs/47343042422

## 2. Secret/configuration verification

The workflow received non-empty values for the configured GitHub Actions environment variables:
- `XINGLV_MODEL_API_KEY` (value never printed)
- `XINGLV_MODEL_BASE_URL` (value never printed)
- `XINGLV_MODEL_NAME` (masked in Actions logs)
- Provider default/fallback: DeepSeek-compatible endpoint

The job log displayed the key and endpoint as GitHub-masked values. No credential was written to the repository or test artifact.

## 3. Real end-to-end test performed

Test:
`tests.model_acceptance.LiveModelAcceptance.test_real_rewrite_suggestion_apply_and_original_pdf_immutability`

Input:
- A generated synthetic Chinese PDF resume fixture.
- Company: 星河科技有限公司.
- Role: Python开发工程师.
- Period: 2021.03–2024.06.
- Source statements mention Python, FastAPI, SQLite and workflow optimization.
- No user-owned resume was uploaded to the provider.

Actual path:
1. Upload synthetic PDF through `/api/uploads`.
2. Resolve the business section through `/api/rewrite/{session}/sources/{source}`.
3. Create a rewrite run using the real API.
4. Execute actual model inference through the configured DeepSeek endpoint.
5. Parse the model response into the existing strict Candidate schema.
6. Validate every Evidence quote against the selected original section using the existing strict substring rule.
7. Persist Suggestion.
8. Apply Suggestion through the real command endpoint.
9. Fetch the original PDF and compare SHA-256.

## 4. Actual result

- Test count: 1
- Passed: 1
- Failed: 0
- Errors: 0
- Runtime: 1.825 seconds
- Live workflow conclusion: success
- Quality Gates workflow conclusion: success

Trace ID: `7c08eae9c94347b1809d0f68793d1a26`  
Rewrite Run ID: `7cdeb37c1e134701a5d69073bed4d6b7`  
Original PDF SHA-256 before/after:  
`c30d97854cbe9c7ced8d6286917f4b477567b3738cc9ee1c6af2cb22ef570d9c`

The test emitted:
`LIVE_MODEL_ACCEPTANCE=PASS provider=deepseek ...`

## 5. Harness debugging history

Two earlier harness executions failed before reaching model inference:
- First: the fixture upload omitted the required `Idempotency-Key` header.
- Second: the fixture selector searched only section body text; the parser represented the company heading in the section title.

Both were harness defects, not provider failures. The test was corrected and the successful run above reached the real model call and completed Apply.

## 6. CI quality gates

On the same final acceptance-harness commit:
- Frontend typecheck/build/tests: PASS.
- Backend compile and unit tests: PASS.

Run:  
https://github.com/zdbss1990/xinlv/actions/runs/47343042422

## 7. Scope and limitations — do not overclaim

This result proves that, for the synthetic Chinese work-experience fixture and the currently configured DeepSeek model:
- the configured API credentials are accepted;
- the provider returns content that the current Candidate parser accepts;
- the returned Evidence passes the current exact-substring validation;
- a Suggestion can be saved and applied;
- the original PDF bytes remain unchanged.

This result does **not** prove:
- that the historical failing Zhang Yao run `22674b9dfb534fe5b0e4ad0dcbde5392` is fixed;
- that all five previously failing real-world samples now pass;
- that every resume layout, section type, long context, or provider output shape is handled;
- that JSON Schema Structured Outputs is supported or being used;
- that a bounded repair retry has been implemented;
- that detailed per-field Candidate/Evidence failure diagnostics have been added.

The historical run's original provider response and full application trace were not available in the GitHub Actions logs inspected for this task. Its exact original failure cause remains **UNCONFIRMED**.

## 8. Phase 1.1 implementation status

| Item | Status |
|---|---|
| Live DeepSeek integration harness | Implemented and tested |
| GitHub Actions secret injection | Implemented; presence verified without printing values |
| Real model inference | Tested successfully on synthetic fixture |
| Candidate strict schema | Existing validation exercised successfully |
| Evidence exact substring validation | Existing validation exercised successfully |
| Suggestion persistence | Tested successfully |
| Apply/version write | Tested successfully |
| Original PDF SHA-256 invariant | Tested successfully |
| Candidate failure taxonomy | Not implemented |
| Structured-output capability detection | Not implemented |
| Bounded correction retry | Not implemented |
| Expanded deterministic output protocol tests | Not implemented |
| Historical Zhang Yao failure root cause | Unconfirmed |
| Five historical failed samples regression | Not tested |

## 9. Files added/changed

- `backend/tests/model_acceptance.py` — opt-in live end-to-end acceptance test using a synthetic PDF and the real configured provider.
- `.github/workflows/live-model-acceptance.yml` — manual and acceptance-harness-change workflow; secrets are injected via environment variables and are not printed.

## 10. Re-run

Manual run:
GitHub → Actions → Live DeepSeek Acceptance → Run workflow → branch `workspace-integration`.

The workflow uploads a short-lived (7-day) diagnostic log artifact and writes a safe summary. It does not upload the resume or raw model response.

Local run (from `backend`, with environment variables already configured):
`python -m unittest tests.model_acceptance -v`

