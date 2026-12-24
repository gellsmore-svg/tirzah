# Current direction

24 December 2026. This replaces every earlier tranche, which is in [`docs/history/`](docs/history).

- Work on lasting persistence is in progress: [#94](https://github.com/gellsmore-svg/tirzah/pull/94) adds a semantic ledger, [#97](https://github.com/gellsmore-svg/tirzah/pull/97) makes a
  portable record log authoritative and its index rebuildable, and [#95](https://github.com/gellsmore-svg/tirzah/pull/95) raises the cap on the JSON snapshot.
  Jethro is the first consumer. Leave that design to those pull requests, and bring needs to them as requirements.
- [#93](https://github.com/gellsmore-svg/tirzah/pull/93) verifies the grounds of relationships and is separate.
- Issues #72 and #77 cover the accuracy of definition-drift detection.
- The product model is an open proposal, and its canonical records hold no Intent yet.

## Who uses this

It is a product in its own right. In the Digital Mind programme it is used by [Abigail](https://github.com/gellsmore-svg/Abigail), which develops understanding,
and it may be used by [Jethro](https://github.com/gellsmore-svg/Jethro), which represents and relates tasks. Several people and assistants work at once, so check the open
pull requests first and do not build something twice. Take up a change when a real use shows the need, and keep it general.

Each consumer names the exact revision it runs: [Abigail's](https://github.com/gellsmore-svg/Abigail/blob/main/src/abigail/data/suppliers.json),
[Jethro's](https://github.com/gellsmore-svg/Jethro/blob/main/suppliers.lock.json). Changing `main` here does not change them.
