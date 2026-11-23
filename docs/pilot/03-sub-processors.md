# Sub-processor list for the pilot school

> **DRAFT for the owner and legal review; not legal advice.** Written by SchoolOS engineering
> (wave F16, lead decision D105) from the configuration on `main` 96cbe101 (2026-11-23), not from
> memory: every row names the setting or file that decides whether the provider is used. It is
> the list to share with the pilot school with the DPA (docs/14 §3 gate row 5; DPA §5 and
> Annex C). The register of record stays [docs/08 §1](../08-privacy-and-compliance.md); when the
> two differ, fix docs/08 first, then this page.

| Field | Value |
|---|---|
| Version | 0.1 (2026-11-23) |
| Becomes | DPA Annex C (`{{subprocessor_table}}` of [dpa-template.md](../legal/dpa-template.md)) on the date the DPA is signed |
| Sources | docs/08 §1, §14, §15, §23; [docs/10 §11 and §11.1](../10-infrastructure-and-devops.md); `apps/api/app/core/config.py`; `apps/api/app/knowledge/config/models.yaml`, `embeddings.yaml`, `retrieval.yaml`; `apps/api/app/extraction/providers.py` |
| Change rule | Advance notice to the school before a new or replaced sub-processor starts; the school may object within `{{objection_days}}` days (DPA §5.1, **DECIDE**: the period) |

## 1. Sub-processors that receive the school's data

| Provider | What for | What it receives | Where | Active when (setting) | Status on 96cbe101 |
|---|---|---|---|---|---|
| **Amazon Web Services** | Hosting of both tiers, database (RDS), file storage (S3, SSE-KMS), backups, keys (KMS), staff and operator sign-in (Cognito, ADR-0012, ADR-0018), e-mail (SES: invitations, quota and billing e-mails), logs and traces (CloudWatch, X-Ray through the OpenTelemetry collector) | Everything the school stores, encrypted; staff names and e-mail addresses for sign-in and e-mail; logs carry identifiers and codes, never names (invariant 5) | India: ap-south-1 (Mumbai), backups ap-south-2 (Hyderabad). IAM and sign-in events reach EventBridge only in us-east-1 and are forwarded; they are account metadata, never school data (docs/10 §5) | Always | **Active** |
| **Google Cloud: Vertex AI (Gemini)** (ADR-0033) | Every AI role: Ask the school, query translation and rewriting, document metadata, circular reading, notice and remark drafts, conversation summaries | Per call: the question, the record fields and passages the asking user may see and the question needs; Aadhaar numbers masked before sending; never whole records (docs/08 §1, §8) | India: asia-south1 (Mumbai) or asia-south2 (Delhi); staging and prod refuse any other location (`SOS_LLM_GCP_LOCATION`) | `SOS_KB_ENABLED=true` and the school's `kb.ask.enabled` flag. Staging and prod refuse `SOS_KB_ENABLED=true` without `SOS_LLM_GCP_PROJECT`, a service identity and `SOS_LLM_ZDR_CONFIRMED=true`; the gateway sends nothing while project caching is on (`SOS_LLM_VERIFY_CACHE_CONFIG`, always on in staging and prod) | **Built, off.** Every role in `models.yaml` uses provider `gemini` (`default_provider: gemini`). ZDR set-up not done yet (docs/10 §11.1; tracker row 5) |
| **Meta Platforms: WhatsApp Cloud API** (ADR-0043, ADR-0070) | Utility messages to parents (receipts, notices, absence messages, PTM invites) on the **school's own** WhatsApp Business Account | The guardian's WhatsApp number and the template's variables per message; delivery and STOP events back | Meta's infrastructure, outside India (**DECIDE**: confirm the location wording with a lawyer, docs/08 §15) | `SOS_MESSAGING_PROVIDER_MODE=live` (the default in staging and prod) **and** the school connects its own account. Dedicated hosts receive Meta events through the shared relay (`SOS_WHATSAPP_RELAY_*`, ADR-0070) | **Built; not a SchoolOS sub-processor**: the school contracts Meta itself (docs/08 §1, §15.1). Listed so the school sees every third party |
| **Razorpay: the school's own account** (ADR-0042, ADR-0064) | Online fee payment links and UPI Autopay on the school's own merchant account | Amount, intent reference and a description without names per link (PRV-022); payer details stay on Razorpay's page | India | `SOS_PAYMENTS_PROVIDER_MODE=live` **and** the school connects its account (OAuth with `SOS_RAZORPAY_PARTNER_CLIENT_ID`, or manual keys while `SOS_RAZORPAY_MANUAL_KEYS_ALLOWED`) | **Built; not a SchoolOS sub-processor**: the school is the merchant and contracts Razorpay itself |
| **Anthropic (Claude API)** | **Fallback only** (ADR-0033) | As Vertex AI, for a role switched back to it | Outside India | Only if a role in `models.yaml` is set to `provider: anthropic` (or its `fallback:` is applied by a reviewed change). Staging and prod then refuse to start unless `SOS_ANTHROPIC_ZDR_CONFIRMED=true`, set only after an Anthropic ZDR agreement and DPA are signed (docs/10 §11) | **Not active.** No role uses it on 96cbe101; the `fallback:` entries are configuration only. Leave it off the shared list, or list it as "not used" (**DECIDE**) |

