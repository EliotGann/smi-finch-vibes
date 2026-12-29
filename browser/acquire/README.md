# Acquire workstation handoff

The tab and its domain tests are adapted from `smi-acquire-handoff-2026-12-03.patch`
(`EliotGann/smi-acquire`, `feat/queueserver-workstation`, `eee3501`, BSD-3-Clause).
The microscope YAML schema, subsampling and rotation-aware calibration follow
that checkout. For the SMI OAV PVA stream, Finch checks `Pva1:NDArrayPort`
before serving frames and restores a restart value of `PSA` to `TRANS1`.
Other unexpected routes are reported without changing them. Simulation objects are confined to tests. The sample record schema is
provided by `smi-plans` at the revision pinned in the browser Pixi environment.

See the [workstation guide](../README.md#acquire) for the ordinary launcher.
