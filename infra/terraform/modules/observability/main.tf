# Alarms, notification topic, platform log groups and budget (docs/11 §3-5, docs/10 §12).
#
# Custom metrics the application must publish (CloudWatch EMF, namespace var.custom_metric_namespace,
# dimension Environment=<env>), consumed here:
#   CeleryQueueOldestTaskAgeSeconds gauge, max over queues (placeholder until the worker exports it)
#
# Security metrics are NOT published by the app: CloudWatch Logs metric filters derive them from the
# services' structured JSON log lines (app/core/logging.py, apps/web/src/server/log.ts), in
# "<security_metric_namespace>/<env>", a namespace no task role may write (docs/07 §15, SEC-007).

locals {
  dims_env    = { Environment = var.environment }
  security_ns = "${var.security_metric_namespace}/${var.environment}"

  # key => log group, filter pattern, metric name. Event names are pinned by
  # apps/api/tests/deploy/test_security_log_events.py, so renaming an event breaks a test, not an alarm.
  security_filters = {
    # One line per tenant chain whose hash chain fails (also after a verify error), P1.
    audit_chain_broken = {
      log_group = var.worker_log_group_name
      pattern   = "{ $.event = \"audit.chain.broken\" }"
      metric    = "AuditChainVerificationFailures"
    }
    # One line per chain checked (verified or broken): zero in a day means the job did not run.
    audit_chain_checked = {
      log_group = var.worker_log_group_name
      pattern   = "{ ($.event = \"audit.chain.verified\") || ($.event = \"audit.chain.broken\") }"
      metric    = "AuditChainsChecked"
    }
    # One school's signed daily archive was not written (app/audit/archive.py): S3, KMS or a broken chain.
    audit_archive_failed = {
      log_group = var.worker_log_group_name
      pattern   = "{ $.event = \"audit.archive.failed\" }"
      metric    = "AuditArchiveFailures"
    }
    # The API refused a token or service token (expired tokens are refreshed by the BFF first).
    api_auth_failures = {
      log_group = var.api_log_group_name
      pattern   = "{ ($.event = \"http.request\") && ($.status = 401) }"
      metric    = "ApiAuthFailures"
    }
    # SchoolOS support started a break-glass session in a school (ADR-0023).
    breakglass_session = {
      log_group = var.api_log_group_name
      pattern   = "{ ($.event = \"http.request\") && ($.route = \"POST /api/v1/breakglass/support-session\") && ($.status = 200) }"
      metric    = "BreakGlassSessionsStarted"
    }
    # A spent refresh token came back: a stolen or replayed session (FR-IAM-004).
    refresh_token_reuse = {
      log_group = var.web_log_group_name
      pattern   = "{ $.event = \"refresh_token_reuse_detected\" }"
      metric    = "RefreshTokenReuse"
    }
    # Fleet heartbeat with a bad signature, a replayed nonce or a bad body (SEC-028).
    heartbeat_rejected = {
      log_group = var.api_log_group_name
      pattern   = "{ $.event = \"fleet.heartbeat.rejected\" }"
      metric    = "HeartbeatRejected"
    }
    # A valid operator token whose account is not an active operator (FR-PLT-028).
    operator_denied = {
      log_group = var.api_log_group_name
      pattern   = "{ $.event = \"platform.operator.denied\" }"
      metric    = "OperatorDenied"
    }
    # Rate limits (audit 2026-10-05 P2-07, app/core/ratelimit.py): a 429 from any API layer.
    api_rate_limited = {
      log_group = var.api_log_group_name
      pattern   = "{ $.event = \"security.rate_limited\" }"
      metric    = "ApiRateLimited"
    }
    # Rejected tokens and refused sign-ins counted by the API backoff (ASVS 2.2.1).
    api_auth_failed = {
      log_group = var.api_log_group_name
      pattern   = "{ $.event = \"security.auth.failed\" }"
      metric    = "ApiAuthFailed"
    }
    # The limiter could not reach Valkey: open policies are not enforced (logged at most every 10 s).
    rate_limiter_unavailable = {
      log_group = var.api_log_group_name
      pattern   = "{ $.event = \"security.rate_limit.unavailable\" }"
      metric    = "RateLimiterUnavailable"
    }
    # Refused sign-ins and step-ups in the BFF (apps/web/src/server/auth/handlers.ts).
    sign_in_failed = {
      log_group = var.web_log_group_name
      pattern   = "{ ($.event = \"signin_failed\") || ($.event = \"step_up_failed\") }"
      metric    = "SignInFailures"
    }
    # The BFF refused a sign-in for its per-IP limit or backoff.
    bff_auth_rate_limited = {
      log_group = var.web_log_group_name
      pattern   = "{ $.event = \"auth_rate_limited\" }"
      metric    = "BffAuthRateLimited"
    }
    # FR-IAM-016 (ADR-0075, SEC-054): a refused sign-in started a lockout (API: per person from
    # one address or from any address; BFF: one identity's refused sign-ins).
    api_auth_locked = {
      log_group = var.api_log_group_name
      pattern   = "{ $.event = \"security.auth.locked\" }"
      metric    = "ApiSignInLockouts"
    }
    bff_account_locked = {
      log_group = var.web_log_group_name
      pattern   = "{ $.event = \"auth_account_locked\" }"
      metric    = "BffAccountLocked"
    }
    # Our own sign-in (ADR-0080, FR-ACC-055). A spent refresh token came back at the api, which ended
    # that person's session family.
    auth_refresh_reuse = {
      log_group = var.api_log_group_name
      pattern   = "{ $.event = \"security.auth.refresh_reuse\" }"
      metric    = "AuthRefreshReuse"
    }
    # Wrong passwords summed over every account in an hour: guessing spread thinly over many people
    # and addresses, which no per-person or per-address limit sees.
    auth_failures_high = {
      log_group = var.api_log_group_name
      pattern   = "{ $.event = \"security.auth.sign_in_failures_high\" }"
      metric    = "AuthFailuresHigh"
    }
    # An auth.events row did not reach the school's or the platform's audit chain (invariant 7).
    auth_event_delivery_failed = {
      log_group = var.worker_log_group_name
      pattern   = "{ $.event = \"security.auth.event_delivery_failed\" }"
      metric    = "AuthEventDeliveryFailures"
    }
    # SchoolOS incident clocks (D49 part 2, FR-DPDP-031, SEC-052; app/platform/incident_alerts.py):
    # one line per incident, clock (CERT-In T0 + 6 h, school notice confirmation + 24 h) and stage,
    # written once by the 5-minute beat job in the shared worker. Ids and clock names only.
    incident_clock_due_soon = {
      log_group = var.worker_log_group_name
      pattern   = "{ $.event = \"platform.incident.clock_due_soon\" }"
      metric    = "IncidentClockDueSoon"
    }
    incident_clock_overdue = {
      log_group = var.worker_log_group_name
      pattern   = "{ $.event = \"platform.incident.clock_overdue\" }"
      metric    = "IncidentClockOverdue"
    }
    # A P1 support ticket was opened, by a school or an operator, or a ticket was raised to P1
    # (FR-PLT-145; app/platform/support.py). One line each, from the API; ticket and school ids only.
    support_p1_ticket = {
      log_group = var.api_log_group_name
      pattern   = "{ $.event = \"platform.support.p1_ticket\" }"
      metric    = "SupportP1Tickets"
    }
    # WhatsApp relay for dedicated schools (ADR-0070, ADR-0072; FR-DED-028..030; SEC-053): a
    # host's signed pull refused (signature, key, clock, schema or replay), sealed deliveries a
    # host never collected before their TTL (one line per deployment, by the 10-minute purge), and
    # an enabled route whose host stopped pulling (one line per route, by the same job). Ids only.
    whatsapp_relay_rejected = {
      log_group = var.api_log_group_name
      pattern   = "{ $.event = \"fleet.whatsapp_relay.rejected\" }"
      metric    = "WhatsAppRelayRejected"
    }
    whatsapp_relay_expired = {
      log_group = var.worker_log_group_name
      pattern   = "{ $.event = \"fleet.whatsapp_relay.expired\" }"
      metric    = "WhatsAppRelayExpired"
    }
    whatsapp_relay_stale = {
      log_group = var.worker_log_group_name
      pattern   = "{ $.event = \"fleet.whatsapp_relay.stale\" }"
      metric    = "WhatsAppRelayStale"
    }
  }

  # key => alarm name suffix, description, period, threshold.
  security_alarms = {
    audit_archive_failed = {
      name        = "audit-archive-failed"
      description = "SECURITY: a school's signed daily audit archive was not written (FR-AUD-004); the job tries again for 31 days. Read audit.archive.failed in the worker log; a refused S3 or KMS call is a role or key problem. Runbook R5."
      period      = 3600
      threshold   = 1
    }
    api_auth_failures = {
      name        = "api-auth-failures"
      description = "SECURITY: many 401 answers from the API (token replay or a stolen service token). docs/07 §15."
      period      = 300
      threshold   = var.api_auth_failures_per_5min
    }
    breakglass_session = {
      name        = "breakglass-session-started"
      description = "SECURITY (notice): a SchoolOS support break-glass session started in a school (ADR-0023). Check it matches an approved request."
      period      = 300
      threshold   = 1
    }
    refresh_token_reuse = {
      name        = "refresh-token-reuse"
      description = "SECURITY: a spent refresh token was presented again; the session family was revoked (FR-IAM-004). Possible session theft."
      period      = 300
      threshold   = 1
    }
    heartbeat_rejected = {
      name        = "heartbeat-rejected"
      description = "SECURITY: fleet heartbeats rejected (signature, replay or schema; SEC-028)."
      period      = 900
      threshold   = var.heartbeat_rejections_per_15min
    }
    api_rate_limited = {
      name        = "api-rate-limited"
      description = "SECURITY: many API requests refused by rate limits (flood, scraping or a runaway client; P2-07)."
      period      = 300
      threshold   = var.rate_limited_per_5min
    }
    api_auth_failed = {
      name        = "api-auth-failed"
      description = "SECURITY: many rejected tokens or refused sign-ins at the API (credential stuffing or token guessing; ASVS 2.2.1)."
      period      = 300
      threshold   = var.auth_failures_per_5min
    }
    rate_limiter_unavailable = {
      name        = "rate-limiter-unavailable"
      description = "SECURITY: the API rate limiter cannot reach Valkey; normal traffic is not limited (sign-in paths fall back to per-task limits)."
      period      = 300
      threshold   = 1
    }
    sign_in_failed = {
      name        = "sign-in-failures"
      description = "SECURITY: a spike of refused sign-ins or step-ups in the BFF (P2-07)."
      period      = 300
      threshold   = var.sign_in_failures_per_5min
    }
    bff_auth_rate_limited = {
      name        = "bff-auth-rate-limited"
      description = "SECURITY: the BFF is refusing sign-ins for its per-IP limit or backoff (P2-07)."
      period      = 300
      threshold   = var.rate_limited_per_5min
    }
    api_auth_locked = {
      name        = "sign-in-lockouts"
      description = "SECURITY: refused sign-ins started lockouts at the API (FR-IAM-016, ADR-0075); audited as auth.login.locked in the school's chain."
      period      = 300
      threshold   = var.sign_in_lockouts_per_5min
    }
    bff_account_locked = {
      name        = "bff-account-locked"
      description = "SECURITY: the BFF refused sign-ins of locked identities (FR-IAM-015, ADR-0075)."
      period      = 300
      threshold   = var.sign_in_lockouts_per_5min
    }
    auth_refresh_reuse = {
      name        = "auth-refresh-reuse"
      description = "SECURITY: the api saw a spent refresh token again and ended that person's sessions (FR-ACC-055, ADR-0080). Possible session theft; runbook R16."
      period      = 300
      threshold   = 1
    }
    auth_failures_high = {
      name        = "auth-failures-high"
      description = "SECURITY: many wrong passwords over all accounts in an hour: password guessing spread over many people (FR-ACC-055, ADR-0080). Runbook R16."
      period      = 300
      threshold   = 1
    }
    auth_event_delivery_failed = {
      name        = "auth-event-delivery-failed"
      description = "SECURITY: sign-in and account events are not reaching the audit chains (FR-ACC-055, invariant 7). They wait in auth.events and are sent again; runbook R16."
      period      = 900
      threshold   = 1
    }
    operator_denied = {
      name        = "operator-denied"
      description = "SECURITY: an operator sign-in that is not an active operator reached the control plane (FR-PLT-028)."
      period      = 300
      threshold   = 1
    }
    incident_clock_due_soon = {
      name        = "incident-clock-due-soon"
      description = "SECURITY (deadline): a SchoolOS incident's CERT-In clock (T0 + 6 h) or a school-notice clock (confirmation + 24 h) has 2 hours or less left (D49, FR-DPDP-031, SEC-052). Open the incident in the operator console; the log line names the incident id and clock."
      period      = 300
      threshold   = 1
    }
    support_p1_ticket = {
      name        = "support-p1-ticket"
      description = "P1 SUPPORT: a school reported that it cannot sign in or that data looks exposed, or a ticket was raised to P1 (FR-PLT-145, docs/16 section 15). Answer within 1 hour: the log line names the ticket and school ids; read the ticket in the operator console."
      period      = 60
      threshold   = 1
    }
    whatsapp_relay_rejected = {
      name        = "whatsapp-relay-rejected"
      description = "SECURITY: dedicated hosts' WhatsApp relay pulls refused (bad signature, key, clock, schema or replayed nonce; SEC-053, ADR-0070). A forged pull or a host with a wrong key or clock; the log line names the reason."
      period      = 900
      threshold   = var.whatsapp_relay_rejections_per_15min
    }
    whatsapp_relay_expired = {
      name        = "whatsapp-relay-expired"
      description = "A dedicated school's WhatsApp events expired unread in the relay (72 h TTL; FR-MSG-100, ADR-0072): parents' STOP and JOIN replies and delivery statuses were lost. The log line names the deployment; restore its host and tell the school."
      period      = 3600
      threshold   = 1
    }
    whatsapp_relay_stale = {
      name        = "whatsapp-relay-stale"
      description = "A dedicated school's host stopped pulling its WhatsApp events from the relay (FR-DED-028, ADR-0072). Events wait at most 72 hours; check the host (Fleet) and its beat and worker. The operator console's WhatsApp relay page shows which school."
      period      = 900
      threshold   = 1
    }
    incident_clock_overdue = {
      name        = "incident-clock-overdue"
      description = "P1 SECURITY: a SchoolOS incident's CERT-In clock (T0 + 6 h) or a school-notice clock (confirmation + 24 h) is overdue (D49, FR-DPDP-031, SEC-052). Report to CERT-In or notify the school now; the log line names the incident id, clock and school id."
      period      = 300
      threshold   = 1
    }
  }
}

