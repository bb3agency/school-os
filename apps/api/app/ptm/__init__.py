"""Parent-teacher meetings (wave F7; FR-PTM-001..FR-PTM-030; lead defaults, PO to confirm).

Public API: :mod:`app.ptm.service` (routes in :mod:`app.ptm.api`). A meeting per school and
term with its sections and time window; each invited student gets a slot assigned by staff
(never booked by a parent: ADR-0046 allows no parent writes); staff tick who came; a section's
pack (approved report cards, the term's attendance summary and the PTM sheet) prints as one
PDF on the Chromium workers. The WhatsApp invitation is sent by
``app.messaging.sends.ptm_invites`` (utility template ``ptm_invitation``), which reads the slots
through this module's service.
"""
