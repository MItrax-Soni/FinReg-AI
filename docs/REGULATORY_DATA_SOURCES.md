# Regulatory Data Sources

FinReg AI only ingests from **official** sources, through interfaces that the publisher offers for machine
access, at a low request rate (`INGESTION_MIN_INTERVAL_S`, default 1.5 s between requests, identifying
User-Agent, robots.txt honoured where served). Where automated access is not permitted or not available, the
source is **manual upload only** and documents stay labelled *unverified* until an administrator attests them.
No regulatory text, citation or update in the product is fabricated.

## Sources

| Authority | Jurisdiction | Method | Endpoint | Used for |
|---|---|---|---|---|
| FinCEN, SEC, CFPB, OCC, FDIC, FRB, Treasury | US | Official API | Federal Register API `https://www.federalregister.gov/api/v1/documents.json` (filtered by agency) | Update feed: rules, proposed rules, notices |
| (same) | US | Official API | eCFR API `https://www.ecfr.gov/api/versioner/v1/` (full text + version history) | Regulation library: current and previous versions of tracked CFR sections |
| RBI | IN | RSS | `https://www.rbi.org.in/notifications_rss.xml` (+ linked notification pages) | Update feed; Master Directions text snapshots |
| SEBI | IN | RSS | `https://www.sebi.gov.in/sebirss.xml` | Update feed; circular text snapshots |
| IRDAI | IN | Manual upload | — | robots.txt disallows automated access |
| FIU-IND | IN | Manual upload | — | site rejects automated clients |
| NPCI, Ministry of Finance | IN | Manual upload | — | no verified machine-readable feed |
| FINRA | US | Manual upload | — | FINRA rules are not in the CFR/Federal Register |

The **amendments** source re-checks tracked regulations daily (eCFR version list; RBI previous versions) and
creates a new `regulation_versions` row only when the retrieved text's SHA-256 checksum changes.

## Seed corpus (`data/corpus/`)

`scripts/fetch_corpus.py` retrieved 28 tracked regulations from official sources (snapshots with retrieval
timestamp, URL and checksum in `data/corpus/snapshots/`, raw responses in `data/corpus/raw/`):

* **US (22, eCFR):** 31 CFR 1010.230 (beneficial ownership), 1020.220 (CIP), 1020.210 (AML program), 1020.320 (SAR),
  1010.311 (CTR), 1010.410, 1010.610, 1022.210; 17 CFR 248.30 (Reg S-P safeguards), 248.201 (identity theft red
  flags), 240.17a-4 (records), 240.17a-8, 275.206(4)-7 (compliance programs); 12 CFR 21.21, 53.3 (OCC incident
  notification), 304.23, 326.8, 208.63, 225.302, 1005.11, 1005.6, 1016.4.
* **India (6):** RBI (Commercial Banks – Know Your Customer) Directions 2025 (with amendment versions); RBI
  (Commercial Banks – Managing Risks in Outsourcing) Directions 2025; RBI (Commercial Banks – Governance)
  Directions 2025; RBI (Commercial Banks – Digital Banking Channels Authorisation) Directions 2025; RBI (Digital
  Lending) Directions 2025; SEBI Cybersecurity and Cyber Resilience Framework (CSCRF) for SEBI Regulated Entities.

Several regulations have more than one retrieved version, which is what the version comparison and change-impact
features operate on.

## Ingestion and change-detection workflow

```mermaid
flowchart TD
  T[Trigger: scheduler · Sync now · n8n] --> J[Create ingestion_job running]
  J --> F[Fetch feed/API page<br/>rate-limited, timeouts, retries]
  F -->|error| FAIL[job failed · source.last_error ·<br/>consecutive_failures++ · shown in UI]
  F --> N[Normalise items: id, title, URL, type,<br/>dates, abstract, agencies]
  N --> D{external_id seen?}
  D -->|yes| SKIP[skip]
  D -->|no| CL[Topics + entities + severity rules]
  CL --> LINK[Link to tracked regulation by citation]
  LINK --> SAVE[(regulatory_documents)]
  SAVE --> NOTIF[Critical/High → notifications to CCO & analysts<br/>+ n8n regulatory_update.detected]
  J --> AM[Amendment check for tracked regulations]
  AM --> CK{checksum changed?}
  CK -->|no| DONE
  CK -->|yes| V[New regulation_version + clauses]
  V --> DIFF[Clause alignment + word diff + signals]
  DIFF --> SEV[Change severity with factors]
  DIFF --> OBL[Re-extract obligations;<br/>superseded ones set inactive]
  OBL --> REG[Register entries flagged “source superseded”]
  V --> IDX[Rebuild search index]
```

## Change detection

Clauses of two versions are aligned by normalised clause reference, then by text similarity (renumbering is
recognised). Each pair is classified *added / removed / modified / renumbered / unchanged*; modified clauses get a
word-level diff and **signals**: monetary/percentage threshold changes, date/deadline changes, and obligations
strengthened or weakened (count of mandatory terms). Change severity is computed from those counts and the topic's
criticality with transparent weights, and every factor is shown to the user. Obligations attached to changed
clauses are reported as *impacted*, together with the organisation's register entries and owners.

## Severity of feed items

Additive score from: document type base (final rule/directions 2.0 … press release 0), high-impact topic (KYC,
AML, sanctions 1.0; cybersecurity 0.75; …), keyword boosts (prohibition/penalty +0.75, immediate effect +0.75,
mandatory language +0.25, deadline extension −0.5, consultation −0.5, repeal −0.25), effective within 30 days
(+1.0) / 90 days (+0.5), amends a tracked regulation (+1.0). Thresholds: ≥ 4 Critical, ≥ 3 High, ≥ 2 Medium,
≥ 1 Low, else Informational. Configuration: `ai_engine/classification/severity.py`.

## Legal and ethical notes

US federal texts are public domain. Indian regulator texts are stored for research and compliance use with
attribution and links to the official pages; users should always rely on the official version. Requests use only
documented public feeds/APIs, no login-walled content and no CAPTCHA circumvention.