resource "aws_cloudwatch_log_metric_filter" "security" {
  for_each = local.security_filters

  name           = "${var.name_prefix}-${replace(each.key, "_", "-")}"
  log_group_name = each.value.log_group
  pattern        = each.value.pattern

  metric_transformation {
    name          = each.value.metric
    namespace     = local.security_ns
    value         = "1"
    default_value = "0"
    unit          = "Count"
  }
}

resource "aws_cloudwatch_metric_alarm" "security" {
  for_each = local.security_alarms

  alarm_name          = "${var.name_prefix}-${each.value.name}"
  alarm_description   = each.value.description
  namespace           = local.security_ns
  metric_name         = local.security_filters[each.key].metric
  statistic           = "Sum"
  period              = each.value.period
  evaluation_periods  = 1
  threshold           = each.value.threshold
  comparison_operator = "GreaterThanOrEqualToThreshold"
  treat_missing_data  = "notBreaching"
  alarm_actions       = [aws_sns_topic.alarms.arn]
  tags                = var.tags

  depends_on = [aws_cloudwatch_log_metric_filter.security]
}

resource "aws_sns_topic" "alarms" {
  name              = "${var.name_prefix}-alarms"
  kms_master_key_id = var.kms_key_arn
  tags              = var.tags
}

data "aws_caller_identity" "current" {}

