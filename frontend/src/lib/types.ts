// Shapes returned by the FastAPI serializers (backend/app/schemas/serializers.py).

export type Regulation = {
  id: number; key: string; title: string; citation: string; authority: string; authority_name: string; jurisdiction: string;
  category: string; topics: string[]; document_url: string; publication_date: string | null; effective_date: string | null;
  last_updated_date: string | null; verification_status: string; document_status: string; ingestion_method: string;
  applicable_entities: string[]; current_version_id: number | null;
  summary?: string; entities?: Record<string, string[]>; warnings?: string[]; date_semantics?: string; source_system?: string; category_source?: string;
};

export type Version = {
  id: number; regulation_id: number; version_label: string; version_date: string | null; is_current: boolean; source_url: string;
  api_url: string | null; retrieved_at: string | null; checksum: string; source_note: string | null; clause_count: number;
  change_summary: Record<string, number> | null; severity: string | null;
};

export type Clause = { id: number; clause_ref: string; heading: string | null; text: string; order_index: number; level: number; topics: string[] };

export type Factor = { rule: string; detail: string; weight: number };

export type Update = {
  id: number; external_id: string; title: string; url: string; doc_type: string; authority: string; jurisdiction: string;
  publication_date: string; effective_date: string | null; abstract: string | null; retrieved_at: string | null;
  ingestion_method: string; verification_status: string; topics: string[]; severity: string; severity_score: number;
  severity_factors: Factor[]; regulation_id: number | null; processing_status: string; data_origin: string;
};

export type Obligation = {
  id: number; code: string; regulation_id: number; citation: string; regulation_title: string; authority: string; jurisdiction: string;
  clause_ref: string; description: string; subject: string | null; modality: string; topics: string[]; elements: Element[];
  frequency: string | null; deadlines: string[]; thresholds: string[]; extraction_method: string; confidence: number;
  assessable: boolean; is_active: boolean;
};

export type Source = {
  id: number; code: string; name: string; authority: string; jurisdiction: string; ingestion_method: string; endpoint: string | null;
  enabled: boolean; automated: boolean; sync_interval_minutes: number | null; last_attempt_at: string | null; last_success_at: string | null;
  next_sync_at: string | null; last_status: string | null; last_error: string | null; consecutive_failures: number; access_notes: string | null;
  sync_running?: boolean;
};

export type Job = {
  id: number; source: string | null; job_type: string; trigger: string; status: string; attempt: number; started_at: string | null;
  finished_at: string | null; items_found: number; items_new: number; error: string | null; details: Record<string, unknown> | null;
};

export type IndexStatus = { status: string; chunks: number; built_at: string | null; duration_s: number | null; error: string | null; vector_backend: string | null };

export type PolicyDoc = {
  id: number; policy_id: number; title: string; policy_type: string; business_unit: string | null; filename: string; mime_type: string;
  size_bytes: number; checksum: string; extraction_method: string; page_count: number | null; processing_status: string;
  warnings: string[] | null; injection_flags: { type: string; excerpt: string }[] | null; topics: string[] | null;
  data_origin: string; created_at: string; section_count: number | null; control_count: number | null;
};

export type Assessment = {
  id: number; name: string; jurisdiction: string | null; regulation_ids: number[]; policy_document_ids: number[]; status: string;
  progress: { stage?: string; obligations?: number; policy_sections?: number } | null; methodology_version: string; llm_review: boolean; overall_score: number | null;
  coverage: number | null; summary: { status_counts?: Record<string, number>; risk_counts?: Record<string, number>; obligations_assessed?: number; policy_sections?: number; missing_controls?: number; critical_findings?: number; llm_reviewed?: number; llm_disagreements?: number; scoring_note?: string } | null; error: string | null; created_at: string;
  started_at: string | null; completed_at: string | null; data_origin: string;
};

export type EvidenceRef = { section_id: number; document_id: number; section_ref: string | null; section_title: string | null; excerpt: string; score: number };
export type Element = { code: string; label: string; topic: string; matched_by?: string | null; evidence?: string };

