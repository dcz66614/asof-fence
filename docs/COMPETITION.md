# Related point-in-time tools

## Closest neighbour

AhaSignals Point-in-Time Input Checker is a public MIT tool that checks
declared financial feature inputs locally and offline before a backtest.
It walks a supplied source and derived dependency graph, checks clocks such
as `acceptedAt`, `observedAt` and `computedAt`, and reports dependency paths.
Its results distinguish passing, failing, and unknown evidence
(PASS / FAIL / UNKNOWN). AhaSignals also publishes `ahasignals-pit` on
PyPI for related point-in-time financial fact selection. The comparison
below uses the published interfaces and examples.
[Point-in-time financial data research](https://ahasignals.com/research/point-in-time-financial-data/)
· [PyPI package](https://pypi.org/project/ahasignals-pit/0.3.0/)

| Capability | AhaSignals public documentation | AsOfFence |
|---|---|---|
| External dependency-graph import | Supported through a user-supplied JSON graph | Imports a feature manifest and actual lineage |
| Shortest witness path | Dependency paths are documented. Shortest-path selection is unconfirmed. | Breadth-first search with deterministic tie-breaking |
| Cross-asset consumer isolation | Consumer asset and universe membership checks are unconfirmed. | Checks the consumer against the decision asset and the source against its declared scope |
| Full revision-chain replay | Cutoff-based fact selection is documented. Full explicit-chain replay is unconfirmed. | Selects visible versions and checks explicit supersession for late revisions. Full-chain collapse is outside the selector's scope. |
| Agent access-list verification | A consumption-gate example passes checked data to a research function. Historical agent access-list audit is unconfirmed. | Checks supplied access windows and returned record IDs against effective availability |

AsOfFence is an independent auditor. Its positioning rests on the combination
of these implemented checks and parity with a separately implemented oracle.
Individual capabilities have precedents.
[AsOfFence verification](../README.md#verification-spec-100-12)

## Other neighbours

- **PITROVE** is a production-scale PIT factor engine described in SSRN
  7016199. It demonstrates that PIT factor computation is established work.
  [PITROVE paper](https://ssrn.com/abstract=7016199)
- **auditbacktest 1.0.0**, released 2026-12-04, runs adjacent backtest checks
  including future-data perturbation, execution delay and static leakage scans.
  [PyPI release](https://pypi.org/project/auditbacktest/1.0.0/)
- **splitwitness 0.2.2**, the latest version listed on PyPI at review time,
  audits declared cross-split links and excludes temporal leakage from its scope.
  [PyPI release](https://pypi.org/project/splitwitness/0.2.2/)
- **Freqtrade issue #11596** reported a potential lookahead problem and closed
  without a linked fix PR or a confirmed defect.
  [Issue #11596](https://github.com/freqtrade/freqtrade/issues/11596)
- **TradingAgents** has point-in-time handling in the v1.0 series, including
  cutoff-aware historical data and memory. AsOfFence can independently audit
  supplied evidence from such systems.
  [TradingAgents releases](https://github.com/TauricResearch/TradingAgents/releases)
  · [Memory cutoff implementation](https://github.com/TauricResearch/TradingAgents/commit/8db41f6bca3c4ab2c9b89df62a55cf776e900e8c)