# Confused deputy (audit 2026-10-05 hardening): only this account's alarms and budgets publish.
data "aws_iam_policy_document" "alarms_topic" {
  statement {
    sid       = "AllowCloudWatchAlarms"
    actions   = ["sns:Publish"]
    resources = [aws_sns_topic.alarms.arn]
    principals {
      type        = "Service"
      identifiers = ["cloudwatch.amazonaws.com"]
    }
    condition {
      test     = "StringEquals"
      variable = "aws:SourceAccount"
      values   = [data.aws_caller_identity.current.account_id]
    }
  }

  statement {
    sid       = "AllowBudgets"
    actions   = ["sns:Publish"]
    resources = [aws_sns_topic.alarms.arn]
    principals {
      type        = "Service"
      identifiers = ["budgets.amazonaws.com"]
    }
    condition {
      test     = "StringEquals"
      variable = "aws:SourceAccount"
      values   = [data.aws_caller_identity.current.account_id]
    }
  }
}

resource "aws_sns_topic_policy" "alarms" {
  arn    = aws_sns_topic.alarms.arn
  policy = data.aws_iam_policy_document.alarms_topic.json
}

resource "aws_sns_topic_subscription" "email" {
  for_each = toset(var.alarm_emails)

  topic_arn = aws_sns_topic.alarms.arn
  protocol  = "email"
  endpoint  = each.key
}

