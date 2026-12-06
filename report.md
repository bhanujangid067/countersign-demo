# Countersign audit report

Records: 30  
Chain check: intact  
Chain head: `7cd621fc64a62d3d0840bef47282274f6140e6015fddfe554fac10fadf5d8d91`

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
| 2026-11-29 18:24 | 20 | `bfb4a14` | all clear | 0 / 4,180 | ₹0.00 | — | — |
| 2026-11-29 18:27 | 20 | `e2d066d` | all clear | 0 / 4,180 | ₹0.00 | — | — |
| 2026-11-29 18:31 | 20 | `9adacc1` | all clear | 0 / 4,180 | ₹0.00 | — | — |
| 2026-11-29 18:33 | 20 | `a947172` | all clear | 0 / 4,180 | ₹0.00 | — | — |
| 2026-11-29 18:38 | 20 | `cf8e249` | all clear | 0 / 4,180 | ₹0.00 | — | — |
| 2026-11-29 18:43 | 20 | `72acfee` | all clear | 0 / 4,180 | ₹0.00 | — | — |
| 2026-11-29 18:48 | 20 | `60a6270` | all clear | 0 / 4,180 | ₹0.00 | — | — |
| 2026-11-30 06:44 | 21 | `224f596` | all clear | 0 / 4,180 | ₹0.00 | — | — |
| 2026-11-30 10:11 | 22 | `df01b5b` | all clear | 0 / 4,180 | ₹0.00 | — | — |
| 2026-11-30 10:24 | 23 | `3b0800e` | all clear | 0 / 4,180 | ₹0.00 | — | — |
| 2026-12-01 05:24 | 25 | `e792261` | all clear | 0 / 4,180 | ₹0.00 | — | — |
| 2026-12-01 05:30 | 27 | `0cefec6` | all clear | 0 / 4,180 | ₹0.00 | — | — |
| 2026-12-01 05:32 | 27 | `271e363` | all clear | 0 / 4,180 | ₹0.00 | — | — |
| 2026-12-01 05:44 | 28 | `e345bf6` | all clear | 0 / 4,180 | ₹0.00 | — | — |
| 2026-12-01 05:51 | 29 | `1817a09` | all clear | 0 / 4,180 | ₹0.00 | — | — |
| 2026-12-01 05:56 | 30 | `8b914e6` | all clear | 0 / 4,180 | ₹0.00 | — | — |
| 2026-12-01 11:47 | 32 | `bc1ff5c` | all clear | 0 / 4,180 | ₹0.00 | — | — |
| 2026-12-01 12:44 | 32 | `7662d8f` | all clear | 0 / 4,180 | ₹0.00 | — | — |
| 2026-12-01 13:24 | 33 | `6d3d342` | all clear | 0 / 4,180 | ₹0.00 | — | — |
| 2026-12-06 10:07 | 34 | `6fbc451` | all clear | 0 / 4,180 | ₹0.00 | — | — |

## Evidence used by the latest decision

| Input | File | SHA-256 |
|---|---|---|
| config | `countersign.yaml` | `a06e06585e4ed3b4…` |
| rules | `countersign/rules.yaml` | `ce1d2db5fafb14da…` |
| money_bug_library | `countersign/library/money_bugs.yaml` | `3545076ffaa917c9…` |
| replay_data | `data/refunds_last_week.csv` | `924d670eff35d601…` |
| gateway_log | `data/gateway_log.jsonl` | `6e67e781b473983d…` |
| pack:india | `countersign/packs/india.yaml` | `5df3fa00ec6b518d…` |

Each record also holds the full rules, results and examples; see the ledger file.
