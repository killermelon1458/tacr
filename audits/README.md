# Independent audit and review evidence

**Nature of these reviews.** Every audit and review in this directory is an
*AI-assisted independent technical review*: AI coding agents (OpenAI Codex and
Anthropic Claude), working under the project owner's direction in separate
repositories, checked the specification against each other's work and against
independently written tools. They are not formal third-party certification,
security audits or compliance attestations. Their findings and dispositions are
evidence for the engineering decisions recorded in
[`decisions/FINDING_RESOLUTIONS.md`](../decisions/FINDING_RESOLUTIONS.md). The
archived reports are kept verbatim; where later work superseded a statement,
the clarification is recorded there or below, not by editing the report.
Paths such as `~/git/tacr_codex` refer to the original local archives, which
are not published.

Provenance was re-verified on 2026-12-03 for 0.1.0-alpha.2. Every tracked
evidence file in the original audit repositories (Codex `audit/`, 11 files at
`f8b1343`; Claude `audit/`, 16 files at `8320f5a`) and in the Draft 2
reviewer repository (20 files at `19aeefc`, plus the two first-review tool
versions at `c7581c5`) is byte-identical to its copy here. Not imported: the
redundant Draft 1 specification snapshots and zip archives (Draft 1 is
canonical commit `798a369`) and the agents' local work-state notes.

The M6 cross-language reviews are kept with the interoperability evidence:
[REVIEW_CLAUDE.md](../implementations/interop/REVIEW_CLAUDE.md) and
[REVIEW_KOTLIN.md](../implementations/interop/REVIEW_KOTLIN.md).

- [Claude’s Draft 2 reviews and provenance](claude-draft2/README.md)

## Draft 1 audits

The directories mirror the committed `audit/` trees, including reports, fixtures,
tools and recorded results. The original extracted Draft 1 packages in both
repositories matched the canonical package byte for byte when imported.
Run historical tools using an extraction of canonical commit `798a369` as their
baseline, with the paths and commands in the corresponding reports.

| Evidence | Historical repository | Source commit |
| --- | --- | --- |
| [Codex](codex/AUDIT_REPORT.md) | `~/git/tacr_codex` (Git metadata in `.audit-git`) | `f8b1343679ea64906b141f07b127ee912981c99e` |
| [Claude](claude/AUDIT_REPORT.md) | `~/git/tacr_claude` | `8320f5a8a94853c79b61b1ccc73e11e1594de4c0` |