# Security/application event stream (OTel collector exports here; 400-day retention, CERT-In/DPDP).
resource "aws_cloudwatch_log_group" "security" {
  name              = "/schoolos/${var.name_prefix}/security-events"
  retention_in_days = var.log_retention_days
  kms_key_id        = var.kms_key_arn
  tags              = var.tags
}

resource "aws_cloudwatch_log_group" "otel" {
  name              = "/schoolos/${var.name_prefix}/otel"
  retention_in_days = var.log_retention_days
  kms_key_id        = var.kms_key_arn
  tags              = var.tags
}

# --- Edge ---------------------------------------------------------------------------

resource "aws_cloudwatch_metric_alarm" "http_5xx" {
  count = var.enable_alb_alarms ? 1 : 0

  alarm_name          = "${var.name_prefix}-http-5xx"
  alarm_description   = "5xx responses (ALB + targets) above threshold. Runbook: docs/11 R1."
  comparison_operator = "GreaterThanOrEqualToThreshold"
  threshold           = var.http_5xx_threshold
  evaluation_periods  = 1
  treat_missing_data  = "notBreaching"
  alarm_actions       = [aws_sns_topic.alarms.arn]
  ok_actions          = [aws_sns_topic.alarms.arn]

  metric_query {
    id          = "total"
    expression  = "elb + target"
    label       = "5xx total"
    return_data = true
  }

  metric_query {
    id = "elb"
    metric {
      namespace   = "AWS/ApplicationELB"
      metric_name = "HTTPCode_ELB_5XX_Count"
      dimensions  = { LoadBalancer = var.alb_arn_suffix }
      period      = 300
      stat        = "Sum"
    }
  }

  metric_query {
    id = "target"
    metric {
      namespace   = "AWS/ApplicationELB"
      metric_name = "HTTPCode_Target_5XX_Count"
      dimensions  = { LoadBalancer = var.alb_arn_suffix }
      period      = 300
      stat        = "Sum"
    }
  }

  tags = var.tags
}

