# Synthetic agent laboratory — stage 0

One fixed, deterministic handoff on public synthetic data. No external models, API credentials, private repositories, arbitrary command execution, third-party actions, automatic merge, scheduled runs, or paid runners.

The designated control issue is #1. The sole command is /lab LAB-0001 from the owner. The three jobs reserve the task, run a deterministic check without repository permissions, and publish a fixed result. No free-form issue content is executed. All jobs use the exact default-branch event revision. The bot ledger is a pilot mechanism, not tamper-proof storage; unresolved claims fail closed. Do not edit or delete ledger comments. Concurrency is not a guaranteed FIFO queue.

Run offline: python3 -m unittest -q test_smoke (10 tests).

Emergency stop: disable the workflow, cancel active runs. LAB_STOP=1 blocks new runs but is not a reliable kill switch for an active run.

Stage 1 (not deployed): external model adapter, with separate review and explicit lab-only credential authorization after successful live smoke. The full offline package is not yet installed. Do not grant the models access to any repository or shell.
