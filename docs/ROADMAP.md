# Roadmap

Nothing here is implemented. Order reflects what most limits trustworthy use today.

## Next (hardening what exists)
1. Build and run the Docker stack in CI; fix what the first real build exposes.
2. Validate with a real local language model (GPU host): grounded-answer quality, citation fidelity, injection resistance beyond the stub.
3. Larger speech model and multilingual support behind the existing provider interface; diarisation; evaluation on consented, realistic recordings.
4. Semantic text embeddings (local model) alongside the lexical index; re-measure retrieval on a harder query set.
5. Per-file sandboxed parsing (separate unprivileged process, seccomp, no network) for images, PDFs and media.
6. Vault key rotation and re-encryption tooling; per-case data keys.
7. Shared rate-limit store; PostgreSQL row-level security as a second isolation layer.
8. Independent security assessment and remediation.

## Later (capability)
* Leads and tasks raised from findings (owner, due date, outcome), so nothing found is left unassigned.
* Tables inside PDFs (bank statements) read as records; running balances; flows across several accounts.
* A statement compared with records about the same matter (for example a denial of contact against a call log), as a separate low-trust class.
* A suggested reading order for someone joining a case.
* Evidence retention/deletion workflow with supervisor approval and custody records.
* Mailbox formats (.eml with attachments, .mbox, .pst) and archives with safe extraction. Plain-text e-mail is handled.
* Redaction and disclosure packages.
* Second and third synthetic cases authored by someone other than the detector author; blind evaluation; inter-reviewer agreement on findings.
* Paraphrase-level contradiction candidates using a local NLI model, shown as a separate, lower-trust class.
* SSO/OIDC, WebAuthn.
* Observability exporters (Prometheus, OpenTelemetry).
* Accessibility audit and remediation; localisation.

## Will not be built
Biometric identification · person re-identification or tracking · guilt, risk or propensity scoring · deception or emotion inference ·
arrest or charging recommendations · covert collection or any outbound data transfer by default.