resource "aws_cloudwatch_metric_alarm" "latency_p95" {
  count = var.enable_alb_alarms ? 1 : 0

  alarm_name          = "${var.name_prefix}-latency-p95"
  alarm_description   = "Web target p95 response time above ${var.latency_p95_seconds}s for 15 minutes."
  namespace           = "AWS/ApplicationELB"
  metric_name         = "TargetResponseTime"
  dimensions          = { LoadBalancer = var.alb_arn_suffix, TargetGroup = var.target_group_arn_suffix }
  extended_statistic  = "p95"
  period              = 300
  evaluation_periods  = 3
  threshold           = var.latency_p95_seconds
  comparison_operator = "GreaterThanThreshold"
  treat_missing_data  = "notBreaching"
  alarm_actions       = [aws_sns_topic.alarms.arn]
  ok_actions          = [aws_sns_topic.alarms.arn]
  tags                = var.tags
}

# --- Database -------------------------------------------------------------------------

resource "aws_cloudwatch_metric_alarm" "rds_cpu" {
  count = var.enable_rds_alarms ? 1 : 0

  alarm_name          = "${var.name_prefix}-rds-cpu"
  alarm_description   = "RDS CPU above ${var.rds_cpu_percent}% for 15 minutes."
  namespace           = "AWS/RDS"
  metric_name         = "CPUUtilization"
  dimensions          = { DBInstanceIdentifier = var.rds_instance_id }
  statistic           = "Average"
  period              = 300
  evaluation_periods  = 3
  threshold           = var.rds_cpu_percent
  comparison_operator = "GreaterThanThreshold"
  alarm_actions       = [aws_sns_topic.alarms.arn]
  ok_actions          = [aws_sns_topic.alarms.arn]
  tags                = var.tags
}

