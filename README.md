# TACR

Transport-Agnostic Chunking and Reconstruction defines a receiver-driven protocol
for reconstructing binary objects over application-provided communication.

- [Application integration guide](docs/INTEGRATION.md)
- [Release-readiness report, 0.1.0-alpha.1](docs/RELEASE_0.1.0-alpha.1.md)
- [Current specification package](spec/v1/README.md) (V1 Draft 2, not frozen)
- [Python implementation](implementations/python/README.md) and
  [Kotlin/JVM implementation](implementations/kotlin/README.md)
- [Cross-language interoperability qualification](implementations/interop/QUALIFICATION.md)
- [Implementations overview and history](implementations/README.md)
- [Independent audit and review evidence](audits/README.md)
- [Design decisions and finding register](decisions/)

Draft 1 is preserved at commit `798a369fd203060de32c22303a936020a930b6ca`.

External AI Agent Invocation

Do not launch additional AI coding agents, model subprocesses, external inference sessions, or other potentially billable AI services without explicit owner authorization.

When another agent has already been assigned to a project, coordinate through the established communication mechanism rather than launching a replacement or additional instance.

If an additional independent reviewer would materially improve confidence, document the proposed assignment and request authorization.

Ordinary non-AI subprocesses, test runners, compilers, static analyzers, and deterministic validation tools remain authorized within the assigned scope.
