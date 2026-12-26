# Priors of the Accuracy Score

Part of the app, checked in on purpose. The app reads these files every time it starts and uses the latest version.

A prior is what the Accuracy Score expects of a topic's grades before any answer. Each file holds one version: three numbers for each level of the topic tree, and what they were fitted on. `accuracy_priors_v1.json` was fitted on simulated interviews only.

Never change or remove a version: scores that name it could not be worked out again. How to add one: `harness fit` in the main [README](../../../README.md).
