"""Synthetic rows in EVERY tenant table, for the offboarding deletion tests (FR-PLT-005).

``populate_school(admin_engine, tenant_id)`` writes at least one row into each table of the
tenant schemas for one school (as the test superuser, setup only), including the ones the app
role cannot delete in normal operation (append-only and frozen tables). The deletion tests
(ADR-0029; ``tests/tenancy/test_offboarding_purge.py``) prove the purge leaves
none of them, whatever new table a migration adds, and assert ``tables_without_rows`` lists
only the retained audit tables, so this helper grows with the schema. Checked on 2026-09-29
against ``0036_tally``: every tenant table except ``audit.events`` gets a row.

Synthetic values only (CLAUDE.md §6.11): names like "Synthetic Student", no real identifiers.
"""

from __future__ import annotations

import hashlib
import uuid
from dataclasses import dataclass

from sqlalchemy import Connection, Engine, text

from app.certificates.codes import new_code

TENANT_SCHEMAS = ("core", "sis", "kb", "audit", "ops", "fin", "msg")


@dataclass(frozen=True, slots=True)
class School:
    tenant_id: uuid.UUID
    user_id: uuid.UUID
    shared_user_id: uuid.UUID
    membership_id: uuid.UUID
    other_membership_id: uuid.UUID
    student_id: uuid.UUID
    document_id: uuid.UUID


def _sha(label: str) -> str:
    return hashlib.sha256(label.encode()).hexdigest()


def _run(conn: Connection, sql: str, **params: object) -> None:
    conn.execute(text(sql), params)


