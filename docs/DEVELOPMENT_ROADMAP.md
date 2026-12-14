# Development Roadmap

## Delivered (v1)

* Official-source ingestion (Federal Register, eCFR, RBI and SEBI RSS) with job logging, failure visibility,
  versioning by checksum, clause-level change detection and transparent severity.
* Regulation library of 28 tracked regulations (22 US CFR sections, 5 RBI directions, 1 SEBI framework) with
  version history and obligation extraction.
* Hybrid retrieval Copilot with validated citations, insufficient-evidence handling, injection defences,
  extractive mode and optional Anthropic/Gemini generation.
* Gap-detection engine with element-level coverage, risk scoring, mandatory human review, register sync.
* Obligation register, remediation with four-eyes closure, deadline/escalation scanning, notifications, n8n flows.
* Risk register with configurable L × I methodology, heatmaps, history; audit planning, checklists, evidence,
  audit findings, evidence-labelled assistant insights and management summaries.
* Seven report types in PDF/CSV/XLSX with history; hypothetical simulation mode.
* RBAC (6 roles / 24 permissions), PostgreSQL RLS, CSRF, rate limiting, lockout, audit log.
* Evaluation harness and honest results, including a rejected model.

## Next (high value)

1. **Real labelled data.** Collect reviewer decisions (approve/modify/reject) as ground truth to re-evaluate the
   gap engine and retrain topic/prioritisation models on real, consented organisation data.
2. **Clause-level gold set** for retrieval and a larger Copilot evaluation set reviewed by compliance experts
   (current set: 32 + 5 developer-written questions, regulation-level relevance).
3. **Broader coverage:** more CFR parts (e.g. 31 CFR 1023/1026, 12 CFR 1002/1026), SEBI LODR/ICDR, RBI master
   directions for NBFCs and payments; IRDAI/FIU-IND through verified manual uploads.
4. **SSO (SAML/OIDC) and MFA**; SCIM user provisioning.
5. **Shared state for scale-out:** Redis for rate limits, token revocation and job locks; a dedicated worker
   process/queue for ingestion and assessments instead of in-process threads.
6. **Operating-effectiveness evidence:** link control tests and sampled evidence to findings so status can move
   beyond documentary coverage.

## Later

* Fine-tuned clause-level topic classifier once enough reviewer labels exist (must beat the deployment gate).
* Cross-jurisdiction obligation mapping (e.g. RBI KYC ↔ FinCEN CDD equivalences) with expert validation.
* Policy redlining suggestions grounded in missing elements (human-approved drafts only).
* Regulatory calendar ingestion (comment deadlines, effective dates) into the register.
* Accessibility audit with assistive-technology users; localisation (Hindi).
* Signed, tamper-evident audit log export (hash chaining) for regulators and external auditors.
