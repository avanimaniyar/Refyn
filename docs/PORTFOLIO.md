# Refyn portfolio notes

## 90-second demo

Use a local workspace with synthetic Housing prices and Customer records already imported. Start on Housing. Keep the [screenshots](../README.md) available if the demo service is cold.

| Time | Action and narration |
| --- | --- |
| 0–10 s | Show Housing Overview. “How much does one sale change the relationship between floor area and price?” |
| 10–30 s | Open Analytics → Sensitivity. Choose floor area and sale price. Point to Pearson rising from 0.30 to 0.91 while Spearman stays near 0.91. |
| 30–40 s | Point to 221 versus 220 pairs and the same active version. “I would investigate that sale before removing it.” |
| 40–55 s | Switch to Customer records. Open Data Quality and locate the two annual spend gaps. Show the evidence rows. |
| 55–75 s | Choose Clean → Missing values → Fill missing values → annual_spend → Median. Generate a preview. Expand statistical impact and compare the candidate with the original. |
| 75–85 s | Discard and point to V01. Open Export and show the available outputs. |
| 85–90 s | “The analyst can inspect the consequences before committing a change.” End the workspace after recording. |

## Résumé bullets

- Built and deployed a React, TypeScript and FastAPI data preparation studio with multi-dataset joins, reusable pipelines and version-bound cleaning previews.
- Implemented correlation sensitivity analysis and verified a synthetic case where excluding one of 221 pairs in simulation changed Pearson r from 0.300 to 0.909.
- Tested the release candidate with 326 backend and 81 frontend tests on Windows and exercised hosted imports, assessments, joins, exports and cleanup with synthetic fixtures.

## Interview prompts

**Why generate a candidate?** A real snapshot lets the same profiling logic measure changes before approval. The cost is extra temporary storage and computation. Expiry, quotas and base-version checks limit the lifetime and prevent stale publication.

**Why compare rank and linear correlation?** A large price can strongly affect covariance while changing few ranks. The Housing result demonstrates sensitivity. A decision to exclude a sale still needs domain evidence.

**Where does the design stop?** Anonymous temporary storage simplifies a demo but cannot guarantee durable recovery. SQL runs locally. ML readiness reports potential problems without fitting a model. For performance discussions, quote the fixture sizes and environment in the [testing notes](TESTING.md).
