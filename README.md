# Synthetic agent laboratory — stage 1

Public synthetic tasks only. No project data, private files, model tools, shell, automatic merges or paid runners. Stage 0 receipt remains in issue #1. Stage 1 has one dry task and four fixed live tasks, at most one claim per task. The workflow on the bootstrap branch runs only offline unit tests. Do not add a credential until offline and dry handoffs have succeeded.

Commands in issue #1: /lab LAB-DRY1, /lab LAB-0002 through /lab LAB-0005. The latter four are disabled unless repository variable LAB_LIVE equals 1. Dedicated unfunded OpenRouter account and repository secret LAB_OPENROUTER_KEY required. No payment method, no credits, no automatic top-up, no PAT. A key is sensitive even if the account is unfunded. Configure only in repository settings, not in comments or files.

Three jobs reserve, execute and publish. Only claim/publish get issue-write token; model step gets only its dedicated provider key, with no repo token supplied to its process. No third-party actions or packages. No provider response text is published or executed. The provider filter requests free fixed model IDs, zero max prices, no fallback and data_collection deny; availability and actual billing are not guaranteed. Missing/positive cost or malformed responses stop later requests. Dry run uses a fake transport only. GitHub comments are not tamper-proof; unresolved claims fail closed, do not edit/delete ledger. No automatic retries or FIFO guarantee.

Emergency stop: disable workflow, cancel active runs, revoke key at provider, remove secret, set LAB_LIVE=0 and LAB_STOP=1. Variables are not a reliable kill switch for a running job. No claim of production isolation or independent security audit. Code and workflow on main are trusted and repository writers could change them; audit writers and other workflows before adding a key. Never send private user/project data. Stage 1 is a benchmark, not a fully autonomous coding agent.

Tests: python3 -m unittest -v. Dry adapter test: python3 -c "import lab; assert lab.dry() == 'DRY_OK'". Stage 0 unit tests retained.