resource "aws_cloudwatch_metric_alarm" "rds_storage" {
  count = var.enable_rds_alarms ? 1 : 0

  alarm_name          = "${var.name_prefix}-rds-free-storage"
  alarm_description   = "RDS free storage below 20% of allocated."
  namespace           = "AWS/RDS"
  metric_name         = "FreeStorageSpace"
  dimensions          = { DBInstanceIdentifier = var.rds_instance_id }
  statistic           = "Minimum"
  period              = 300
  evaluation_periods  = 1
  threshold           = var.rds_allocated_storage_gb * 1073741824 * 0.2
  comparison_operator = "LessThanThreshold"
  alarm_actions       = [aws_sns_topic.alarms.arn]
  ok_actions          = [aws_sns_topic.alarms.arn]
  tags                = var.tags
}

resource "aws_cloudwatch_metric_alarm" "rds_memory" {
  count = var.enable_rds_alarms ? 1 : 0

  alarm_name          = "${var.name_prefix}-rds-freeable-memory"
  alarm_description   = "RDS freeable memory below 256 MiB."
  namespace           = "AWS/RDS"
  metric_name         = "FreeableMemory"
  dimensions          = { DBInstanceIdentifier = var.rds_instance_id }
  statistic           = "Minimum"
  period              = 300
  evaluation_periods  = 2
  threshold           = 268435456
  comparison_operator = "LessThanThreshold"
  alarm_actions       = [aws_sns_topic.alarms.arn]
  tags                = var.tags
}

# --- Cache ------------------------------------------------------------------------------

