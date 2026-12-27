# Calibrations of the Accuracy Score

Part of the app, checked in on purpose. The app reads these files every time it starts and uses the latest version that was fitted for the priors in use.

A calibration corrects the chance worked out for a topic to how often such chances turned out right. Each file holds one version: its steps, and what they were fitted on. A chance from one `start` up to the next becomes the `chance` of that step. All were fitted on simulated interviews of the `adaptive` policy only: `accuracy_calibration_v1.json` with priors `v1` and the scoring rule from before a skipped question counted as wrong, so it can no longer be used, and `accuracy_calibration_v2.json` with priors `v2`.

Never change or remove a version: scores that name it could not be worked out again. How to add one: `harness calibrate` in the main [README](../../../README.md).