def populate_school(  # noqa: PLR0915 - one statement per table reads best as one list
    admin_engine: Engine,
    tenant_id: uuid.UUID,
    *,
    status: str = "active",
    shared_user_id: uuid.UUID | None = None,
    existing: bool = False,
) -> School:
    """Create the school (status ``status``) and one row in every tenant table.

    ``shared_user_id``: an existing user (a member of another school) who also gets a membership
    here, so the tests can check a shared profile is left alone. ``existing``: the school (and
    its key) already exists, e.g. provisioned through the control plane; only rows are added.
    """
    u = {k: uuid.uuid4() for k in ("user", "user2")}
    ids = {
        k: uuid.uuid4()
        for k in (
            "m1",
            "m2",
            "m3",
            "role",
            "year1",
            "year2",
            "class",
            "section",
            "student",
            "student2",
            "guardian",
            "enrol",
            "doc",
            "ver",
            "chunk",
            "batch",
            "row",
            "edit",
            "tpl",
            "value",
            "cr",
            "dqrun",
            "finding",
            "xbatch",
            "xpage",
            "xitem",
            "prun",
            "export",
            "efile",
            "job",
            "note",
            "bg",
            "query",
            "conversation",
            "memory",
            "answer",
            "llm",
            "intent",
            "outbox",
            "scope",
            "attrdef",
            "cert",
            "cert2",
            "counter",
        )
    }
    t = tenant_id
    with admin_engine.begin() as c:
        if existing:
            _run(
                c,
                "UPDATE core.tenants SET settings = settings || "
                '\'{"address_line1": "Synthetic Road 1"}\' WHERE id = :t',
                t=t,
            )
        else:
            _run(
                c,
                "INSERT INTO core.tenants (id, code, name, status, settings) "
                "VALUES (:t, :code, 'Synthetic Offboarding School', :st, "
                '\'{"address_line1": "Synthetic Road 1"}\')',
                t=t,
                code=f"o-{uuid.uuid4().hex[:12]}",
                st=status,
            )
        _run(
            c,
            "INSERT INTO core.tenant_keys (tenant_id, key_version, wrapped_dek, wrapped_hmac, "
            "kms_key_arn) VALUES (:t, 1, '\\x01', '\\x02', 'local-dev') "
            "ON CONFLICT DO NOTHING",
            t=t,
        )
        for key, name in (("user", "Synthetic Clerk"), ("user2", "Synthetic Teacher")):
            _run(
                c,
                "INSERT INTO core.users (id, idp_subject, display_name, email, phone_ciphertext) "
                "VALUES (:u, :s, :n, :e, '\\x0102')",
                u=u[key],
                s=f"sub-{uuid.uuid4().hex}",
                n=name,
                e=f"{key}-{uuid.uuid4().hex[:8]}@synthetic.test",
            )
        _run(
            c,
            "INSERT INTO core.memberships (id, tenant_id, user_id, status) VALUES "
            "(:m1, :t, :u1, 'active'), (:m2, :t, :u2, 'active')",
            m1=ids["m1"],
            m2=ids["m2"],
            t=t,
            u1=u["user"],
            u2=u["user2"],
        )
        if shared_user_id is not None:
            _run(
                c,
                "INSERT INTO core.memberships (id, tenant_id, user_id, status) "
                "VALUES (:m, :t, :u, 'active')",
                m=ids["m3"],
                t=t,
                u=shared_user_id,
            )
        _run(
            c,
            "INSERT INTO core.roles (id, tenant_id, key, name_en, name_te) "
            "VALUES (:r, :t, 'synthetic_role', 'Synthetic role', 'Synthetic role te')",
            r=ids["role"],
            t=t,
        )
        _run(
            c,
            "INSERT INTO core.role_permissions (tenant_id, role_id, permission_key) "
            "SELECT :t, :r, key FROM core.permissions WHERE key NOT LIKE 'platform.%' LIMIT 1",
            t=t,
            r=ids["role"],
        )
        _run(
            c,
            "INSERT INTO core.membership_roles (tenant_id, membership_id, role_id) "
            "VALUES (:t, :m, :r)",
            t=t,
            m=ids["m1"],
            r=ids["role"],
        )
        _run(
            c,
            "INSERT INTO core.academic_years (id, tenant_id, label, starts_on, ends_on) VALUES "
            "(:y1, :t, '2025-26', '2025-06-01', '2026-04-30'), "
            "(:y2, :t, '2026-27', '2026-06-01', '2027-04-30')",
            y1=ids["year1"],
            y2=ids["year2"],
            t=t,
        )
        _run(
            c,
            "INSERT INTO core.classes (id, tenant_id, code, display_en, display_te, sort_order) "
            "VALUES (:c, :t, 'C5', 'Class 5', 'Class 5 te', 5)",
            c=ids["class"],
            t=t,
        )
        _run(
            c,
            "INSERT INTO core.sections (id, tenant_id, class_id, academic_year_id, name, "
            "class_teacher_membership_id) VALUES (:s, :t, :c, :y, 'A', :m)",
            s=ids["section"],
            t=t,
            c=ids["class"],
            y=ids["year1"],
            m=ids["m2"],
        )
        _run(
            c,
            "INSERT INTO core.membership_scopes (id, tenant_id, membership_id, scope_type, "
            "scope_ref) VALUES (:i, :t, :m, 'section', :s)",
            i=ids["scope"],
            t=t,
            m=ids["m2"],
            s=ids["section"],
        )
        # --- students (sis) -----------------------------------------------------------------
        _run(
            c,
            "INSERT INTO sis.attribute_definitions (id, tenant_id, key, data_type, "
            "classification, canonical_policy, label_en, label_te) VALUES "
            "(:i, :t, :k, 'text', 'C1', '{}', 'House', 'House te')",
            i=ids["attrdef"],
            t=t,
            k=f"house_{uuid.uuid4().hex[:6]}",
        )
        for sid, adm in ((ids["student"], "S-1"), (ids["student2"], "S-2")):
            _run(
                c,
                "INSERT INTO sis.students (id, tenant_id, admission_no, status) "
                "VALUES (:s, :t, :a, 'active')",
                s=sid,
                t=t,
                a=adm,
            )
            _run(
                c,
                "INSERT INTO sis.student_profiles (tenant_id, student_id) VALUES (:t, :s)",
                t=t,
                s=sid,
            )
        _run(
            c,
            "INSERT INTO sis.guardians (id, tenant_id, full_name) "
            "VALUES (:g, :t, 'Synthetic Guardian')",
            g=ids["guardian"],
            t=t,
        )
        _run(
            c,
            "INSERT INTO sis.student_guardians (tenant_id, student_id, guardian_id, relationship) "
            "VALUES (:t, :s, :g, 'mother')",
            t=t,
            s=ids["student"],
            g=ids["guardian"],
        )
        _run(
            c,
            "INSERT INTO sis.enrollments (id, tenant_id, student_id, section_id, "
            "academic_year_id, status) VALUES (:e, :t, :s, :sec, :y, 'active')",
            e=ids["enrol"],
            t=t,
            s=ids["student"],
            sec=ids["section"],
            y=ids["year1"],
        )
        _run(
            c,
            "INSERT INTO sis.promotion_runs (id, tenant_id, from_academic_year_id, "
            "to_academic_year_id, plan_fingerprint, status) "
            "VALUES (:p, :t, :y1, :y2, :f, 'committed')",
            p=ids["prun"],
            t=t,
            y1=ids["year1"],
            y2=ids["year2"],
            f=_sha("promotion"),
        )
        _run(
            c,
            "INSERT INTO sis.promotion_items (tenant_id, run_id, student_id, outcome, "
            "from_enrollment_id, from_enrollment_version, previous_student_status) "
            "VALUES (:t, :p, :s, 'graduated', :e, 1, 'active')",
            t=t,
            p=ids["prun"],
            s=ids["student"],
            e=ids["enrol"],
        )
        # ADR-0071 (0128_senior_secondary): a Class XI-XII stream, its subject, the student's.
        senior = {k: uuid.uuid4() for k in ("stream", "subject", "link")}
        _run(
            c,
            "INSERT INTO sis.senior_streams (id, tenant_id, name, created_by, updated_by) "
            "VALUES (:i, :t, 'Science', :u, :u)",
            i=senior["stream"],
            t=t,
            u=u["user"],
        )
        _run(
            c,
            "INSERT INTO sis.senior_stream_subjects (id, tenant_id, stream_id, code, required) "
            "VALUES (:i, :t, :st, '042', true)",
            i=senior["subject"],
            t=t,
            st=senior["stream"],
        )
        _run(
            c,
            "INSERT INTO sis.senior_student_streams (id, tenant_id, student_id, stream_id, "
            "recorded_by, updated_by) VALUES (:i, :t, :s, :st, :u, :u)",
            i=senior["link"],
            t=t,
            s=ids["student"],
            st=senior["stream"],
            u=u["user"],
        )
        # --- documents (kb) -----------------------------------------------------------------
        _run(
            c,
            "INSERT INTO kb.documents (id, tenant_id, purpose, doc_type, title, sensitivity, "
            "created_by) VALUES (:d, :t, 'evidence', 'evidence', 'Synthetic evidence', 'C2', :u)",
            d=ids["doc"],
            t=t,
            u=u["user"],
        )
        _run(
            c,
            "INSERT INTO kb.document_versions (id, tenant_id, document_id, version_no, "
            "object_key, sha256, mime_type, size_bytes, status, created_by) VALUES "
            "(:v, :t, :d, 1, :k, :sha, 'application/pdf', 10, 'ready', :u)",
            v=ids["ver"],
            t=t,
            d=ids["doc"],
            k=f"t/{t}/docs/{ids['doc']}/v1/original.pdf",
            sha=hashlib.sha256(b"doc").digest(),
            u=u["user"],
        )
        _run(
            c,
            "UPDATE kb.documents SET current_version_id = :v WHERE id = :d",
            v=ids["ver"],
            d=ids["doc"],
        )
        _run(
            c,
            "INSERT INTO kb.document_acl (tenant_id, document_id, principal_type, principal_ref) "
            "VALUES (:t, :d, 'role', 'synthetic_role')",
            t=t,
            d=ids["doc"],
        )
        _run(
            c,
            "INSERT INTO kb.document_chunks (id, tenant_id, document_id, version_id, chunk_no, "
            "content, token_count, embedding, embedding_model, doc_type, "
            "sensitivity) SELECT :i, :t, :d, :v, 0, 'Synthetic circular text', 3, "
            "array_fill(0.1::real, ARRAY[a.atttypmod])::halfvec, 'synthetic-embed', "
            "'evidence', 'C2' FROM pg_attribute a "
            "WHERE a.attrelid = 'kb.document_chunks'::regclass AND a.attname = 'embedding'",
            i=ids["chunk"],
            t=t,
            d=ids["doc"],
            v=ids["ver"],
        )
        _run(
            c,
            "INSERT INTO kb.embedding_cache (tenant_id, model, input_type, content_sha256, "
            "embedding) SELECT :t, 'synthetic-embed', 'query', :sha, "
            "array_fill(0.1::real, ARRAY[a.atttypmod])::halfvec FROM pg_attribute a "
            "WHERE a.attrelid = 'kb.embedding_cache'::regclass AND a.attname = 'embedding'",
            t=t,
            sha=hashlib.sha256(b"q").digest(),
        )
        _run(
            c,
            "INSERT INTO kb.llm_calls (id, tenant_id, feature, role, provider, model, outcome, "
            "attempts, latency_ms, input_tokens, output_tokens, cost_usd) VALUES "
            "(:i, :t, 'ask', 'answer', 'synthetic', 'synthetic-model', 'ok', 1, 5, 1, 1, 0)",
            i=ids["llm"],
            t=t,
        )
        # 0038 (ADR-0034): a conversation with its question, a memory item and a switch.
        _run(
            c,
            "INSERT INTO kb.conversations (id, tenant_id, user_id, title_ciphertext, key_version) "
            "VALUES (:i, :t, :u, '\\x0a', 1)",
            i=ids["conversation"],
            t=t,
            u=u["user"],
        )
        _run(
            c,
            "INSERT INTO kb.queries (id, tenant_id, session_id, conversation_id, user_id, "
            "question_ciphertext, question_hmac, key_version, mode, status) VALUES "
            "(:i, :t, :sess, :sess, :u, '\\x0a', :h, 1, 'full', 'answered')",
            i=ids["query"],
            t=t,
            sess=ids["conversation"],
            u=u["user"],
            h=hashlib.sha256(b"h").digest(),
        )
        _run(
            c,
            "INSERT INTO kb.user_memories (id, tenant_id, user_id, text_ciphertext, key_version, "
            "source, status, conversation_id, query_id) VALUES "
            "(:i, :t, :u, '\\x0a', 1, 'explicit', 'active', :c, :q)",
            i=ids["memory"],
            t=t,
            u=u["user"],
            c=ids["conversation"],
            q=ids["query"],
        )
        _run(
            c,
            "INSERT INTO kb.user_memory_settings (tenant_id, user_id, enabled) "
            "VALUES (:t, :u, true)",
            t=t,
            u=u["user"],
        )
        _run(
            c,
            "INSERT INTO kb.verified_answers (id, tenant_id, question_canonical, language, "
            "answer_text, citations, verified_by, verified_at, document_id) VALUES "
            "(:i, :t, 'synthetic question', 'en', 'Synthetic answer', "
            '\'[{"document_id": "x"}]\', :m, now(), :d)',
            i=ids["answer"],
            t=t,
            m=ids["m1"],
            d=ids["doc"],
        )
        _run(
            c,
            "INSERT INTO kb.upload_intents (id, tenant_id, purpose, document_id, version_no, "
            "object_key, declared_content_type, declared_size, max_bytes, created_by, "
            "expires_at) VALUES (:i, :t, 'evidence', :d, 2, :k, 'application/pdf', 10, 100, "
            ":u, now() + interval '10 minutes')",
            i=ids["intent"],
            t=t,
            d=uuid.uuid4(),
            k=f"t/{t}/uploads/{ids['intent']}/original.pdf",
            u=u["user"],
        )
        # --- imports, values, change requests, data quality --------------------------------
        _run(
            c,
            "INSERT INTO sis.import_mapping_templates (id, tenant_id, name, source, "
            "header_signature, headers, mapping, created_by) VALUES "
            "(:i, :t, 'Synthetic mapping', 'admission_register', :sig, '[]', '{}', :u)",
            i=ids["tpl"],
            t=t,
            sig=_sha("headers"),
            u=u["user"],
        )
        _run(
            c,
            "INSERT INTO ops.job_runs (id, tenant_id, task_name, idempotency_key, status) "
            "VALUES (:j, :t, 'imports.parse', :k, 'succeeded')",
            j=ids["job"],
            t=t,
            k=f"job-{uuid.uuid4().hex}",
        )
        _run(
            c,
            "INSERT INTO sis.import_batches (id, tenant_id, source, created_by, status, "
            "mapping_template_id, job_id) VALUES (:b, :t, 'admission_register', :u, 'parsed', "
            ":tpl, :j)",
            b=ids["batch"],
            t=t,
            u=u["user"],
            tpl=ids["tpl"],
            j=ids["job"],
        )
        _run(
            c,
            "INSERT INTO sis.import_rows (id, tenant_id, batch_id, row_no, parsed, status, "
            "student_id) VALUES (:r, :t, :b, 1, '{}', 'valid', :s)",
            r=ids["row"],
            t=t,
            b=ids["batch"],
            s=ids["student2"],
        )
        _run(
            c,
            "INSERT INTO sis.import_cell_edits (id, tenant_id, batch_id, batch_version, row_no, "
            "column_index, edited_by) VALUES (:e, :t, :b, 1, 1, 0, :u)",
            e=ids["edit"],
            t=t,
            b=ids["batch"],
            u=u["user"],
        )
        _run(
            c,
            "INSERT INTO sis.attribute_values (id, tenant_id, student_id, attribute_key, source, "
            "value_text, recorded_by, import_batch_id, evidence_document_id) VALUES "
            "(:v, :t, :s, 'full_name', 'admission_register', 'Synthetic Student', :u, :b, :d)",
            v=ids["value"],
            t=t,
            s=ids["student"],
            u=u["user"],
            b=ids["batch"],
            d=ids["doc"],
        )
        _run(
            c,
            "INSERT INTO sis.change_requests (id, tenant_id, student_id, attribute_key, reason, "
            "evidence_document_id, requested_by, expires_at, target_source, new_value_text, "
            "old_value_id, old_value_text, status) VALUES "
            "(:i, :t, :s, 'full_name', 'Synthetic correction reason', :d, :m, "
            "now() + interval '30 days', 'admission_register', 'Synthetic Student Two', :v, "
            "'Synthetic Student', 'pending')",
            i=ids["cr"],
            t=t,
            s=ids["student"],
            d=ids["doc"],
            m=ids["m1"],
            v=ids["value"],
        )
        _run(
            c,
            "INSERT INTO sis.attribute_values (id, tenant_id, student_id, attribute_key, source, "
            "value_text, recorded_by, change_request_id) VALUES "
            "(:v, :t, :s, 'full_name', 'manual_entry', 'Synthetic Student Two', :u, :cr)",
            v=uuid.uuid4(),
            t=t,
            s=ids["student"],
            u=u["user"],
            cr=ids["cr"],
        )
        _run(
            c,
            "INSERT INTO sis.dq_runs (id, tenant_id, trigger, status, started_by, "
            "requested_by_membership) VALUES (:i, :t, 'manual', 'queued', :u, :m)",
            i=ids["dqrun"],
            t=t,
            u=u["user"],
            m=ids["m1"],
        )
        _run(
            c,
            "INSERT INTO sis.dq_findings (id, tenant_id, fingerprint, student_id, rule_id, "
            "rule_version, severity, status, explanation_code, route_codes, conflict_hash, "
            "first_seen_run_id, last_seen_run_id) VALUES (:i, :t, :fp, :s, 'DQ-001', 1, 'high', "
            "'open', 'DQ-001', ARRAY['udise'], :h, :r, :r)",
            i=ids["finding"],
            t=t,
            fp=_sha(f"finding-{t}"),
            s=ids["student"],
            h=_sha("conflict"),
            r=ids["dqrun"],
        )
        # --- FO-01/FO-03 (0091_udise_followup): a follow-up step and a UDISE+ to-do tick ------
        _run(
            c,
            "INSERT INTO sis.dq_followups (id, tenant_id, student_id, profile_key, fix_owner, "
            "event, occurred_on, recorded_by, recorded_by_membership) VALUES (:i, :t, :s, "
            "'bseap-ssc-2027', 'parent_aadhaar', 'slip_given', '2026-11-02', :u, :m)",
            i=uuid.uuid4(),
            t=t,
            s=ids["student"],
            u=u["user"],
            m=ids["m1"],
        )
        _run(
            c,
            "INSERT INTO sis.udise_movement_marks (id, tenant_id, item_key, kind, student_id, "
            "state, marked_by, marked_by_membership) VALUES (:i, :t, :k, 'admission', :s, "
            "'done', :u, :m)",
            i=uuid.uuid4(),
            t=t,
            k=f"admission:{ids['student']}",
            s=ids["student"],
            u=u["user"],
            m=ids["m1"],
        )
        # --- UDISE+ correction requests (0092_udise_corrections; FO-02) ----------------------
        udise_request = uuid.uuid4()
        _run(
            c,
            "INSERT INTO sis.udise_correction_requests (id, tenant_id, profile_key, "
            "lines_count, students_count, prepared_by) VALUES (:i, :t, 'apaar', 1, 1, :u)",
            i=udise_request,
            t=t,
            u=u["user"],
        )
        _run(
            c,
            "INSERT INTO sis.udise_correction_lines (id, tenant_id, request_id, student_id, "
            "attribute_key) VALUES (:i, :t, :r, :s, 'full_name')",
            i=uuid.uuid4(),
            t=t,
            r=udise_request,
            s=ids["student"],
        )
        # --- certificates and registers (0033_certificates) ---------------------------------
        _run(
            c,
            "INSERT INTO sis.certificate_counters (id, tenant_id, certificate_type, "
            "academic_year_id, last_no) VALUES (:i, :t, 'bonafide', :y, 1)",
            i=ids["counter"],
            t=t,
            y=ids["year1"],
        )
        _run(
            c,
            "INSERT INTO sis.certificates (id, tenant_id, student_id, certificate_type, status, "
            "inputs, academic_year_id, serial_no, serial, content, content_sha256, "
            "template_version, requested_by, issued_by, issued_at, document_id, pdf_status) "
            "VALUES (:i, :t, :s, 'bonafide', 'issued', CAST(:inputs AS jsonb), :y, 1, "
            "'BC/2025-26/0001', CAST(:content AS jsonb), :sha, 'v1', :m, :m, now(), :d, 'ready')",
            i=ids["cert"],
            t=t,
            s=ids["student"],
            inputs='{"purpose": "bus_pass"}',
            y=ids["year1"],
            content='{"serial": "BC/2025-26/0001"}',
            sha=hashlib.sha256(b"certificate").digest(),
            m=ids["m1"],
            d=ids["doc"],
        )
        _run(
            c,
            "INSERT INTO sis.certificates (id, tenant_id, student_id, certificate_type, status, "
            "inputs, requested_by) VALUES (:i, :t, :s, 'transfer', 'pending', "
            "CAST(:inputs AS jsonb), :m)",
            i=ids["cert2"],
            t=t,
            s=ids["student2"],
            inputs='{"leaving_date": "2026-06-01"}',
            m=ids["m1"],
        )
        # --- APAAR consent register (0051_apaar_consent_pen, ADR-0039) -----------------------
        _run(
            c,
            "INSERT INTO sis.apaar_consents (id, tenant_id, student_id, seq, status, "
            "relationship, guardian_id, decided_on, form_language, evidence_document_id, "
            "recorded_by, recorded_by_membership) VALUES (:i, :t, :s, 1, 'given', 'mother', :g, "
            "'2026-07-01', 'te', :d, :u, :m)",
            i=uuid.uuid4(),
            t=t,
            s=ids["student"],
            g=ids["guardian"],
            d=ids["doc"],
            u=u["user"],
            m=ids["m1"],
        )
        _run(
            c,
            "INSERT INTO sis.apaar_consent_settings (id, tenant_id, form_language) "
            "VALUES (:i, :t, 'te')",
            i=uuid.uuid4(),
            t=t,
        )
        # --- R3-1B consents and breach register (0067_consents_breach, ADR-0049, ADR-0050) -----
        purpose_id, breach_id = uuid.uuid4(), uuid.uuid4()
        _run(
            c,
            "INSERT INTO sis.consent_purposes (id, tenant_id, key, label_en, description, "
            "created_by) VALUES (:i, :t, 'photos_school_media', 'Photos on the website', "
            "'What: photos at events. Why: school news. Who: the public.', :u)",
            i=purpose_id,
            t=t,
            u=u["user"],
        )
        _run(
            c,
            "INSERT INTO sis.consents (id, tenant_id, student_id, purpose_id, form_version, seq, "
            "status, relationship, guardian_id, decided_on, evidence_document_id, recorded_by, "
            "recorded_by_membership) VALUES (:i, :t, :s, :p, 1, 1, 'given', 'mother', :g, "
            "'2026-07-01', :d, :u, :m)",
            i=uuid.uuid4(),
            t=t,
            s=ids["student"],
            p=purpose_id,
            g=ids["guardian"],
            d=ids["doc"],
            u=u["user"],
            m=ids["m1"],
        )
        _run(
            c,
            "INSERT INTO ops.breach_records (id, tenant_id, origin, noticed_at, categories, "
            "approx_children, recorded_by) VALUES (:i, :t, 'school', now(), ARRAY['identity'], "
            "2, :u)",
            i=breach_id,
            t=t,
            u=u["user"],
        )
        _run(
            c,
            "INSERT INTO ops.breach_affected (id, tenant_id, breach_id, student_id) "
            "VALUES (:i, :t, :b, :s)",
            i=uuid.uuid4(),
            t=t,
            b=breach_id,
            s=ids["student"],
        )
        _run(
            c,
            "INSERT INTO ops.breach_reminders (id, tenant_id, breach_id, reminder) "
            "VALUES (:i, :t, :b, 'board_24h')",
            i=uuid.uuid4(),
            t=t,
            b=breach_id,
        )
        # --- public handles (R2-0, ADR-0047) ----------------------------------------------------
        _run(
            c,
            "INSERT INTO core.public_handles (id, tenant_id, kind, key_hash, target_type, "
            "target_id, guardian_id, expires_at) VALUES (:i, :t, 'parent_notice', "
            "sha256(convert_to(:k, 'UTF8')), 'notice', :ti, :g, now() + interval '30 days')",
            i=uuid.uuid4(),
            t=t,
            k=uuid.uuid4().hex,
            ti=uuid.uuid4(),
            g=ids["guardian"],
        )
        # --- WhatsApp messaging (R2-1C, 0057_messaging_core, ADR-0043) ------------------------
        msg_account, msg_event = uuid.uuid4(), uuid.uuid4()
        _run(
            c,
            "INSERT INTO msg.accounts (id, tenant_id, mode, waba_id, phone_number_id, status, "
            "token_ciphertext) VALUES (:i, :t, 'manual_token', '1001', '2002', 'active', "
            "'\\x00')",
            i=msg_account,
            t=t,
        )
        _run(
            c,
            "INSERT INTO msg.templates (id, tenant_id, account_id, template_key, "
            "template_version, language, provider_name, status) VALUES (:i, :t, :a, "
            "'school_notice', 1, 'en', 'sos_school_notice_v1_en', 'approved')",
            i=uuid.uuid4(),
            t=t,
            a=msg_account,
        )
        _run(c, "INSERT INTO msg.settings (id, tenant_id) VALUES (:i, :t)", i=uuid.uuid4(), t=t)
        _run(
            c,
            "INSERT INTO msg.optins (id, tenant_id, guardian_id, category, seq, status, method, "
            "wording_version, decided_on) VALUES (:i, :t, :g, 'notices', 1, 'opted_out', "
            "'whatsapp_stop', 'optin-2026-10', current_date)",
            i=uuid.uuid4(),
            t=t,
            g=ids["guardian"],
        )
        _run(
            c,
            "INSERT INTO msg.join_codes (id, tenant_id, code_hash, guardian_id, categories, "
            "expires_at) VALUES (:i, :t, sha256(convert_to(:k, 'UTF8')), :g, "
            "ARRAY['notices'], now() + interval '30 days')",
            i=uuid.uuid4(),
            t=t,
            k=uuid.uuid4().hex,
            g=ids["guardian"],
        )
        # FP-06 (0107_contact_changes): a printed change-of-number slip.
        _run(
            c,
            "INSERT INTO msg.contact_changes (id, tenant_id, guardian_id, code_hash, categories, "
            "expires_at) VALUES (:i, :t, :g, sha256(convert_to(:k, 'UTF8')), "
            "ARRAY['notices'], now() + interval '14 days')",
            i=uuid.uuid4(),
            t=t,
            k=uuid.uuid4().hex,
            g=ids["guardian"],
        )
        msg_message = uuid.uuid4()
        _run(
            c,
            "INSERT INTO msg.messages (id, tenant_id, purpose, kind, language, guardian_id, "
            "student_id, source_type, source_id, dedupe_key, status) VALUES (:i, :t, "
            "'optin_stopped', 'text', 'en', :g, :s, 'inbound', :e, 'stop', 'sent')",
            i=msg_message,
            t=t,
            g=ids["guardian"],
            s=ids["student"],
            e=msg_event,
        )
        # FP-09 (0109_absence_replies): a parent's quick reply to that message (a code only).
        _run(
            c,
            "INSERT INTO msg.absence_replies (id, tenant_id, message_id, student_id, guardian_id, "
            "absent_on, reply_code, first_replied_at, replied_at) VALUES (:i, :t, :m, :s, :g, "
            "current_date, 'call_me', now(), now())",
            i=uuid.uuid4(),
            t=t,
            m=msg_message,
            g=ids["guardian"],
            s=ids["student"],
        )
        # ADR-0061 (0117_admissions_enquiries): an admitted enquiry (contact fields as opaque
        # bytes) and its timeline entry naming that message.
        enquiry = uuid.uuid4()
        _run(
            c,
            "INSERT INTO sis.admission_enquiries (id, tenant_id, academic_year_id, class_id, "
            "child_first_name, child_name_key, guardian_name_ciphertext, key_version, source, "
            "stage, assigned_membership_id, sibling_guardian_id, student_id, admitted_at, "
            "closed_at, season_closes_on, created_by) VALUES (:i, :t, :y, :c, 'Synthetic', "
            "'synthetic', convert_to('opaque', 'UTF8'), 1, 'walk_in', 'admitted', :m, :g, :s, "
            "now(), now(), current_date + 400, :u)",
            i=enquiry,
            t=t,
            y=ids["year2"],
            c=ids["class"],
            m=ids["m2"],
            g=ids["guardian"],
            s=ids["student"],
            u=u["user"],
        )
        _run(
            c,
            "INSERT INTO sis.admission_enquiry_events (id, tenant_id, enquiry_id, kind, to_stage, "
            "message_id, actor_user_id) VALUES (:i, :t, :e, 'admitted', 'admitted', :m, :u)",
            i=uuid.uuid4(),
            t=t,
            e=enquiry,
            m=msg_message,
            u=u["user"],
        )
        _run(
            c,
            "INSERT INTO msg.inbound_events (id, tenant_id, phone_bidx, phone_key_version, kind, "
            "received_at) VALUES (:i, :t, sha256(convert_to(:k, 'UTF8')), 1, 'stop', now())",
            i=msg_event,
            t=t,
            k=uuid.uuid4().hex,
        )
        _run(
            c,
            "INSERT INTO msg.provider_events (id, tenant_id, account_id, event_key, event_type) "
            "VALUES (:i, :t, :a, :k, 'inbound_message')",
            i=uuid.uuid4(),
            t=t,
            a=msg_account,
            k="in:wamid." + uuid.uuid4().hex,
        )
        # --- certificate verification code and its handle (R2-1A, 0056; ADR-0045) -------------
        verify_code = new_code()
        handle_id = uuid.uuid4()
        _run(
            c,
            "INSERT INTO core.public_handles (id, tenant_id, kind, key_hash, target_type, "
            "target_id) VALUES (:i, :t, 'cert_verify', sha256(convert_to(:k, 'UTF8')), "
            "'certificate', :ti)",
            i=handle_id,
            t=t,
            k=verify_code,
            ti=ids["cert"],
        )
        _run(
            c,
            "INSERT INTO sis.certificate_verifications (id, tenant_id, certificate_id, code, "
            "handle_id, created_reason, created_by) VALUES (:i, :t, :c, :k, :h, 'issued', :m)",
            i=uuid.uuid4(),
            t=t,
            c=ids["cert"],
            k=verify_code,
            h=handle_id,
            m=ids["m1"],
        )
        # --- register-photo extraction -------------------------------------------------------
        _run(
            c,
            "INSERT INTO sis.extraction_batches (id, tenant_id, provider, created_by, "
            "created_by_membership, page_count, status) VALUES "
            "(:i, :t, 'fake', :u, :m, 1, 'review')",
            i=ids["xbatch"],
            t=t,
            u=u["user"],
            m=ids["m1"],
        )
        _run(
            c,
            "INSERT INTO sis.extraction_pages (id, tenant_id, batch_id, document_id, "
            "document_version_no, page_no, seq, status) VALUES "
            "(:i, :t, :b, :d, 1, 1, 1, 'done')",
            i=ids["xpage"],
            t=t,
            b=ids["xbatch"],
            d=ids["doc"],
        )
        _run(
            c,
            "INSERT INTO sis.extraction_items (id, tenant_id, batch_id, page_id, document_id, "
            "page_no, row_index, fields) VALUES (:i, :t, :b, :p, :d, 1, 0, '{}')",
            i=ids["xitem"],
            t=t,
            b=ids["xbatch"],
            p=ids["xpage"],
            d=ids["doc"],
        )
        # --- ops ----------------------------------------------------------------------------
        _run(
            c,
            "INSERT INTO ops.exports (id, tenant_id, kind, layout_version, formats, student_ids, "
            "student_count, requested_by, requested_by_membership, columns, status, job_id) "
            "VALUES (:i, :t, 'student_list', 1, ARRAY['csv'], ARRAY[:s]::uuid[], 1, :u, :m, "
            "ARRAY['admission_no'], 'queued', :j)",
            i=ids["export"],
            t=t,
            s=ids["student"],
            u=u["user"],
            m=ids["m1"],
            j=ids["job"],
        )
        _run(
            c,
            "INSERT INTO ops.export_files (id, tenant_id, export_id, format, object_key, "
            "content_type, size_bytes, sha256) VALUES (:i, :t, :e, 'csv', :k, 'text/csv', 1, :sha)",
            i=ids["efile"],
            t=t,
            e=ids["export"],
            k=f"t/{t}/exports/{ids['export']}/students.csv",
            sha=hashlib.sha256(b"csv").digest(),
        )
        _run(
            c,
            "INSERT INTO ops.tenant_exports (id, tenant_id, requested_by, "
            "requested_by_membership, job_id) VALUES (:i, :t, :u, :m, :j)",
            i=uuid.uuid4(),
            t=t,
            u=u["user"],
            m=ids["m1"],
            j=ids["job"],
        )
        _run(
            c,
            "INSERT INTO ops.retention_settings (id, tenant_id, rules, updated_by) "
            "VALUES (:i, :t, '{\"import_raw_files\": 30}', :u)",
            i=uuid.uuid4(),
            t=t,
            u=u["user"],
        )
        _run(
            c,
            "INSERT INTO ops.notifications (id, tenant_id, recipient_membership_id, template_key) "
            "VALUES (:i, :t, :m, 'imports.committed')",
            i=ids["note"],
            t=t,
            m=ids["m1"],
        )
        _run(
            c,
            "INSERT INTO ops.break_glass_grants (id, tenant_id, platform_user_id, reason, scope, "
            "status) VALUES (:i, :t, :p, 'Synthetic support request', '{}', 'requested')",
            i=ids["bg"],
            t=t,
            p=uuid.uuid4(),
        )
        _run(
            c,
            "INSERT INTO ops.idempotency_keys (tenant_id, user_id, key, method, route, "
            "request_sha256, status) VALUES (:t, :u, :k, 'POST', '/api/v1/students', :sha, "
            "'in_progress')",
            t=t,
            u=u["user"],
            k=f"idem-{uuid.uuid4().hex}",
            sha=hashlib.sha256(b"req").digest(),
        )
        _run(
            c,
            "INSERT INTO ops.outbox (id, tenant_id, event_type, payload) "
            "VALUES (:i, :t, 'students.changed', '{}')",
            i=ids["outbox"],
            t=t,
        )
        # --- circulars, tasks and parent notices (M4, 0034_circulars) ------------------------
        reading, task = uuid.uuid4(), uuid.uuid4()
        _run(
            c,
            "INSERT INTO kb.circular_readings (id, tenant_id, document_id, version_id, "
            "version_no, status, completed_at) VALUES (:i, :t, :d, :v, 1, 'ready', now())",
            i=reading,
            t=t,
            d=ids["doc"],
            v=ids["ver"],
        )
        _run(
            c,
            "INSERT INTO ops.tasks (id, tenant_id, title, owner_membership_id, due_on, source, "
            "document_id, citation, created_by, created_by_membership) VALUES (:i, :t, "
            "'Synthetic task', :m, '2026-10-15', 'circular', :d, CAST(:cit AS jsonb), :u, :m)",
            i=task,
            t=t,
            m=ids["m1"],
            d=ids["doc"],
            cit='{"source": "sos://doc/' + str(ids["doc"]) + '/v1#p1", "quote": "synthetic"}',
            u=u["user"],
        )
        _run(
            c,
            "INSERT INTO kb.circular_suggestions (id, tenant_id, reading_id, position, title, "
            "due_on, citation, status, task_id, decided_by, decided_at) VALUES (:i, :t, :r, 1, "
            "'Synthetic deadline', '2026-10-15', CAST(:cit AS jsonb), 'confirmed', :k, :u, now())",
            i=uuid.uuid4(),
            t=t,
            r=reading,
            cit='{"source": "sos://doc/' + str(ids["doc"]) + '/v1#p1", "quote": "synthetic"}',
            k=task,
            u=u["user"],
        )
        # --- portal calendar (R3-1D, 0064_portal_calendar): a confirmation with a document and
        # an owner, a portal task and its reminder (append-only; references ops.tasks) ----------
        _run(
            c,
            "INSERT INTO ops.portal_calendar_dates (id, tenant_id, academic_year_id, event_key, "
            "opens_on, closes_on, source_kind, document_id, owner_membership_id, confirmed_by, "
            "confirmed_by_membership) VALUES (:i, :t, :y, 'bseap_ssc_2027_nominal_roll', "
            "'2027-02-01', '2027-02-05', 'circular', :d, :m, :u, :m)",
            i=uuid.uuid4(),
            t=t,
            y=ids["year1"],
            d=ids["doc"],
            m=ids["m1"],
            u=u["user"],
        )
        portal_task = uuid.uuid4()
        _run(
            c,
            "INSERT INTO ops.tasks (id, tenant_id, title, owner_membership_id, due_on, source, "
            "portal_event_key, created_by, created_by_membership) VALUES (:i, :t, "
            "'Synthetic portal task', :m, '2027-02-05', 'portal_calendar', "
            "'bseap_ssc_2027_nominal_roll', :u, :m)",
            i=portal_task,
            t=t,
            m=ids["m1"],
            u=u["user"],
        )
        _run(
            c,
            "INSERT INTO ops.portal_reminders (id, tenant_id, academic_year_id, event_key, "
            "lead_day, closes_on, task_id, notified) VALUES (:i, :t, :y, "
            "'bseap_ssc_2027_nominal_roll', 14, '2027-02-05', :k, 1)",
            i=uuid.uuid4(),
            t=t,
            y=ids["year1"],
            k=portal_task,
        )
        # --- weekly brief (FA-05, 0095_weekly_brief): a stored week and a member's choice ----
        _run(
            c,
            "INSERT INTO ops.weekly_briefs (id, tenant_id, week_start, counts) "
            "VALUES (:i, :t, '2026-11-02', CAST('{\"v\": 1}' AS jsonb))",
            i=uuid.uuid4(),
            t=t,
        )
        _run(
            c,
            "INSERT INTO ops.brief_preferences (tenant_id, membership_id, email) "
            "VALUES (:t, :m, true)",
            t=t,
            m=ids["m1"],
        )
        parent_notice = uuid.uuid4()
        _run(
            c,
            "INSERT INTO ops.parent_notices (id, tenant_id, source, document_id, created_by) "
            "VALUES (:i, :t, 'circular', :d, :u)",
            i=parent_notice,
            t=t,
            d=ids["doc"],
            u=u["user"],
        )
        # --- WhatsApp sending (R2-3G, 0061_messaging_sends): a preview and a run ------------
        _run(
            c,
            "INSERT INTO msg.broadcasts (id, tenant_id, notice_id, section_ids, requested_by, "
            "expires_at) VALUES (:i, :t, :n, ARRAY[:s]::uuid[], :u, now())",
            i=uuid.uuid4(),
            t=t,
            n=parent_notice,
            s=uuid.uuid4(),
            u=u["user"],
        )
        _run(
            c,
            "INSERT INTO msg.send_runs (id, tenant_id, job, run_on) VALUES "
            "(:i, :t, 'absence_alerts', current_date)",
            i=uuid.uuid4(),
            t=t,
        )
        # --- FP-02 urgent closure messages (0093_msg_reach_closure) -------------------------
        closure = uuid.uuid4()
        _run(
            c,
            "INSERT INTO msg.closures (id, tenant_id, whole_school, closed_from, closed_to, "
            "reason_code, sent_by, notice_text) VALUES (:i, :t, true, current_date, "
            "current_date, 'weather', :u, 'Synthetic closure order text')",
            i=closure,
            t=t,
            u=u["user"],
        )
        # --- FP-02 follow-up: the reopening message of that closure (0100_closure_reopen) ----
        _run(
            c,
            "INSERT INTO msg.closure_reopenings (id, tenant_id, closure_id, reopens_on, sent_by) "
            "VALUES (:i, :t, :c, current_date + 1, :u)",
            i=uuid.uuid4(),
            t=t,
            c=closure,
            u=u["user"],
        )
        # --- CBSE disclosure (R3-1C, 0065_disclosure): a draft, a snapshot and its document --
        snapshot = uuid.uuid4()
        _run(
            c,
            "INSERT INTO ops.disclosure_drafts (id, tenant_id, format_key, format_version) "
            "VALUES (:i, :t, 'cbse-appendix-ix', 1)",
            i=uuid.uuid4(),
            t=t,
        )
        _run(
            c,
            "INSERT INTO ops.disclosure_snapshots (id, tenant_id, format_key, format_version, "
            "content, content_sha256, published_by) VALUES (:i, :t, 'cbse-appendix-ix', 1, "
            "CAST('{}' AS jsonb), decode(repeat('ab', 32), 'hex'), :u)",
            i=snapshot,
            t=t,
            u=u["user"],
        )
        _run(
            c,
            "INSERT INTO ops.disclosure_snapshot_documents (id, tenant_id, snapshot_id, n, "
            "item_key, document_id, version_id, title) VALUES (:i, :t, :s, 1, 'fire_safety', "
            ":d, :v, 'Synthetic fire certificate')",
            i=uuid.uuid4(),
            t=t,
            s=snapshot,
            d=ids["doc"],
            v=ids["ver"],
        )
        # --- FC-01 (0096_compliance_register): a renewed certificate and its predecessor -----
        renewed = uuid.uuid4()
        _run(
            c,
            "INSERT INTO ops.compliance_certificates (id, tenant_id, kind, valid_until, "
            "document_id, owner_membership_id, recorded_by) VALUES (:i, :t, 'fire_noc', "
            "current_date + 300, :d, :m, :u)",
            i=renewed,
            t=t,
            d=ids["doc"],
            m=ids["m1"],
            u=u["user"],
        )
        _run(
            c,
            "INSERT INTO ops.compliance_certificates (id, tenant_id, kind, valid_until, status, "
            "superseded_by, superseded_at, recorded_by) VALUES (:i, :t, 'fire_noc', "
            "current_date - 10, 'superseded', :s, now(), :u)",
            i=uuid.uuid4(),
            t=t,
            s=renewed,
            u=u["user"],
        )
        # --- FC-09/FC-10 (0098_drills_policies): a drill, a policy and an acknowledgement ----
        _run(
            c,
            "INSERT INTO ops.compliance_checks (id, tenant_id, kind, done_on, participants_count, "
            "led_by_membership_id, document_id, recorded_by) VALUES (:i, :t, 'fire_drill', "
            "current_date - 3, 250, :m, :d, :u)",
            i=uuid.uuid4(),
            t=t,
            m=ids["m1"],
            d=ids["doc"],
            u=u["user"],
        )
        policy_id = uuid.uuid4()
        _run(
            c,
            "INSERT INTO ops.compliance_policies (id, tenant_id, title, document_id, ack_roles, "
            "review_due, created_by) VALUES (:i, :t, 'Child protection policy', :d, "
            "ARRAY['teacher'], current_date + 300, :u)",
            i=policy_id,
            t=t,
            d=ids["doc"],
            u=u["user"],
        )
        _run(
            c,
            "INSERT INTO ops.compliance_policy_acks (id, tenant_id, policy_id, "
            "document_version_id, membership_id, user_id) VALUES (:i, :t, :p, :v, :m, :u)",
            i=uuid.uuid4(),
            t=t,
            p=policy_id,
            v=ids["ver"],
            m=ids["m1"],
            u=u["user"],
        )
        # --- FR-WEL (0116_wellbeing): the wellbeing guidelines records and one referral -------
        _run(
            c,
            "INSERT INTO ops.wellbeing_profile (id, tenant_id, policy_id, grievance_membership_id, "
            "updated_by) VALUES (:i, :t, :p, :m, :u)",
            i=uuid.uuid4(),
            t=t,
            p=policy_id,
            m=ids["m1"],
            u=u["user"],
        )
        wb_service = uuid.uuid4()
        _run(
            c,
            "INSERT INTO ops.wellbeing_services (id, tenant_id, kind, name, phone, verified_on, "
            "display, created_by) VALUES (:i, :t, 'mental_health_service', 'District mental "
            "health programme', '0866 2400 000', current_date - 5, true, :u)",
            i=wb_service,
            t=t,
            u=u["user"],
        )
        wb_session = uuid.uuid4()
        _run(
            c,
            "INSERT INTO ops.wellbeing_sessions (id, tenant_id, audience, held_on, topic, trainer, "
            "document_id, recorded_by) VALUES (:i, :t, 'staff', current_date - 20, "
            "'psychological_first_aid', 'District mental health team', :d, :u)",
            i=wb_session,
            t=t,
            d=ids["doc"],
            u=u["user"],
        )
        _run(
            c,
            "INSERT INTO ops.wellbeing_session_attendees (id, tenant_id, session_id, "
            "membership_id) VALUES (:i, :t, :s, :m)",
            i=uuid.uuid4(),
            t=t,
            s=wb_session,
            m=ids["m1"],
        )
        _run(
            c,
            "INSERT INTO ops.wellbeing_confirmations (id, tenant_id, duty, confirmed_on, "
            "confirmed_by) VALUES (:i, :t, 'no_segregation', current_date - 1, :u)",
            i=uuid.uuid4(),
            t=t,
            u=u["user"],
        )
        _run(
            c,
            "INSERT INTO sis.wellbeing_referral_settings (id, tenant_id, enabled, "
            "counsellor_membership_id, changed_by) VALUES (:i, :t, true, :m, :u)",
            i=uuid.uuid4(),
            t=t,
            m=ids["m1"],
            u=u["user"],
        )
        _run(
            c,
            "INSERT INTO sis.wellbeing_referrals (id, tenant_id, student_id, service_id, "
            "referred_on, referred_by_membership_id, created_by) VALUES (:i, :t, :s, :v, "
            "current_date - 2, :m, :u)",
            i=uuid.uuid4(),
            t=t,
            s=ids["student"],
            v=wb_service,
            m=ids["m1"],
            u=u["user"],
        )
        # --- FA-06 (0099_knowledge_gaps): a gap closed by the verified answer, and its mark --
        gap = uuid.uuid4()
        _run(
            c,
            "INSERT INTO kb.knowledge_gaps (id, tenant_id, question_ciphertext, question_hmac, "
            "key_version, not_found_count, first_seen_at, last_seen_at, status, resolution, "
            "verified_answer_id, closed_by, closed_at) VALUES (:i, :t, '\\x0a', :h, 1, 1, now(), "
            "now(), 'closed', 'verified_answer', :a, :m, now())",
            i=gap,
            t=t,
            h=hashlib.sha256(b"gap").digest(),
            a=ids["answer"],
            m=ids["m1"],
        )
        _run(
            c,
            "INSERT INTO kb.knowledge_gap_queries (tenant_id, query_id, gap_id, signal) "
            "VALUES (:t, :q, :g, 'not_found')",
            t=t,
            q=ids["query"],
            g=gap,
        )
        # --- FC-07 (0101_inspection_packs): a generated pack -------------------------------
        _run(
            c,
            "INSERT INTO ops.inspection_packs (id, tenant_id, pack_key, pack_version, pack_label, "
            "authority, verified, items, counts, generated_by) VALUES (:i, :t, 'fire_inspection', "
            "1, 'Fire department inspection', 'State fire services department', false, '[]', "
            "'{}', :u)",
            i=uuid.uuid4(),
            t=t,
            u=u["user"],
        )
        # --- FO-09 (0102_tc_requests): a TC request linked to the pending TC ---------------
        _run(
            c,
            "INSERT INTO sis.tc_requests (id, tenant_id, student_id, status, received_on, "
            "channel, certificate_id, received_by, preparing_by, preparing_at) VALUES "
            "(:i, :t, :s, 'in_preparation', '2026-06-01', 'paper', :cert, :m, :m, now())",
            i=uuid.uuid4(),
            t=t,
            s=ids["student2"],
            cert=ids["cert2"],
            m=ids["m1"],
        )
        # --- student timeline and early warning (M5, 0035_student_insights) ---------------
        exam, flag, mark = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
        _run(
            c,
            "INSERT INTO sis.attendance_marks (id, tenant_id, student_id, section_id, on_date, "
            "status, recorded_by) VALUES (:i, :t, :s, :sec, '2026-07-01', 'absent', :u)",
            i=uuid.uuid4(),
            t=t,
            s=ids["student"],
            sec=ids["section"],
            u=u["user"],
        )
        _run(
            c,
            "INSERT INTO sis.exams (id, tenant_id, academic_year_id, name, held_on, created_by) "
            "VALUES (:i, :t, :y, 'Synthetic unit test', '2026-07-15', :u)",
            i=exam,
            t=t,
            y=ids["year1"],
            u=u["user"],
        )
        _run(
            c,
            "INSERT INTO sis.exam_marks (id, tenant_id, exam_id, student_id, section_id, "
            "subject, max_marks, marks, recorded_by) VALUES (:i, :t, :e, :s, :sec, 'Maths', "
            "50, 20, :u)",
            i=mark,
            t=t,
            e=exam,
            s=ids["student"],
            sec=ids["section"],
            u=u["user"],
        )
        # FT-06 (0089_school_calendar): the year's calendar and one class holiday.
        _run(
            c,
            "INSERT INTO sis.school_calendars (id, tenant_id, academic_year_id, created_by, "
            "updated_by) VALUES (:i, :t, :y, :u, :u)",
            i=uuid.uuid4(),
            t=t,
            y=ids["year1"],
            u=u["user"],
        )
        _run(
            c,
            "INSERT INTO sis.calendar_entries (id, tenant_id, academic_year_id, class_id, kind, "
            "name, starts_on, ends_on, created_by) VALUES (:i, :t, :y, :c, 'holiday', "
            "'Synthetic holiday', '2026-08-15', '2026-08-15', :u)",
            i=uuid.uuid4(),
            t=t,
            y=ids["year1"],
            c=ids["class"],
            u=u["user"],
        )
        # FT-02 (0106_subject_catalogue): a catalogue subject, its teacher in the section, and
        # the paper above linked to it.
        subject = uuid.uuid4()
        _run(
            c,
            "INSERT INTO sis.subjects (id, tenant_id, academic_year_id, class_id, code, name, "
            "created_by, updated_by) VALUES (:i, :t, :y, :c, 'MAT', 'Mathematics', :u, :u)",
            i=subject,
            t=t,
            y=ids["year1"],
            c=ids["class"],
            u=u["user"],
        )
        _run(
            c,
            "INSERT INTO sis.subject_allocations (id, tenant_id, membership_id, section_id, "
            "subject_id, created_by) VALUES (:i, :t, :m, :sec, :subj, :u)",
            i=uuid.uuid4(),
            t=t,
            m=ids["m1"],
            sec=ids["section"],
            subj=subject,
            u=u["user"],
        )
        _run(
            c,
            "UPDATE sis.exam_marks SET subject_id = :subj WHERE id = :m",
            subj=subject,
            m=mark,
        )
        # F10 (0134_exam_seating, ADR-0074): a paper, a room, a locked plan with its room, the
        # student's seat and an invigilator.
        _run(
            c,
            "INSERT INTO sis.exam_schedule_entries (id, tenant_id, exam_id, class_id, subject_id, "
            "sits_on, session, starts_at, ends_at, created_by, updated_by) VALUES (:i, :t, :e, "
            ":c, :subj, '2026-07-15', 'FN', '09:30', '12:30', :u, :u)",
            i=uuid.uuid4(),
            t=t,
            e=exam,
            c=ids["class"],
            subj=subject,
            u=u["user"],
        )
        exam_room, seating_plan = uuid.uuid4(), uuid.uuid4()
        _run(
            c,
            "INSERT INTO sis.exam_rooms (id, tenant_id, name, bench_rows, bench_columns, "
            "seats_per_bench, created_by, updated_by) VALUES (:i, :t, 'Synthetic Room 1', 5, 4, "
            "2, :u, :u)",
            i=exam_room,
            t=t,
            u=u["user"],
        )
        _run(
            c,
            "INSERT INTO sis.seating_plans (id, tenant_id, exam_id, sits_on, session, status, "
            "algorithm, students, locked_at, locked_by, created_by, updated_by) VALUES (:i, :t, "
            ":e, '2026-07-15', 'FN', 'locked', 'interleave-v1', 1, now(), :u, :u, :u)",
            i=seating_plan,
            t=t,
            e=exam,
            u=u["user"],
        )
        _run(
            c,
            "INSERT INTO sis.seating_plan_rooms (id, tenant_id, plan_id, room_id, position, "
            "bench_rows, bench_columns, seats_per_bench) VALUES (:i, :t, :p, :r, 1, 5, 4, 2)",
            i=uuid.uuid4(),
            t=t,
            p=seating_plan,
            r=exam_room,
        )
        _run(
            c,
            "INSERT INTO sis.seat_assignments (id, tenant_id, plan_id, room_id, student_id, "
            "section_id, bench_row, bench_column, bench_seat, updated_by) VALUES (:i, :t, :p, :r, "
            ":s, :sec, 1, 1, 1, :u)",
            i=uuid.uuid4(),
            t=t,
            p=seating_plan,
            r=exam_room,
            s=ids["student"],
            sec=ids["section"],
            u=u["user"],
        )
        _run(
            c,
            "INSERT INTO sis.invigilation_duties (id, tenant_id, plan_id, room_id, membership_id, "
            "created_by) VALUES (:i, :t, :p, :r, :m, :u)",
            i=uuid.uuid4(),
            t=t,
            p=seating_plan,
            r=exam_room,
            m=ids["m1"],
            u=u["user"],
        )
        # FT-03 / FT-04 (0114_report_cards): the class's scheme, the exam as SA1, a derived
        # result, settings with the logo document, a remark, a batch and its card (with a PDF).
        _run(
            c,
            "INSERT INTO sis.class_schemes (id, tenant_id, academic_year_id, class_id, scheme_key, "
            "scheme_version, weights, created_by, updated_by) VALUES (:i, :t, :y, :c, "
            "'bseap-cce', 1, '{\"formative\": 20, \"summative\": 80}', :u, :u)",
            i=uuid.uuid4(),
            t=t,
            y=ids["year1"],
            c=ids["class"],
            u=u["user"],
        )
        _run(
            c,
            "UPDATE sis.exams SET scheme_key = 'bseap-cce', exam_type = 'SA1' WHERE id = :e",
            e=exam,
        )
        _run(
            c,
            "INSERT INTO sis.subject_results (id, tenant_id, academic_year_id, class_id, "
            "student_id, subject_id, period, scheme_key, scheme_version, percent, grade, "
            "components, exam_ids) VALUES (:i, :t, :y, :c, :s, :subj, 'T1', 'bseap-cce', 1, 40, "
            "'D', '[]', ARRAY[:e]::uuid[])",
            i=uuid.uuid4(),
            t=t,
            y=ids["year1"],
            c=ids["class"],
            s=ids["student"],
            subj=subject,
            e=exam,
        )
        _run(
            c,
            "INSERT INTO sis.report_card_settings (id, tenant_id, print_rank, logo_document_id, "
            "updated_by) VALUES (:i, :t, false, :d, :u)",
            i=uuid.uuid4(),
            t=t,
            d=ids["doc"],
            u=u["user"],
        )
        _run(
            c,
            "INSERT INTO sis.report_card_remarks (id, tenant_id, academic_year_id, student_id, "
            "section_id, period, remark, written_by) VALUES (:i, :t, :y, :s, :sec, 'T1', "
            "'Synthetic remark.', :u)",
            i=uuid.uuid4(),
            t=t,
            y=ids["year1"],
            s=ids["student"],
            sec=ids["section"],
            u=u["user"],
        )
        batch = uuid.uuid4()
        _run(
            c,
            "INSERT INTO sis.report_card_batches (id, tenant_id, academic_year_id, section_id, "
            "period, scheme_key, scheme_version, generated_by) VALUES (:i, :t, :y, :sec, 'T1', "
            "'bseap-cce', 1, :u)",
            i=batch,
            t=t,
            y=ids["year1"],
            sec=ids["section"],
            u=u["user"],
        )
        _run(
            c,
            "INSERT INTO sis.report_cards (id, tenant_id, batch_id, student_id, generation, "
            "content, content_sha256, document_id, pdf_generation, pdf_status) VALUES (:i, :t, "
            ":b, :s, 1, '{}', :h, :d, 1, 'ready')",
            i=uuid.uuid4(),
            t=t,
            b=batch,
            s=ids["student"],
            h=b"\x00" * 32,
            d=ids["doc"],
        )
        # ADR-0066 (0121_hpc_cards): the class's HPC format, one entry, a batch and its card
        # (with a PDF).
        _run(
            c,
            "INSERT INTO sis.hpc_class_formats (id, tenant_id, academic_year_id, class_id, "
            "format_key, format_version, created_by, updated_by) VALUES (:i, :t, :y, :c, "
            "'parakh-preparatory', 1, :u, :u)",
            i=uuid.uuid4(),
            t=t,
            y=ids["year1"],
            c=ids["class"],
            u=u["user"],
        )
        _run(
            c,
            "INSERT INTO sis.hpc_entries (id, tenant_id, academic_year_id, student_id, "
            "section_id, term, format_key, format_version, part, domain_key, item_key, level, "
            "recorded_by) VALUES (:i, :t, :y, :s, :sec, 'T1', 'parakh-preparatory', 1, "
            "'teacher', 'mathematics', 'numbers', 2, :u)",
            i=uuid.uuid4(),
            t=t,
            y=ids["year1"],
            s=ids["student"],
            sec=ids["section"],
            u=u["user"],
        )
        hpc_batch = uuid.uuid4()
        _run(
            c,
            "INSERT INTO sis.hpc_batches (id, tenant_id, academic_year_id, section_id, term, "
            "format_key, format_version, generated_by) VALUES (:i, :t, :y, :sec, 'T1', "
            "'parakh-preparatory', 1, :u)",
            i=hpc_batch,
            t=t,
            y=ids["year1"],
            sec=ids["section"],
            u=u["user"],
        )
        _run(
            c,
            "INSERT INTO sis.hpc_cards (id, tenant_id, batch_id, student_id, generation, "
            "content, content_sha256, document_id, pdf_generation, pdf_status) VALUES (:i, :t, "
            ":b, :s, 1, '{}', :h, :d, 1, 'ready')",
            i=uuid.uuid4(),
            t=t,
            b=hpc_batch,
            s=ids["student"],
            h=b"\x00" * 32,
            d=ids["doc"],
        )
        # FT-10 (0118_board_marks): the exam chosen for a board marks component.
        _run(
            c,
            "INSERT INTO sis.dq_board_mark_sources (id, tenant_id, academic_year_id, "
            "profile_key, component_key, exam_id, created_by, updated_by) VALUES (:i, :t, :y, "
            "'cbse-ia-x-2027', 'internal_assessment', :e, :u, :u)",
            i=uuid.uuid4(),
            t=t,
            y=ids["year1"],
            e=exam,
            u=u["user"],
        )
        # Wave F7 (0122_ptm_pack): a parent-teacher meeting, its section and one family's slot.
        meeting = uuid.uuid4()
        _run(
            c,
            "INSERT INTO sis.ptm_events (id, tenant_id, academic_year_id, title, period, "
            "held_on, starts_at, ends_at, slot_minutes, attendance_from, attendance_to, "
            "created_by, updated_by) VALUES (:i, :t, :y, 'Synthetic PTM', 'T1', '2026-11-21', "
            "'10:00', '12:00', 10, '2026-06-12', '2026-11-20', :u, :u)",
            i=meeting,
            t=t,
            y=ids["year1"],
            u=u["user"],
        )
        _run(
            c,
            "INSERT INTO sis.ptm_sections (id, tenant_id, ptm_id, section_id) "
            "VALUES (:i, :t, :p, :sec)",
            i=uuid.uuid4(),
            t=t,
            p=meeting,
            sec=ids["section"],
        )
        _run(
            c,
            "INSERT INTO sis.ptm_slots (id, tenant_id, ptm_id, section_id, student_id, "
            "starts_at, assigned_by, attended, attendance_by, attendance_at) VALUES (:i, :t, :p, "
            ":sec, :s, '10:00', :u, true, :u, now())",
            i=uuid.uuid4(),
            t=t,
            p=meeting,
            sec=ids["section"],
            s=ids["student"],
            u=u["user"],
        )
        # FC-05 (0123_committees): a committee, a staff and a typed member, one meeting.
        committee = uuid.uuid4()
        _run(
            c,
            "INSERT INTO ops.committees (id, tenant_id, kind, term_start, list_document_id, "
            "created_by) VALUES (:i, :t, 'school_safety_committee', '2026-06-01', :d, :u)",
            i=committee,
            t=t,
            d=ids["doc"],
            u=u["user"],
        )
        staff_seat = uuid.uuid4()
        _run(
            c,
            "INSERT INTO ops.committee_members (id, tenant_id, committee_id, category, "
            "membership_id, role, from_on, created_by) VALUES (:i, :t, :c, 'staff', :m, "
            "'chairperson', '2026-06-01', :u)",
            i=staff_seat,
            t=t,
            c=committee,
            m=ids["m1"],
            u=u["user"],
        )
        _run(
            c,
            "INSERT INTO ops.committee_members (id, tenant_id, committee_id, category, name, "
            "role, from_on, created_by) VALUES (:i, :t, :c, 'parent', 'Synthetic Parent', "
            "'parent_member', '2026-06-01', :u)",
            i=uuid.uuid4(),
            t=t,
            c=committee,
            u=u["user"],
        )
        _run(
            c,
            "INSERT INTO ops.committee_meetings (id, tenant_id, committee_id, held_on, "
            "attendee_ids, minutes_document_id, recorded_by) VALUES (:i, :t, :c, '2026-07-01', "
            "ARRAY[CAST(:a AS uuid)], :d, :u)",
            i=uuid.uuid4(),
            t=t,
            c=committee,
            a=staff_seat,
            d=ids["doc"],
            u=u["user"],
        )
        # --- ADR-0067 (0123_staff_register): a register person linked to m1, a verification
        # with evidence, a policy briefing and its attendance ------------------------------------
        staff_person = uuid.uuid4()
        _run(
            c,
            "INSERT INTO ops.staff_members (id, tenant_id, full_name, designation, category, "
            "membership_id, created_by, updated_by) VALUES (:i, :t, 'Synthetic Driver Ravi', "
            "'Bus driver', 'transport', :m, :u, :u)",
            i=staff_person,
            t=t,
            m=ids["m1"],
            u=u["user"],
        )
        _run(
            c,
            "INSERT INTO ops.staff_verifications (id, tenant_id, staff_id, kind, received_on, "
            "result, valid_until, document_id, recorded_by, updated_by) VALUES (:i, :t, :s, "
            "'police', current_date - 10, 'clear', current_date + 1000, :d, :u, :u)",
            i=uuid.uuid4(),
            t=t,
            s=staff_person,
            d=ids["doc"],
            u=u["user"],
        )
        staff_training = uuid.uuid4()
        _run(
            c,
            "INSERT INTO ops.staff_trainings (id, tenant_id, held_on, topic, provider, policy_id, "
            "document_id, recorded_by) VALUES (:i, :t, current_date - 4, 'policy_briefing', "
            "'Synthetic principal', :p, :d, :u)",
            i=staff_training,
            t=t,
            p=policy_id,
            d=ids["doc"],
            u=u["user"],
        )
        _run(
            c,
            "INSERT INTO ops.staff_training_attendees (id, tenant_id, training_id, staff_id) "
            "VALUES (:i, :t, :tr, :s)",
            i=uuid.uuid4(),
            t=t,
            tr=staff_training,
            s=staff_person,
        )
        # FT-01 (0084_exam_lock_enrol): one change of that mark.
        _run(
            c,
            "INSERT INTO sis.exam_mark_history (id, tenant_id, exam_id, mark_id, student_id, "
            "section_id, subject, previous_max_marks, previous_marks, previous_absent, "
            "new_max_marks, new_marks, new_absent, source, changed_by) VALUES (:i, :t, :e, :m, "
            ":s, :sec, 'Maths', 50, 18, false, 50, 20, false, 'mark', :u)",
            i=uuid.uuid4(),
            t=t,
            e=exam,
            m=mark,
            s=ids["student"],
            sec=ids["section"],
            u=u["user"],
        )
        # FT-07 (0129_attendance_eligibility): a counting window and a condonation request with
        # its supporting document.
        _run(
            c,
            "INSERT INTO sis.attendance_eligibility_settings (id, tenant_id, academic_year_id, "
            "board, starts_on, ends_on, class_codes, updated_by) VALUES (:i, :t, :y, 'CBSE', "
            "'2026-06-01', '2027-01-01', ARRAY['X','XII'], :u)",
            i=uuid.uuid4(),
            t=t,
            y=ids["year1"],
            u=u["user"],
        )
        _run(
            c,
            "INSERT INTO sis.attendance_condonations (id, tenant_id, academic_year_id, student_id, "
            "section_id, board, reason, document_id, rule_version, recommendation, "
            "recommended_by, recommended_at, status, sent_on, created_by, updated_by) VALUES "
            "(:i, :t, :y, :s, :sec, 'CBSE', 'medical', :d, 1, 'recommended', :u, now(), 'sent', "
            "'2026-12-20', :u, :u)",
            i=uuid.uuid4(),
            t=t,
            y=ids["year1"],
            s=ids["student"],
            sec=ids["section"],
            d=ids["doc"],
            u=u["user"],
        )
        # FT-07 (0133_attendance_letters): a parent letter of the append-only register.
        _run(
            c,
            "INSERT INTO sis.attendance_letters (id, tenant_id, academic_year_id, batch_id, "
            "student_id, section_id, board, kind, delivery, as_of, percent, attended_days, "
            "counted_days, threshold_percent, window_starts_on, cutoff_on, status, rule_version, "
            "text_version, issued_by) VALUES (:i, :t, :y, :b, :s, :sec, 'CBSE', "
            "'below_threshold', 'handed', '2026-11-13', 68.4, 61, 89, 75, '2026-06-01', "
            "'2027-01-01', 'at_risk', 1, 1, :u)",
            i=uuid.uuid4(),
            t=t,
            y=ids["year1"],
            b=uuid.uuid4(),
            s=ids["student"],
            sec=ids["section"],
            u=u["user"],
        )
        # FT-08 (0090_year_end): the student's confirmed annual result.
        _run(
            c,
            "INSERT INTO sis.year_results (id, tenant_id, academic_year_id, student_id, "
            "section_id, result, rule_version, confirmed_by) VALUES (:i, :t, :y, :s, :sec, "
            "'promoted', 1, :u)",
            i=uuid.uuid4(),
            t=t,
            y=ids["year1"],
            s=ids["student"],
            sec=ids["section"],
            u=u["user"],
        )
        _run(
            c,
            "INSERT INTO sis.behaviour_notes (id, tenant_id, student_id, section_id, category, "
            "noted_on, body_ciphertext, key_version, created_by, created_by_membership) VALUES "
            "(:i, :t, :s, :sec, 'concern', '2026-07-02', '\\x010001', 1, :u, :m)",
            i=uuid.uuid4(),
            t=t,
            s=ids["student"],
            sec=ids["section"],
            u=u["user"],
            m=ids["m1"],
        )
        _run(
            c,
            "INSERT INTO sis.insight_flags (id, tenant_id, student_id, section_id, indicator, "
            "rule, rules_version, basis, owner_membership_id, raised_on, due_on) VALUES "
            "(:i, :t, :s, :sec, 'attendance', 'attendance_streak', 1, 'run:2026-07-01', :m, "
            "'2026-07-03', '2026-07-10')",
            i=flag,
            t=t,
            s=ids["student"],
            sec=ids["section"],
            m=ids["m1"],
        )
        _run(
            c,
            "INSERT INTO sis.flag_actions (id, tenant_id, flag_id, kind, acted_on, created_by, "
            "created_by_membership) VALUES (:i, :t, :f, 'called_parent', '2026-07-04', :u, :m)",
            i=uuid.uuid4(),
            t=t,
            f=flag,
            u=u["user"],
            m=ids["m1"],
        )
        _run(
            c,
            "INSERT INTO sis.insight_settings (id, tenant_id, rules) VALUES (:i, :t, '{}')",
            i=uuid.uuid4(),
            t=t,
        )
        # --- Tally connector (M6, 0036_tally; ADR-0032) -------------------------------------
        code, device, sync, tparty = (uuid.uuid4() for _ in range(4))
        _run(
            c,
            "INSERT INTO ops.tally_enrolment_codes (id, tenant_id, code_hash, device_name, "
            "created_by, expires_at, used_at) VALUES (:i, :t, :h, 'Office PC', :u, "
            "now() + interval '30 minutes', now())",
            i=code,
            t=t,
            h=hashlib.sha256(f"code-{t}".encode()).digest(),
            u=u["user"],
        )
        _run(
            c,
            "INSERT INTO ops.tally_devices (id, tenant_id, name, enrolment_code_id, key_id, "
            "key_ciphertext, enrolled_by) VALUES (:i, :t, 'Office PC', :c, "
            "'tdk-abcdefghijklmnopqrst', :k, :u)",
            i=device,
            t=t,
            c=code,
            k=b"\x09" * 40,
            u=u["user"],
        )
        _run(
            c,
            "INSERT INTO ops.tally_groups (id, tenant_id, company, name) "
            "VALUES (:i, :t, 'Synthetic School', 'Sundry Debtors')",
            i=uuid.uuid4(),
            t=t,
        )
        _run(
            c,
            "INSERT INTO ops.tally_syncs (id, tenant_id, device_id, batch_id, company, as_of, "
            "groups, parties, created, updated, missing, total_due) VALUES (:i, :t, :d, :b, "
            "'Synthetic School', '2026-09-28', 1, 1, 1, 0, 0, 10.00)",
            i=sync,
            t=t,
            d=device,
            b=uuid.uuid4(),
        )
        _run(
            c,
            "INSERT INTO ops.tally_parties (id, tenant_id, company, ledger_name, group_name, "
            "closing_balance, as_of, last_sync_id) VALUES (:i, :t, 'Synthetic School', "
            "'Synthetic Ledger', 'Sundry Debtors', 10.00, '2026-09-28', :s)",
            i=tparty,
            t=t,
            s=sync,
        )
        _run(
            c,
            "INSERT INTO ops.tally_party_links (id, tenant_id, party_id, student_id, linked_by) "
            "VALUES (:i, :t, :p, :s, :u)",
            i=uuid.uuid4(),
            t=t,
            p=tparty,
            s=ids["student"],
            u=u["user"],
        )
        _run(
            c,
            "INSERT INTO ops.tally_bills (id, tenant_id, party_id, sync_id, reference, "
            "bill_date, due_date, pending) VALUES (:i, :t, :p, :s, 'Term 1', '2026-04-01', "
            "'2026-06-15', 10.00)",
            i=uuid.uuid4(),
            t=t,
            p=tparty,
            s=sync,
        )
        # FM-03 voucher export (0094_tally_vouchers): mapping, one export, one voucher record.
        texport = uuid.uuid4()
        _run(
            c,
            "INSERT INTO ops.tally_export_settings (id, tenant_id, party_mode, "
            "receivable_ledger, updated_by) VALUES (:i, :t, 'student', 'Fee receivable', :u)",
            i=uuid.uuid4(),
            t=t,
            u=u["user"],
        )
        _run(
            c,
            "INSERT INTO ops.tally_voucher_exports (id, tenant_id, period_from, period_to, "
            "include_exported, include_demand, party_mode, vouchers, new_vouchers, cash_total, "
            "file_sha256, created_by) VALUES (:i, :t, '2026-11-01', '2026-11-01', false, false, "
            "'student', 1, 1, 10.00, :h, :u)",
            i=texport,
            t=t,
            h=bytes(32),
            u=u["user"],
        )
        _run(
            c,
            "INSERT INTO ops.tally_exported_vouchers (id, tenant_id, voucher_key, kind, "
            "export_id) VALUES (:i, :t, :k, 'receipt', :e)",
            i=uuid.uuid4(),
            t=t,
            k=f"receipt:{uuid.uuid4()}",
            e=texport,
        )
        # --- R2-1B fees (0058_fees_core): one row in every fin table --------------------------
        f = {
            k: uuid.uuid4() for k in ("head", "plan", "acct", "rcpt", "conc", "adj", "canc", "rfd")
        }
        _run(
            c,
            "INSERT INTO fin.fee_settings (id, tenant_id) VALUES (:i, :t)",
            i=uuid.uuid4(),
            t=t,
        )
        _run(
            c,
            "INSERT INTO fin.fee_heads (id, tenant_id, code, name, kind, created_by) "
            "VALUES (:i, :t, 'TUI', 'Tuition', 'tuition', :m)",
            i=f["head"],
            t=t,
            m=ids["m1"],
        )
        _run(
            c,
            "INSERT INTO fin.fee_plans (id, tenant_id, academic_year_id, class_id, name, "
            "created_by) VALUES (:i, :t, :y, :k, 'Synthetic plan', :m)",
            i=f["plan"],
            t=t,
            y=ids["year1"],
            k=ids["class"],
            m=ids["m1"],
        )
        _run(
            c,
            "INSERT INTO fin.fee_plan_lines (id, tenant_id, plan_id, head_id, annual_amount) "
            "VALUES (:i, :t, :p, :h, 100)",
            i=uuid.uuid4(),
            t=t,
            p=f["plan"],
            h=f["head"],
        )
        _run(
            c,
            "INSERT INTO fin.fee_plan_instalments (id, tenant_id, plan_id, instalment_no, label, "
            "due_on, amounts) VALUES (:i, :t, :p, 1, 'Term 1', '2026-07-01', "
            "CAST(:a AS jsonb))",
            i=uuid.uuid4(),
            t=t,
            p=f["plan"],
            a=f'{{"{f["head"]}": "100.00"}}',
        )
        _run(
            c,
            "UPDATE fin.fee_plans SET status = 'active', activated_by = :m, activated_at = now() "
            "WHERE id = :i",
            i=f["plan"],
            m=ids["m1"],
        )
        _run(
            c,
            "INSERT INTO fin.student_fee_accounts (id, tenant_id, student_id, academic_year_id, "
            "plan_id, opened_by) VALUES (:i, :t, :s, :y, :p, :m)",
            i=f["acct"],
            t=t,
            s=ids["student"],
            y=ids["year1"],
            p=f["plan"],
            m=ids["m1"],
        )
        _run(
            c,
            "INSERT INTO fin.receipt_counters (id, tenant_id, series, financial_year, last_no) "
            "VALUES (:i, :t, 'RCT', '2026-27', 1)",
            i=uuid.uuid4(),
            t=t,
        )
        _run(
            c,
            "INSERT INTO fin.receipts (id, tenant_id, account_id, financial_year, receipt_no, "
            "receipt_number, receipt_date, amount, mode, collected_by, content, content_sha256, "
            "document_id) VALUES (:i, :t, :a, '2026-27', 1, 'RCT/2026-27/000001', '2026-09-01', "
            "50, 'cash', :m, '{}'::jsonb, :h, :d)",
            i=f["rcpt"],
            t=t,
            a=f["acct"],
            m=ids["m1"],
            h=b"\x00" * 32,
            d=ids["doc"],
        )
        _run(
            c,
            "INSERT INTO fin.receipt_allocations (id, tenant_id, receipt_id, instalment_no, "
            "head_id, amount) VALUES (:i, :t, :r, 1, :h, 50)",
            i=uuid.uuid4(),
            t=t,
            r=f["rcpt"],
            h=f["head"],
        )
        _run(
            c,
            "INSERT INTO fin.concessions (id, tenant_id, account_id, concession_type, basis, "
            "value, targets, reason, requested_by) VALUES (:i, :t, :a, 'merit', 'amount', 10, "
            "'[{\"instalment_no\": 1}]'::jsonb, 'Synthetic merit reason', :m)",
            i=f["conc"],
            t=t,
            a=f["acct"],
            m=ids["m1"],
        )
        _run(
            c,
            "INSERT INTO fin.adjustments (id, tenant_id, account_id, instalment_no, head_id, "
            "amount, reason_code, reason, requested_by) VALUES (:i, :t, :a, 1, :h, 5, "
            "'correction', 'Synthetic correction', :m)",
            i=f["adj"],
            t=t,
            a=f["acct"],
            h=f["head"],
            m=ids["m1"],
        )
        _run(
            c,
            "INSERT INTO fin.receipt_cancellations (id, tenant_id, receipt_id, reason_code, "
            "reason, requested_by) VALUES (:i, :t, :r, 'other', 'Synthetic cancel reason', :m)",
            i=f["canc"],
            t=t,
            r=f["rcpt"],
            m=ids["m1"],
        )
        _run(
            c,
            "INSERT INTO fin.refunds (id, tenant_id, receipt_id, account_id, amount, mode, "
            "reason, requested_by) VALUES (:i, :t, :r, :a, 5, 'cash', "
            "'Synthetic refund reason', :m)",
            i=f["rfd"],
            t=t,
            r=f["rcpt"],
            a=f["acct"],
            m=ids["m1"],
        )
        for kind, amount, extra, values in (
            ("charge", 100, "", ""),
            ("payment", -50, ", receipt_id", ", :r"),
        ):
            _run(
                c,
                "INSERT INTO fin.ledger_entries (id, tenant_id, account_id, entry_kind, amount, "
                f"instalment_no, head_id, entry_date{extra}) VALUES (:i, :t, :a, :k, :n, 1, :h, "
                f"'2026-09-01'{values})",
                i=uuid.uuid4(),
                t=t,
                a=f["acct"],
                k=kind,
                n=amount,
                h=f["head"],
                r=f["rcpt"],
            )
        _run(
            c,
            "INSERT INTO fin.day_closes (id, tenant_id, close_date, receipt_count, receipt_total, "
            "totals, closed_by) VALUES (:i, :t, '2026-09-01', 1, 50, '{}'::jsonb, :m)",
            i=uuid.uuid4(),
            t=t,
            m=ids["m1"],
        )
        # FM-06 (0083_fee_tax_cert): a tuition fee certificate.
        _run(
            c,
            "INSERT INTO fin.tax_certificates (id, tenant_id, student_id, financial_year, "
            "serial_no, serial_number, as_of, amount, receipt_count, content, content_sha256, "
            "basis_sha256, issued_by) VALUES (:i, :t, :s, '2026-27', 1, 'FTC/2026-27/00001', "
            "'2026-09-01', 50, 1, '{}'::jsonb, :h, :h, :m)",
            i=uuid.uuid4(),
            t=t,
            s=ids["student"],
            h=b"\x00" * 32,
            m=ids["m1"],
        )
        # FM-02 (0088_fee_addons): an add-on fee, one student on it and its charge.
        addon, assignment = uuid.uuid4(), uuid.uuid4()
        _run(
            c,
            "INSERT INTO fin.fee_addons (id, tenant_id, academic_year_id, head_id, label, "
            "amounts, created_by) VALUES (:i, :t, :y, :h, 'Synthetic band', "
            '\'{"1": "10.00"}\'::jsonb, :m)',
            i=addon,
            t=t,
            y=ids["year1"],
            h=f["head"],
            m=ids["m1"],
        )
        _run(
            c,
            "INSERT INTO fin.fee_addon_assignments (id, tenant_id, addon_id, account_id, head_id, "
            "start_instalment, assigned_by) VALUES (:i, :t, :d, :a, :h, 1, :m)",
            i=assignment,
            t=t,
            d=addon,
            a=f["acct"],
            h=f["head"],
            m=ids["m1"],
        )
        _run(
            c,
            "INSERT INTO fin.ledger_entries (id, tenant_id, account_id, entry_kind, amount, "
            "instalment_no, head_id, entry_date, addon_assignment_id) VALUES (:i, :t, :a, "
            "'charge', 10, 1, :h, '2026-09-01', :s)",
            i=uuid.uuid4(),
            t=t,
            a=f["acct"],
            h=f["head"],
            s=assignment,
        )
        # --- R2-2D online payments (0059_payments_online): one row in every online table ------
        o = {k: uuid.uuid4() for k in ("handle", "conn", "intent", "run")}
        _run(
            c,
            "INSERT INTO core.public_handles (id, tenant_id, kind, key_hash, target_type, "
            "target_id) VALUES (:i, :t, 'razorpay_route', :k, 'payment_connection', :c)",
            i=o["handle"],
            t=t,
            k=uuid.uuid4().bytes * 2,
            c=o["conn"],
        )
        _run(
            c,
            "INSERT INTO fin.payment_connections (id, tenant_id, mode, environment, status, "
            "key_id, key_secret_ciphertext, webhook_secret_ciphertext, route_ciphertext, "
            "route_handle_id, connected_by) VALUES (:i, :t, 'manual_keys', 'test', 'active', "
            "'rzp_test_SYNTHPURGE', '\\x01', '\\x02', '\\x03', :h, :m)",
            i=o["conn"],
            t=t,
            h=o["handle"],
            m=ids["m1"],
        )
        _run(
            c,
            "INSERT INTO fin.payment_intents (id, tenant_id, account_id, connection_id, "
            "intent_code, amount, instalments, provider_link_id, short_url, expires_at, "
            "created_via, created_by) VALUES (:i, :t, :a, :c, 'PURGE123', 50, '{1}', "
            "'plink_SYNTHPURGE', 'https://rzp.example.test/purge', now() + interval '7 days', "
            "'staff', :m)",
            i=o["intent"],
            t=t,
            a=f["acct"],
            c=o["conn"],
            m=ids["m1"],
        )
        _run(
            c,
            "INSERT INTO fin.provider_events (id, tenant_id, connection_id, event_id, event_type, "
            "payload_ciphertext) VALUES (:i, :t, :c, 'evt_SYNTHPURGE', 'payment.captured', "
            "'\\x00')",
            i=uuid.uuid4(),
            t=t,
            c=o["conn"],
        )
        _run(
            c,
            "INSERT INTO fin.provider_payments (id, tenant_id, connection_id, "
            "provider_payment_id, intent_id, amount, currency, method, status) VALUES (:i, :t, "
            ":c, 'pay_SYNTHPURGE', :n, 50, 'INR', 'upi', 'captured')",
            i=uuid.uuid4(),
            t=t,
            c=o["conn"],
            n=o["intent"],
        )
        _run(
            c,
            "INSERT INTO fin.reconciliation_runs (id, tenant_id, run_date) "
            "VALUES (:i, :t, '2026-09-01')",
            i=o["run"],
            t=t,
        )
        _run(
            c,
            "INSERT INTO fin.reconciliation_items (id, tenant_id, run_id, kind, reason_code, "
            "dedupe_key, provider_payment_id, intent_id) VALUES (:i, :t, :r, "
            "'paid_not_receipted', 'no_receipt', 'paid_not_receipted:pay_SYNTHPURGE', "
            "'pay_SYNTHPURGE', :n)",
            i=uuid.uuid4(),
            t=t,
            r=o["run"],
            n=o["intent"],
        )
        # --- R2-2E UPI (0060_fees_upi): settings, a statement, a credit and its confirmation --
        upi = {k: uuid.uuid4() for k in ("rcpt", "imp", "line")}
        _run(
            c,
            "INSERT INTO fin.receipts (id, tenant_id, account_id, financial_year, receipt_no, "
            "receipt_number, receipt_date, amount, mode, utr, collected_by, content, "
            "content_sha256) VALUES (:i, :t, :a, '2026-27', 2, 'RCT/2026-27/000002', "
            "'2026-09-01', 20, 'upi_qr', '629112345678', :m, '{}'::jsonb, :h)",
            i=upi["rcpt"],
            t=t,
            a=f["acct"],
            m=ids["m1"],
            h=b"\x00" * 32,
        )
        _run(
            c,
            "INSERT INTO fin.receipt_allocations (id, tenant_id, receipt_id, instalment_no, "
            "head_id, amount) VALUES (:i, :t, :r, 1, :h, 20)",
            i=uuid.uuid4(),
            t=t,
            r=upi["rcpt"],
            h=f["head"],
        )
        _run(
            c,
            "INSERT INTO fin.ledger_entries (id, tenant_id, account_id, entry_kind, amount, "
            "instalment_no, head_id, entry_date, receipt_id) VALUES (:i, :t, :a, 'payment', -20, "
            "1, :h, '2026-09-01', :r)",
            i=uuid.uuid4(),
            t=t,
            a=f["acct"],
            h=f["head"],
            r=upi["rcpt"],
        )
        _run(
            c,
            "INSERT INTO fin.upi_settings (id, tenant_id, payee_name, vpa, updated_by) VALUES "
            "(:i, :t, 'Synthetic School', 'synthetic.school@sbi', :m)",
            i=uuid.uuid4(),
            t=t,
            m=ids["m1"],
        )
        _run(
            c,
            "INSERT INTO fin.bank_statement_imports (id, tenant_id, preset_key, preset_version, "
            "file_kind, file_sha256, line_count, credit_count, duplicate_count, proposed_count, "
            "imported_by, file_deleted_at) VALUES (:i, :t, 'generic', 1, 'csv', :h, 1, 1, 0, 0, "
            ":m, now())",
            i=upi["imp"],
            t=t,
            h=b"\x11" * 32,
            m=ids["m1"],
        )
        _run(
            c,
            "INSERT INTO fin.bank_statement_lines (id, tenant_id, import_id, line_no, value_date, "
            "amount, ref_kind, utr_or_ref) VALUES (:i, :t, :p, 6, '2026-09-01', 20, 'utr', "
            "'629112345678')",
            i=upi["line"],
            t=t,
            p=upi["imp"],
        )
        _run(
            c,
            "INSERT INTO fin.upi_confirmations (id, tenant_id, receipt_id, statement_line_id, "
            "match_kind, confirmed_by) VALUES (:i, :t, :r, :l, 'manual', :m)",
            i=uuid.uuid4(),
            t=t,
            r=upi["rcpt"],
            l=upi["line"],
            m=ids["m1"],
        )
        # --- FM-08 (0103_bank_matching): a cheque receipt marked deposited --------------------
        chq = uuid.uuid4()
        _run(
            c,
            "INSERT INTO fin.receipts (id, tenant_id, account_id, financial_year, receipt_no, "
            "receipt_number, receipt_date, amount, mode, mode_details, collected_by, content, "
            "content_sha256) VALUES (:i, :t, :a, '2026-27', 3, 'RCT/2026-27/000003', "
            "'2026-09-01', 30, 'cheque', CAST(:md AS jsonb), :m, '{}'::jsonb, :h)",
            i=chq,
            t=t,
            a=f["acct"],
            md='{"cheque_number": "123456", "bank_name": "Synthetic Bank", '
            '"cheque_date": "2026-09-01"}',
            m=ids["m1"],
            h=b"\x00" * 32,
        )
        _run(
            c,
            "INSERT INTO fin.receipt_allocations (id, tenant_id, receipt_id, instalment_no, "
            "head_id, amount) VALUES (:i, :t, :r, 1, :h, 30)",
            i=uuid.uuid4(),
            t=t,
            r=chq,
            h=f["head"],
        )
        _run(
            c,
            "INSERT INTO fin.ledger_entries (id, tenant_id, account_id, entry_kind, amount, "
            "instalment_no, head_id, entry_date, receipt_id) VALUES (:i, :t, :a, 'payment', -30, "
            "1, :h, '2026-09-01', :r)",
            i=uuid.uuid4(),
            t=t,
            a=f["acct"],
            h=f["head"],
            r=chq,
        )
        _run(
            c,
            "INSERT INTO fin.cheque_status_events (id, tenant_id, receipt_id, status, event_date, "
            "source, recorded_by) VALUES (:i, :t, :r, 'deposited', '2026-09-02', 'manual', :m)",
            i=uuid.uuid4(),
            t=t,
            r=chq,
            m=ids["m1"],
        )
        # --- ADR-0064 UPI Autopay (0112_upi_autopay): switch, plan, mandate and a debit -------
        mandate = uuid.uuid4()
        _run(
            c,
            "INSERT INTO fin.autopay_settings (id, tenant_id, enabled, updated_by) "
            "VALUES (:i, :t, true, :m)",
            i=uuid.uuid4(),
            t=t,
            m=ids["m1"],
        )
        _run(
            c,
            "INSERT INTO fin.autopay_plans (id, tenant_id, plan_id, enabled_by) "
            "VALUES (:i, :t, :p, :m)",
            i=uuid.uuid4(),
            t=t,
            p=f["plan"],
            m=ids["m1"],
        )
        _run(
            c,
            "INSERT INTO fin.autopay_mandates (id, tenant_id, account_id, connection_id, "
            "mandate_code, status, max_amount, provider_link_id, provider_customer_id, "
            "provider_token_id, short_url, link_expires_at, mandate_expires_at, guardian_id, "
            "activated_at) VALUES (:i, :t, :a, :c, 'PURGE123', 'active', 15000, "
            "'inv_SYNTHPURGE', 'cust_SYNTHPURGE', 'token_SYNTHPURGE', "
            "'https://rzp.example.test/purge/autopay', now() + interval '7 days', "
            "now() + interval '400 days', :g, now())",
            i=mandate,
            t=t,
            a=f["acct"],
            c=o["conn"],
            g=ids["guardian"],
        )
        _run(
            c,
            "INSERT INTO fin.autopay_debits (id, tenant_id, mandate_id, account_id, "
            "instalment_no, due_on, attempt_no, amount, status, provider_order_id, notified_at, "
            "debit_after, outcome_at, failure_code) VALUES (:i, :t, :d, :a, 1, '2026-09-05', 1, "
            "20, 'failed', 'order_SYNTHPURGE', now() - interval '2 days', now() - interval "
            "'1 day', now(), 'debit_failed')",
            i=uuid.uuid4(),
            t=t,
            d=mandate,
            a=f["acct"],
        )
        # --- ADR-0063 (0115_fee_financing): a partner settlement posted as a receipt ----------
        fin_ids = {k: uuid.uuid4() for k in ("partner", "financed", "imp", "line", "rcpt")}
        _run(
            c,
            "INSERT INTO fin.financing_settings (id, tenant_id, enabled, updated_by) "
            "VALUES (:i, :t, true, :m)",
            i=uuid.uuid4(),
            t=t,
            m=ids["m1"],
        )
        _run(
            c,
            "INSERT INTO fin.financing_partners (id, tenant_id, partner_key, display_name, "
            "created_by) VALUES (:i, :t, 'jodo', 'Jodo', :m)",
            i=fin_ids["partner"],
            t=t,
            m=ids["m1"],
        )
        _run(
            c,
            "INSERT INTO fin.receipts (id, tenant_id, account_id, financial_year, receipt_no, "
            "receipt_number, receipt_date, amount, mode, mode_details, collected_by, content, "
            "content_sha256) VALUES (:i, :t, :a, '2026-27', 4, 'RCT/2026-27/000004', "
            "'2026-09-01', 40, 'financing', CAST(:md AS jsonb), :m, '{}'::jsonb, :h)",
            i=fin_ids["rcpt"],
            t=t,
            a=f["acct"],
            md='{"method": "financing:jodo", "partner_id": "' + str(fin_ids["partner"]) + '", '
            '"partner": "Jodo", "reference": "STL0001", "settlement_date": "2026-09-01"}',
            m=ids["m1"],
            h=b"\x00" * 32,
        )
        _run(
            c,
            "INSERT INTO fin.receipt_allocations (id, tenant_id, receipt_id, instalment_no, "
            "head_id, amount) VALUES (:i, :t, :r, 1, :h, 40)",
            i=uuid.uuid4(),
            t=t,
            r=fin_ids["rcpt"],
            h=f["head"],
        )
        _run(
            c,
            "INSERT INTO fin.ledger_entries (id, tenant_id, account_id, entry_kind, amount, "
            "instalment_no, head_id, entry_date, receipt_id) VALUES (:i, :t, :a, 'payment', -40, "
            "1, :h, '2026-09-01', :r)",
            i=uuid.uuid4(),
            t=t,
            a=f["acct"],
            h=f["head"],
            r=fin_ids["rcpt"],
        )
        _run(
            c,
            "INSERT INTO fin.financed_payments (id, tenant_id, account_id, partner_id, amount, "
            "allocations, status, receipt_id, requested_by, decided_by, decided_at) VALUES "
            "(:i, :t, :a, :p, 40, CAST(:al AS jsonb), 'settled', :r, :m, :m, now())",
            i=fin_ids["financed"],
            t=t,
            a=f["acct"],
            p=fin_ids["partner"],
            al='[{"instalment_no": 1, "head_id": "' + str(f["head"]) + '", "amount": "40.00"}]',
            r=fin_ids["rcpt"],
            m=ids["m1"],
        )
        _run(
            c,
            "INSERT INTO fin.financing_settlement_imports (id, tenant_id, partner_id, source, "
            "line_count, posted_count, review_count, duplicate_count, imported_by) VALUES "
            "(:i, :t, :p, 'manual', 1, 1, 0, 0, :m)",
            i=fin_ids["imp"],
            t=t,
            p=fin_ids["partner"],
            m=ids["m1"],
        )
        _run(
            c,
            "INSERT INTO fin.financing_settlement_lines (id, tenant_id, import_id, partner_id, "
            "line_no, settlement_date, reference, amount, deduction, status, financed_payment_id, "
            "receipt_id) VALUES (:i, :t, :p, :pa, 1, '2026-09-01', 'STL0001', 38, 2, 'posted', "
            ":f, :r)",
            i=fin_ids["line"],
            t=t,
            p=fin_ids["imp"],
            pa=fin_ids["partner"],
            f=fin_ids["financed"],
            r=fin_ids["rcpt"],
        )
        _run(
            c,
            "INSERT INTO fin.financing_cost_entries (id, tenant_id, line_id, receipt_id, "
            "partner_id, entry_kind, amount, entry_date, posted_by) VALUES (:i, :t, :l, :r, :p, "
            "'subvention', 2, '2026-09-01', :m)",
            i=uuid.uuid4(),
            t=t,
            l=fin_ids["line"],
            r=fin_ids["rcpt"],
            p=fin_ids["partner"],
            m=ids["m1"],
        )
        # --- FM-11 (0125_fee_sponsors): a sponsor, its approved sponsorship and one payment ---
        sp_ids = {k: uuid.uuid4() for k in ("sponsor", "ship", "pay", "rcpt")}
        _run(
            c,
            "INSERT INTO fin.fee_sponsors (id, tenant_id, name, sponsor_type, created_by) "
            "VALUES (:i, :t, 'Synthetic Purge Trust', 'trust', :m)",
            i=sp_ids["sponsor"],
            t=t,
            m=ids["m1"],
        )
        _run(
            c,
            "INSERT INTO fin.fee_sponsorships (id, tenant_id, sponsor_id, account_id, basis, "
            "value, reason, status, targets, total_amount, requested_by, decided_by, decided_at) "
            "VALUES (:i, :t, :s, :a, 'amount', 30, 'Synthetic purge sponsorship', 'approved', "
            "CAST(:tg AS jsonb), 30, :m1, :m2, now())",
            i=sp_ids["ship"],
            t=t,
            s=sp_ids["sponsor"],
            a=f["acct"],
            tg='[{"instalment_no": 1, "head_id": "' + str(f["head"]) + '", "amount": "30.00"}]',
            m1=ids["m1"],
            m2=ids["m2"],
        )
        _run(
            c,
            "INSERT INTO fin.sponsor_payments (id, tenant_id, sponsor_id, payment_date, amount, "
            "mode, receipt_count, recorded_by) VALUES (:i, :t, :s, '2026-09-01', 30, 'cash', 1, "
            ":m)",
            i=sp_ids["pay"],
            t=t,
            s=sp_ids["sponsor"],
            m=ids["m1"],
        )
        _run(
            c,
            "INSERT INTO fin.receipts (id, tenant_id, account_id, financial_year, receipt_no, "
            "receipt_number, receipt_date, amount, mode, mode_details, collected_by, content, "
            "content_sha256) VALUES (:i, :t, :a, '2026-27', 5, 'RCT/2026-27/000005', "
            "'2026-09-01', 30, 'cash', CAST(:md AS jsonb), :m, '{}'::jsonb, :h)",
            i=sp_ids["rcpt"],
            t=t,
            a=f["acct"],
            md='{"payer": "sponsor", "sponsor_id": "' + str(sp_ids["sponsor"]) + '"}',
            m=ids["m1"],
            h=b"\x00" * 32,
        )
        _run(
            c,
            "INSERT INTO fin.receipt_allocations (id, tenant_id, receipt_id, instalment_no, "
            "head_id, amount) VALUES (:i, :t, :r, 1, :h, 30)",
            i=uuid.uuid4(),
            t=t,
            r=sp_ids["rcpt"],
            h=f["head"],
        )
        _run(
            c,
            "INSERT INTO fin.ledger_entries (id, tenant_id, account_id, entry_kind, amount, "
            "instalment_no, head_id, entry_date, receipt_id) VALUES (:i, :t, :a, 'payment', -30, "
            "1, :h, '2026-09-01', :r)",
            i=uuid.uuid4(),
            t=t,
            a=f["acct"],
            h=f["head"],
            r=sp_ids["rcpt"],
        )
        _run(
            c,
            "INSERT INTO fin.sponsor_payment_receipts (id, tenant_id, payment_id, "
            "sponsorship_id, receipt_id, amount) VALUES (:i, :t, :p, :s, :r, 30)",
            i=uuid.uuid4(),
            t=t,
            p=sp_ids["pay"],
            s=sp_ids["ship"],
            r=sp_ids["rcpt"],
        )
        # --- sibling concessions (0131_sibling_concessions): rule, one link, one end ---------
        sib = {k: uuid.uuid4() for k in ("rule", "link")}
        _run(
            c,
            "INSERT INTO fin.sibling_rules (id, tenant_id, enabled, order_by, head_ids, tiers, "
            "updated_by) VALUES (:i, :t, true, 'date_of_birth', ARRAY[CAST(:h AS uuid)], "
            "CAST(:tg AS jsonb), :m)",
            i=sib["rule"],
            t=t,
            h=str(f["head"]),
            tg='[{"from_position": 2, "basis": "percent", "value": "10.00"}]',
            m=ids["m1"],
        )
        _run(
            c,
            "INSERT INTO fin.sibling_concession_links (id, tenant_id, concession_id, account_id, "
            "student_id, rule_id, rule_version, position, family_size, order_by) VALUES "
            "(:i, :t, :c, :a, :s, :r, 1, 2, 2, 'date_of_birth')",
            i=sib["link"],
            t=t,
            c=f["conc"],
            a=f["acct"],
            s=ids["student"],
            r=sib["rule"],
        )
        _run(
            c,
            "INSERT INTO fin.sibling_concession_ends (id, tenant_id, link_id, adjustment_id, "
            "reason_code, requested_by) VALUES (:i, :t, :l, :a, 'no_longer_qualifies', :m)",
            i=uuid.uuid4(),
            t=t,
            l=sib["link"],
            a=f["adj"],
            m=ids["m1"],
        )
        # 0135_f9_followups: a family told about its new sibling suggestion (FR-FEE-266).
        _run(
            c,
            "INSERT INTO fin.sibling_suggestion_notices (id, tenant_id, rule_id, rule_version, "
            "academic_year_id, family_key, children, trigger) VALUES "
            "(:i, :t, :r, 1, :y, :s, 1, 'plan_applied')",
            i=uuid.uuid4(),
            t=t,
            r=sib["rule"],
            y=ids["year2"],
            s=ids["student"],
        )
        # --- FM-09 fee follow-up log (0136_fee_followups): an entry and its correction -------
        fu = uuid.uuid4()
        _run(
            c,
            "INSERT INTO fin.fee_followups (id, tenant_id, account_id, student_id, entry_on, "
            "action, outcome, promised_by, pause_until, pause_reason, note_ciphertext, "
            "key_version, recorded_by) VALUES (:i, :t, :a, :s, current_date, 'spoke_to_guardian', "
            "'promised_to_pay', current_date + 5, current_date + 5, 'promise_agreed', "
            "convert_to('opaque', 'UTF8'), 1, :m)",
            i=fu,
            t=t,
            a=f["acct"],
            s=ids["student"],
            m=ids["m1"],
        )
        _run(
            c,
            "INSERT INTO fin.fee_followups (id, tenant_id, account_id, student_id, entry_on, "
            "action, outcome, corrects_id, recorded_by) VALUES (:i, :t, :a, :s, current_date, "
            "'record_only', 'other', :c, :m)",
            i=uuid.uuid4(),
            t=t,
            a=f["acct"],
            s=ids["student"],
            c=fu,
            m=ids["m1"],
        )
        # --- R3-1A privacy requests (0066_privacy_requests; ADR-0048) -------------------------
        pr = uuid.uuid4()
        notice_id = uuid.uuid4()
        _run(
            c,
            "INSERT INTO ops.privacy_notices (id, tenant_id, template_key, template_version, "
            "audience, issued_on, channel, document_id, recorded_by, recorded_by_membership) "
            "VALUES (:i, :t, 'notice_parents', '0.1', 'parents', '2026-09-01', 'paper', "
            ":d, :u, :m)",
            i=notice_id,
            t=t,
            d=ids["doc"],
            u=u["user"],
            m=ids["m1"],
        )
        # FC-03 (0086_dpdp_readiness): readiness marks and the notice given at admission.
        _run(
            c,
            "INSERT INTO ops.privacy_readiness_marks (id, tenant_id, item, done_on, document_id, "
            "recorded_by, recorded_by_membership) VALUES (:i, :t, 'dpa_signed', '2026-09-01', "
            ":d, :u, :m)",
            i=uuid.uuid4(),
            t=t,
            d=ids["doc"],
            u=u["user"],
            m=ids["m1"],
        )
        _run(
            c,
            "INSERT INTO ops.privacy_admission_notices (id, tenant_id, student_id, given_on, "
            "channel, notice_id, recorded_by, recorded_by_membership) VALUES (:i, :t, :s, "
            "'2026-09-02', 'paper', :n, :u, :m)",
            i=uuid.uuid4(),
            t=t,
            s=ids["student"],
            n=notice_id,
            u=u["user"],
            m=ids["m1"],
        )
        # FC-12 (0087_legal_holds): a hold waiting for approval (offboarding removes it).
        _run(
            c,
            "INSERT INTO ops.legal_holds (id, tenant_id, scope, student_id, reason_code, "
            "review_on, placed_by) VALUES (:i, :t, 'student', :s, 'court_case', '2027-06-01', :u)",
            i=uuid.uuid4(),
            t=t,
            s=ids["student"],
            u=u["user"],
        )
        _run(
            c,
            "INSERT INTO ops.privacy_request_counters (id, tenant_id, year, last_no) "
            "VALUES (:i, :t, 2026, 1)",
            i=uuid.uuid4(),
            t=t,
        )
        _run(
            c,
            "INSERT INTO ops.privacy_requests (id, tenant_id, reference, year, number, kind, "
            "subject_kind, student_id, requester_relationship, received_on, due_on, "
            "request_ciphertext, report_export_id, logged_by, logged_by_membership) VALUES "
            "(:i, :t, 'PR-2026-0001', 2026, 1, 'access', 'student', :s, 'mother', "
            "'2026-09-01', '2026-09-08', :x, :e, :u, :m)",
            i=pr,
            t=t,
            s=ids["student"],
            x=b"\x01synthetic",
            e=ids["export"],
            u=u["user"],
            m=ids["m1"],
        )
        _run(
            c,
            "INSERT INTO ops.privacy_request_events (id, tenant_id, request_id, seq, event, "
            "actor_user_id, actor_membership_id) VALUES (:i, :t, :r, 1, 'logged', :u, :m)",
            i=uuid.uuid4(),
            t=t,
            r=pr,
            u=u["user"],
            m=ids["m1"],
        )
        _run(
            c,
            "INSERT INTO ops.privacy_request_links (id, tenant_id, request_id, link_kind, "
            "target_id, created_by) VALUES (:i, :t, :r, 'export', :e, :u)",
            i=uuid.uuid4(),
            t=t,
            r=pr,
            e=ids["export"],
            u=u["user"],
        )
        # --- audit chain (retained by design; ADR-0029) -------------------------------------
        _run(
            c,
            "INSERT INTO audit.chain_heads (tenant_id, last_seq, last_hash) "
            "VALUES (:t, 0, :h) ON CONFLICT (tenant_id) DO NOTHING",
            t=t,
            h=b"\x00" * 32,
        )
        _run(
            c,
            "INSERT INTO audit.chain_verifications (tenant_id, verified_at, mode, source, ok) "
            "VALUES (:t, now(), 'full', 'daily', true) ON CONFLICT (tenant_id) DO NOTHING",
            t=t,
        )
    return School(
        tenant_id=t,
        user_id=u["user"],
        shared_user_id=shared_user_id or u["user2"],
        membership_id=ids["m1"],
        other_membership_id=ids["m2"],
        student_id=ids["student"],
        document_id=ids["doc"],
    )


