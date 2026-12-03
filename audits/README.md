# Independent audit and review evidence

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