## 2. Providers not chosen yet (must be named here before use)

| Function | Candidates in the code | Where it is decided | Status |
|---|---|---|---|
| Embeddings for Ask (vector search) | Voyage AI (`embeddings.yaml` `voyage`, outside India) or Vertex AI embeddings in asia-south1 (`vertex`, `location_verified: false`) | `selected: null` in `apps/api/app/knowledge/config/embeddings.yaml` (ADR-0006: chosen by evaluation) | **None selected.** Ask cannot go live until one is chosen; if Voyage is chosen it is a new sub-processor outside India and needs notice and a DPA |
| Reranking for Ask | Voyage AI rerank or Vertex AI ranking (ADR-0035) | `rerank.provider: "off"` in `retrieval.yaml`; `SOS_KB_RERANK` | **Off** |
| Register-photo reading (OCR or vision) | A vision model through Vertex AI (the `extraction` role in `models.yaml`) or an OCR service | `SOS_EXTRACTION_PROVIDER`: only `fake` (refused in staging and prod) and `not-configured` exist; `apps/api/app/extraction/providers.py` has no real adapter | **Not built.** In staging and prod every photo batch fails with an operator message; no photograph leaves AWS. See [01](01-data-handling-permission.md) |

## 3. SchoolOS's own billing (not school data)

| Provider | What for | What it receives | Active when | Status |
|---|---|---|---|---|
| Razorpay: SchoolOS's own account (ADR-0016, FA-13) | Payment links for SchoolOS's invoices to the school | The school's billing contact and invoice amounts; never student data | `SOS_PLATFORM_PAYMENTS_ENABLED=true` (default `false`), shared tier only | **Built, off.** docs/08 §1 still calls it "Proposed, not active", which is true while the switch is off; docs/08 §12 asks for a privacy review and notice to schools before it is switched on |
| Amazon SES | Invoice reminder and usage-threshold e-mails to the billing contact (docs/16 §5.8b) | Billing contact's e-mail, invoice numbers and amounts | `SOS_EMAIL_PROVIDER=ses` | Built, off until SES is set |

## 4. Services that never receive the school's data

Listed so the answer to "who else is involved?" is complete: GitHub (source code, CI and release
signing; no school data, `.github/workflows/`), the certificate authority used by Caddy on a
dedicated host for automatic HTTPS (receives the host name and `SOS_ACME_EMAIL` only;
`deploy/dedicated/Caddyfile`), and the virus scanner, which is a ClamAV container SchoolOS runs
itself (`SOS_AV_SCANNER=clamav`; not an outside service).

## 5. Text to send the school (fill in and attach to the DPA)

> SchoolOS stores and processes your school's data in India on Amazon Web Services (Mumbai, with
> backups in Hyderabad). If you switch on "Ask the school", questions and the passages needed to
> answer them are processed by Google Cloud Vertex AI in Mumbai, set up so that Google does not
> keep them `{{zdr_status}}`. If you connect your own WhatsApp Business Account or Razorpay
> account, those providers receive only what each message or payment link needs; you contract
> them yourself. No other company receives your data. We will tell you before we add or change
> a provider, and you may object within `{{objection_days}}` days.

## 6. Points to decide

1. **DECIDE (owner):** whether to list Anthropic as "not used" or leave it off until a fallback
   is configured (docs/14 §3 says "only while a fallback is configured").
2. **DECIDE (owner, after Google answers):** the `{{zdr_status}}` wording, which depends on
   whether the abuse-monitoring logging exception has been granted (docs/10 §11.1 step d).
3. **DECIDE (owner):** the embeddings provider before Ask goes live, and the register-photo
   provider before photo reading goes live; each needs notice to the school first.
4. **DECIDE (lawyer):** the objection period, and how to describe Meta's processing location.