def tenant_tables(conn: Connection) -> list[str]:
    """Every table in the tenant schemas that carries ``tenant_id`` (partitions excluded)."""
    return list(
        conn.execute(
            text(
                """
                SELECT n.nspname || '.' || c.relname
                FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
                WHERE n.nspname = ANY(:schemas) AND c.relkind IN ('r', 'p')
                  AND NOT c.relispartition
                  AND EXISTS (SELECT 1 FROM pg_attribute a WHERE a.attrelid = c.oid
                              AND a.attname = 'tenant_id' AND NOT a.attisdropped)
                ORDER BY 1
                """
            ),
            {"schemas": list(TENANT_SCHEMAS)},
        ).scalars()
    )


def row_counts(admin_engine: Engine, tenant_id: uuid.UUID) -> dict[str, int]:
    """Rows per tenant table for one school (superuser read: RLS does not hide anything)."""
    with admin_engine.connect() as c:
        return {
            table: int(
                c.execute(
                    text(f"SELECT count(*) FROM {table} WHERE tenant_id = :t"),  # catalog names
                    {"t": tenant_id},
                ).scalar_one()
            )
            for table in tenant_tables(c)
        }


def tables_without_rows(admin_engine: Engine, tenant_id: uuid.UUID) -> list[str]:
    return sorted(t for t, n in row_counts(admin_engine, tenant_id).items() if n == 0)