export type Finding = {
  id: number; assessment_id: number; obligation_id: number; status: string; ai_status: string; risk_level: string | null;
  risk_score: number | null; risk_detail: RiskDetail | null; covered_elements: Element[]; missing_elements: Element[];
  evidence: EvidenceRef[]; regulatory_reference: { authority: string; regulation: string; citation: string; clause: string; url: string; version: string | null; publication_date: string | null; effective_date: string | null; verification_status: string; obligation_text: string } | null; rationale: string; recommended_action: string | null; regulatory_reference_url?: string;
  recommendation_basis: string | null; confidence: number; llm_opinion: { status?: string; rationale?: string; disagrees?: boolean; provider?: string; model?: string; note?: string; error?: string; [k: string]: unknown } | null; reviewer_status: string;
  reviewed_by_id: number | null; reviewed_at: string | null; reviewer_notes: string | null; topics: string[]; created_at: string;
};

export type RegisterEntry = {
  id: number; obligation_id: number; obligation_code: string; regulation_id: number; citation: string; regulation_title: string;
  authority: string; jurisdiction: string; clause_ref: string; description: string; topics: string[]; business_unit: string | null;
  owner_id: number | null; owner: string | null; due_date: string | null; frequency: string | null; status: string;
  evidence_status: string; last_reviewed_at: string | null; next_review_at: string | null; escalation_level: number;
  notes: string | null; obligation_active: boolean; data_origin: string;
};

export type Risk = {
  id: number; code: string; title: string; description: string | null; category: string; likelihood: number; impact: number;
  inherent_score: number; inherent_rating: string; control_effectiveness: number; residual_likelihood: number; residual_impact: number;
  residual_score: number; residual_rating: string; owner_id: number | null; owner: string | null; status: string; mitigation: string | null;
  finding_id: number | null; explanation: Record<string, unknown> | null; model_version: string | null; priority_score: number | null;
  history: { at: string; by?: number | string | null; inherent?: number; residual?: number; new_inherent?: number; new_residual?: number }[] | null; data_origin: string; created_at: string; updated_at: string;
};

export type Task = {
  id: number; title: string; description: string | null; source_type: string | null; source_id: number | null; finding_id: number | null;
  assignee_id: number | null; assignee: string | null; priority: string; due_date: string | null; status: string; escalation_level: number;
  completed_at: string | null; completion_notes: string | null; verified_by_id: number | null; evidence_ids: number[] | null;
  data_origin: string; created_at: string;
};

export type Audit = {
  id: number; code: string; title: string; audit_type: string; scope: string | null; regulation_ids: number[]; status: string;
  lead_auditor_id: number | null; planned_start: string | null; planned_end: string | null; summary: string | null; data_origin: string; created_at: string;
};

export type ChecklistItem = {
  id: number; audit_id: number; obligation_id: number | null; requirement: string; expected_evidence: string | null; basis: string | null;
  status: string; evidence_ids: number[] | null; notes: string | null; order_index: number;
};

export type AuditFinding = {
  id: number; audit_id: number; title: string; description: string | null; severity: string; root_cause: string | null;
  control_area: string | null; corrective_action: string | null; status: string; owner_id: number | null; due_date: string | null;
  compliance_finding_id: number | null; data_origin: string; created_at: string;
};

export type Evidence = {
  id: number; filename: string; description: string | null; mime_type: string; size_bytes: number; checksum: string;
  linked_type: string | null; linked_id: number | null; verified: boolean; uploaded_by_id: number | null; data_origin: string; created_at: string;
};

export type User = {
  id: number; email: string; full_name: string; title: string | null; role: string; role_display: string; organization_id: number;
  is_active: boolean; last_login_at: string | null;
};

export type RiskDetail = { likelihood: number; impact: number; inherent_score: number; inherent_rating: string; control_effectiveness: number; residual_likelihood: number; residual_impact: number; residual_score: number; residual_rating: string; factors: { factor?: string; detail?: string; effect?: string; [k: string]: unknown }[] };
