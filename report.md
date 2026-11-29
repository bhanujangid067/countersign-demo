# Countersign audit report

Records: 10  
Chain check: intact  
Chain head: `8bf1c433c05347d3d5fb9c579127e919c00335c63e502960c06deade724b0be3`

Compare the chain head with the copy kept in write-once storage. If they differ, the ledger has been rewritten.

| Date (UTC) | Pull request | Commit | Verdict | Wrong / replayed | Too much sent | Signed off by | Reason |
|---|---|---|---|---:|---:|---|---|
| 2026-11-29 14:49 | 5 | `8fee518` | stopped | 7 / 4,180 | ₹0.00 | — | — |
| 2026-11-29 15:27 | 17 | `756cb8d` | all clear | 0 / 4,180 | ₹0.00 | — | — |
| 2026-11-29 15:41 | 18 | `73385db` | all clear | 0 / 4,180 | ₹0.00 | — | — |
| 2026-11-29 16:40 | 19 | `08c4345` | all clear | 0 / 4,180 | ₹0.00 | — | — |
| 2026-11-29 16:52 | 20 | `80bfd4c` | all clear | 0 / 4,180 | ₹0.00 | — | — |
| 2026-11-29 17:44 | 20 | `128ca74` | all clear | 0 / 4,180 | ₹0.00 | — | — |
| 2026-11-29 18:05 | 20 | `b6b20b3` | all clear | 0 / 4,180 | ₹0.00 | — | — |
| 2026-11-29 18:10 | 20 | `4eccf4c` | all clear | 0 / 4,180 | ₹0.00 | — | — |
| 2026-11-29 18:11 | 20 | `9853141` | all clear | 0 / 4,180 | ₹0.00 | — | — |
| 2026-11-29 18:16 | 20 | `30b4d1a` | all clear | 0 / 4,180 | ₹0.00 | — | — |

## Evidence used by the latest decision

| Input | File | SHA-256 |
|---|---|---|
| config | `countersign.yaml` | `a06e06585e4ed3b4…` |
| rules | `countersign/rules.yaml` | `739b6aeef4206bc8…` |
| money_bug_library | `countersign/library/money_bugs.yaml` | `3545076ffaa917c9…` |
| replay_data | `data/refunds_last_week.csv` | `924d670eff35d601…` |
| gateway_log | `data/gateway_log.jsonl` | `6e67e781b473983d…` |
| pack:india | `countersign/packs/india.yaml` | `5df3fa00ec6b518d…` |

Each record also holds the full rules, results and examples; see the ledger file.