resource "aws_cloudwatch_metric_alarm" "redis_memory" {
  count = var.enable_redis_alarms ? 1 : 0

  alarm_name          = "${var.name_prefix}-valkey-memory"
  alarm_description   = "Valkey memory above 80% (broker uses noeviction; full memory stops task enqueueing)."
  namespace           = "AWS/ElastiCache"
  metric_name         = "DatabaseMemoryUsagePercentage"
  dimensions          = { ReplicationGroupId = var.redis_replication_group_id }
  statistic           = "Maximum"
  period              = 300
  evaluation_periods  = 2
  threshold           = 80
  comparison_operator = "GreaterThanThreshold"
  alarm_actions       = [aws_sns_topic.alarms.arn]
  tags                = var.tags
}

# --- Application ---------------------------------------------------------------------------

# Placeholder until the worker exports queue age; missing data does not alarm.
resource "aws_cloudwatch_metric_alarm" "queue_age" {
  alarm_name          = "${var.name_prefix}-queue-oldest-task-age"
  alarm_description   = "Oldest queued Celery task older than ${var.queue_age_seconds}s (placeholder metric)."
  namespace           = var.custom_metric_namespace
  metric_name         = "CeleryQueueOldestTaskAgeSeconds"
  dimensions          = local.dims_env
  statistic           = "Maximum"
  period              = 300
  evaluation_periods  = 2
  threshold           = var.queue_age_seconds
  comparison_operator = "GreaterThanThreshold"
  treat_missing_data  = "notBreaching"
  alarm_actions       = [aws_sns_topic.alarms.arn]
  tags                = var.tags
}

# P1 security: any tenant chain failing verification (docs/11 §4 "Audit chain broken").
resource "aws_cloudwatch_metric_alarm" "audit_chain_failure" {
  alarm_name          = "${var.name_prefix}-audit-chain-verification-failed"
  alarm_description   = "P1 SECURITY: audit hash-chain verification failed for at least one tenant (SEC-007). Runbook R5."
  namespace           = local.security_ns
  metric_name         = local.security_filters.audit_chain_broken.metric
  statistic           = "Sum"
  period              = 3600
  evaluation_periods  = 1
  threshold           = 1
  comparison_operator = "GreaterThanOrEqualToThreshold"
  treat_missing_data  = "notBreaching"
  alarm_actions       = [aws_sns_topic.alarms.arn]
  ok_actions          = [aws_sns_topic.alarms.arn]
  tags                = var.tags
}

# The daily verification must actually run: no run recorded in 26 hours alarms (missing = breaching).
resource "aws_cloudwatch_metric_alarm" "audit_chain_not_run" {
  alarm_name          = "${var.name_prefix}-audit-chain-verification-missing"
  alarm_description   = "Daily audit chain verification has not checked any chain in the last day (SLO: 100% daily)."
  namespace           = local.security_ns
  metric_name         = local.security_filters.audit_chain_checked.metric
  statistic           = "Sum"
  period              = 86400
  evaluation_periods  = 1
  threshold           = 1
  comparison_operator = "LessThanThreshold"
  treat_missing_data  = "breaching"
  alarm_actions       = [aws_sns_topic.alarms.arn]
  ok_actions          = [aws_sns_topic.alarms.arn]
  tags                = var.tags
}

# --- Cost ------------------------------------------------------------------------------------

resource "aws_budgets_budget" "monthly" {
  count = var.monthly_budget_usd == null ? 0 : 1

  name         = "${var.name_prefix}-monthly"
  budget_type  = "COST"
  limit_amount = tostring(var.monthly_budget_usd)
  limit_unit   = "USD"
  time_unit    = "MONTHLY"

  dynamic "notification" {
    for_each = [50, 80, 100]
    content {
      comparison_operator       = "GREATER_THAN"
      threshold                 = notification.value
      threshold_type            = "PERCENTAGE"
      notification_type         = "ACTUAL"
      subscriber_sns_topic_arns = [aws_sns_topic.alarms.arn]
    }
  }

  tags = var.tags
}
