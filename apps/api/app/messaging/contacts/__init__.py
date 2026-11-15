"""Contact update requests (FP-06; FR-MSG-076..085; ADR-0043 amendment of 2026-11-15): the
change-of-number slip, the request a ``JOIN <code>`` from the new number makes, the staff
decision and the "numbers to check" list. Other modules use ``app.messaging.service``; this
package is reached through ``app.messaging.api``, ``app.messaging.service`` (inbound JOIN) and
``app.messaging.tasks``."""
