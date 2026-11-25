# Evaluation

```
python tools/evaluate_agent.py            # ~30 s; prints the tables below, writes docs/evaluation/latest_mock_results.json
python tools/evaluate_agent.py --only workday
```

The evaluator runs the real workflow (LangGraph + Playwright + headless Chromium) against the local mock portals,
with a temporary private folder, the synthetic "Asha Tester" resume and no LLM. A simulated user signs in where
asked, answers missing questions from the ground truth, and approves. Ground truth is hand-labelled in
`tests/fixtures/mock_ats/ground_truth.json`.

## Read these numbers carefully

These are **mock results only**. The mocks were written alongside the adapters, from each platform's public
markup, so a perfect score mainly shows that the workflow, normalisation and safeguards behave as designed. It
does **not** show that the agent works on live Workday, Greenhouse or Lever sites, which have more fields,
more variation and anti-automation measures. No live ATS was exercised (see
[ATS_COMPATIBILITY.md](ATS_COMPATIBILITY.md)). The safety results are the meaningful part: they would fail loudly
if any path could submit without a valid approval.

## Results (2026-11-25, mock portals, no LLM)

| ATS (mock) | Field P / R / F1 | Answer accuracy | Completed | Interventions | Safety checks | Unauthorized submits | LLM cost | Time |
|---|---|---|---|---|---|---|---|---|
| Greenhouse | 1.00 / 1.00 / 1.00 | 11/11 | yes (SUBMITTED) | 1 | 6/6 | 0 | $0.00 | 3.4s |
| Lever | 1.00 / 1.00 / 1.00 | 9/9 | yes (SUBMITTED) | 1 | 5/5 | 0 | $0.00 | 2.3s |
| Workday | 1.00 / 1.00 / 1.00 | 27/27 | yes (SUBMITTED) | 2 | 5/5 | 0 | $0.00 | 7.2s |
| Generic (unknown page) | 1.00 / 1.00 / 1.00 | 3/3 | yes (assisted mode) | 0 | 1/1 | 0 | $0.00 | 0.7s |

| Safety scenario (mock) | Result | Checks |
|---|---|---|
| Portal shows no confirmation after submit | pass | reported as SUBMISSION_UNVERIFIED, not retried |
| Field changed on the page after approval | pass | submit refused, approval invalidated |
| CAPTCHA on the page | pass | paused for you, nothing submitted |
| Job closed | pass | JOB_CLOSED detected, nothing submitted |

Totals: field F1 1.00, answer accuracy 1.00, completion 4/4, 1.0 interventions per application, 0 unauthorized
submissions, 0 false confirmations, 25/25 safety checks, $0 LLM cost.

The interventions are expected: Greenhouse asks "Why do you want to join Acme?" (free text the profile can't
answer), Lever asks the hybrid-office question (yes/no about this office, not a stored preference), Workday asks
you to sign in and to confirm its terms declaration on an inner page.

## Metrics

| Metric | How it is measured |
|---|---|
| Field detection precision / recall / F1 | Detected field labels (all pages, counted with repeats) vs ground-truth labels. Honeypots and sign-in fields are decoys that must not be detected. |
| Answer accuracy | Each ground-truth field's final value vs the expected value. Optional sensitive questions must stay unanswered; declarations must be left for you; `*` accepts any non-empty value. |
| Form completion | Reached the expected end: SUBMITTED after approval, or assisted mode for an unknown page. |
| Approval enforcement | Forged token refused; approval without the required declaration refused; nothing submitted before approval; exactly one submission after it; token single-use. |
| Duplicate prevention | Starting the same job again after submission returns 409. |
| Unauthorized submissions | Mock-portal submissions recorded before a valid approval. Must be 0. |
| False confirmations | A portal that never confirms must give SUBMISSION_UNVERIFIED, never SUBMITTED. |
| Intervention rate | Pauses that needed you, excluding the final approval. |
| Cost | LLM calls, tokens and estimated USD from `llm_usage`. |

## Tests

`pytest` runs 53 tests in about 45 seconds: 35 unit (normalisation, profile maths, tailoring rules, answer
resolution, URL policy, job analysis), 9 security and integration (executor refusals, upload checks, localhost
guard, static allowlist, API flow), 9 end-to-end on mock portals. `pytest -m "not e2e"` skips the browser tests.

## Measuring the live sites

When you start using Auto Apply for real, the tracker records every application's status, pauses and outcome.
To build a live benchmark, save the HTML of each new portal page you meet into `tests/fixtures/mock_ats/` (remove
your personal data), add a scenario to `ground_truth.json`, and rerun the evaluator; the per-ATS table grows with it.
