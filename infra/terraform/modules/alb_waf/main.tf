# Public edge (TB1): ALB with TLS 1.2+/1.3 (ACM), HTTP->HTTPS redirect, access logs, and WAFv2 with AWS
# managed rule groups + per-IP rate rules (SEC-022; public surface SEC-036). Only the web/BFF is
# routed; the API is internal, except three machine-authenticated path groups, each behind its own
# switch: the HMAC fleet heartbeat and relay pull (expose_fleet_heartbeat), the signed Tally
# edge-agent routes /api/v1/edge/tally/* (expose_tally_edge; ADR-0032, D61) and the provider
# webhooks /api/v1/webhooks/* (expose_webhooks; ADR-0047, ADR-0070, ADR-0072; FR-DED-013..017).

locals {
  # The API target group exists only while at least one machine path is routed to it.
  api_routed = var.expose_fleet_heartbeat || var.expose_tally_edge || var.expose_webhooks

  # Provider webhooks carry free text (a parent's WhatsApp reply, a payment note): the body rules of
  # the Common and SQLi groups would block a reply that merely looks like markup or SQL, and Meta
  # would retry it for 7 days and then drop it. Those two groups therefore skip the webhook prefix
  # while it is routed to the API, where the provider's signature over the raw body is the authority
  # (require_webhook_signature) and the body is parsed strictly, never rendered. The IP reputation,
  # known-bad-inputs and Linux groups and the per-IP webhook rate rule still apply.
  #
  # The sign-in routes (/bff/auth/, ADR-0080) always skip them: a good password may look like SQL or
  # markup, and a match would both refuse the person without a word of help and write the matched
  # piece of the password into the WAF log (matchedData, invariant 5). Those bodies are small JSON,
  # parsed strictly and never stored or shown.
  webhook_body_rule_groups = ["AWSManagedRulesCommonRuleSet", "AWSManagedRulesSQLiRuleSet"]
}

# --- Certificate ------------------------------------------------------------------

resource "aws_acm_certificate" "this" {
  domain_name               = var.domain_names[0]
  subject_alternative_names = slice(var.domain_names, 1, length(var.domain_names))
  validation_method         = "DNS"
  key_algorithm             = "RSA_2048"
  tags                      = var.tags

  lifecycle {
    create_before_destroy = true
  }
}

resource "aws_route53_record" "validation" {
  for_each = var.route53_zone_id == null ? {} : {
    for o in aws_acm_certificate.this.domain_validation_options : o.domain_name => o
  }

  zone_id         = var.route53_zone_id
  name            = each.value.resource_record_name
  type            = each.value.resource_record_type
  records         = [each.value.resource_record_value]
  ttl             = 300
  allow_overwrite = true
}

# Waits until the certificate is issued. Without a Route 53 zone, add the records from the
# acm_validation_records output at your DNS provider while this waits (timeout 2 h).
resource "aws_acm_certificate_validation" "this" {
  certificate_arn         = aws_acm_certificate.this.arn
  validation_record_fqdns = var.route53_zone_id == null ? null : [for r in aws_route53_record.validation : r.fqdn]

  timeouts {
    create = "2h"
  }
}

# --- Security group -----------------------------------------------------------------

resource "aws_security_group" "alb" {
  name        = "${var.name}-alb"
  description = "Public ALB: 80/443 from the internet, egress to app tasks only"
  vpc_id      = var.vpc_id
  tags        = merge(var.tags, { Name = "${var.name}-alb" })
}

# Public web entry point for schools (browsers on office PCs/phones): must accept the internet.
#trivy:ignore:AVD-AWS-0107
resource "aws_vpc_security_group_ingress_rule" "https_v4" {
  security_group_id = aws_security_group.alb.id
  description       = "HTTPS from the internet (schools)"
  ip_protocol       = "tcp"
  from_port         = 443
  to_port           = 443
  cidr_ipv4         = "0.0.0.0/0"
}

# Port 80 only issues a 301 redirect to HTTPS (listener below); no content is served over HTTP.
#trivy:ignore:AVD-AWS-0107
resource "aws_vpc_security_group_ingress_rule" "http_v4" {
  security_group_id = aws_security_group.alb.id
  description       = "HTTP from the internet (redirect to HTTPS only)"
  ip_protocol       = "tcp"
  from_port         = 80
  to_port           = 80
  cidr_ipv4         = "0.0.0.0/0"
}

resource "aws_vpc_security_group_egress_rule" "web" {
  security_group_id = aws_security_group.alb.id
  description       = "To web tasks"
  ip_protocol       = "tcp"
  from_port         = var.web_port
  to_port           = var.web_port
  cidr_ipv4         = var.vpc_cidr
}

resource "aws_vpc_security_group_egress_rule" "api" {
  count = local.api_routed ? 1 : 0

  security_group_id = aws_security_group.alb.id
  description       = "To API tasks (fleet heartbeat, Tally edge and webhook routes only)"
  ip_protocol       = "tcp"
  from_port         = var.api_port
  to_port           = var.api_port
  cidr_ipv4         = var.vpc_cidr
}

# --- Load balancer -------------------------------------------------------------------

# Internet-facing by design: this is the product's public entry point, protected by WAF (SEC-022).
#trivy:ignore:AVD-AWS-0053
resource "aws_lb" "this" {
  name                       = "${var.name}-alb"
  load_balancer_type         = "application"
  internal                   = false
  security_groups            = [aws_security_group.alb.id]
  subnets                    = var.public_subnet_ids
  idle_timeout               = var.idle_timeout
  drop_invalid_header_fields = true
  desync_mitigation_mode     = "strictest"
  enable_deletion_protection = var.deletion_protection
  enable_http2               = true

  access_logs {
    bucket  = var.access_logs_bucket
    prefix  = "alb"
    enabled = true
  }

  tags = var.tags
}

resource "aws_lb_target_group" "web" {
  name                 = "${var.name}-web"
  port                 = var.web_port
  protocol             = "HTTP"
  target_type          = "ip"
  vpc_id               = var.vpc_id
  deregistration_delay = 30

  health_check {
    path                = var.web_health_check_path
    matcher             = "200"
    interval            = 15
    healthy_threshold   = 2
    unhealthy_threshold = 3
  }

  tags = var.tags
}

resource "aws_lb_target_group" "api" {
  count = local.api_routed ? 1 : 0

  name                 = "${var.name}-api"
  port                 = var.api_port
  protocol             = "HTTP"
  target_type          = "ip"
  vpc_id               = var.vpc_id
  deregistration_delay = 30

  health_check {
    path                = var.api_health_check_path
    matcher             = "200"
    interval            = 15
    healthy_threshold   = 2
    unhealthy_threshold = 3
  }

  tags = var.tags
}

resource "aws_lb_listener" "http" {
  load_balancer_arn = aws_lb.this.arn
  port              = 80
  protocol          = "HTTP"

  default_action {
    type = "redirect"
    redirect {
      port        = "443"
      protocol    = "HTTPS"
      status_code = "HTTP_301"
    }
  }
}

# ssl_policy comes from a variable whose validation allows only ELBSecurityPolicy-TLS13-1-2-Res-* or
# ELBSecurityPolicy-TLS13-1-3-* (TLS 1.2+ without CBC suites).
resource "aws_lb_listener" "https" {
  load_balancer_arn = aws_lb.this.arn
  port              = 443
  protocol          = "HTTPS"
  ssl_policy        = var.ssl_policy # nosemgrep: terraform.aws.security.insecure-load-balancer-tls-version.insecure-load-balancer-tls-version
  certificate_arn   = aws_acm_certificate_validation.this.certificate_arn

  default_action {
    type             = "forward"
    target_group_arn = aws_lb_target_group.web.arn
  }
}

# Only the exact heartbeat and relay-pull paths + POST reach the API; everything else under
# /api/v1 is internal. The relay pull (FP-12, ADR-0070) is the dedicated hosts' second signed call,
# same key and switch.
resource "aws_lb_listener_rule" "fleet_heartbeat" {
  count = var.expose_fleet_heartbeat ? 1 : 0

  listener_arn = aws_lb_listener.https.arn
  priority     = 10

  condition {
    path_pattern {
      values = ["/api/v1/fleet/heartbeat", "/api/v1/fleet/whatsapp-relay/pull"]
    }
  }

  condition {
    http_request_method {
      values = ["POST"]
    }
  }

  action {
    type             = "forward"
    target_group_arn = aws_lb_target_group.api[0].arn
  }
}

# Tally edge agent (ADR-0032, D61; docs/10 §13): only /api/v1/edge/tally/* with the methods the
# agent uses reaches the API; every other /api/v1 path stays on the web/BFF default action. The
# API's signature checks (app/tally/agent_auth.py) are the authority; the WAF machine rate rule
# (rate-limit-machine, per IP) runs in front of them. Bodies: an ALB-attached WAF inspects only
# the first 8 KB, so the 1 MiB limit is the API's (413 before parsing, core.middleware); the
# block-oversized-non-json-body rule still refuses large non-JSON bodies here.
resource "aws_lb_listener_rule" "tally_edge" {
  count = var.expose_tally_edge ? 1 : 0

  listener_arn = aws_lb_listener.https.arn
  priority     = 20

  condition {
    path_pattern {
      values = ["/api/v1/edge/tally/*"]
    }
  }

  condition {
    http_request_method {
      values = ["GET", "POST", "PUT"]
    }
  }

  action {
    type             = "forward"
    target_group_arn = aws_lb_target_group.api[0].arn
  }

  lifecycle {
    precondition {
      condition     = anytrue([for p in var.waf_machine_path_prefixes : startswith("/api/v1/edge/tally/", lower(p))])
      error_message = "expose_tally_edge needs a waf_machine_path_prefixes entry covering /api/v1/edge/tally/ (per-IP rate limit)."
    }
  }
}

# Provider webhooks (ADR-0047 decision 4; ADR-0070; ADR-0072; FR-DED-013..017): Razorpay and Meta
# call /api/v1/webhooks/* on the API directly (the BFF refuses that prefix). Each route has its own
# guard (require_webhook_signature / require_meta_verify_token, pinned in
# app/public/public_routes.yaml); Meta's subscription challenge is a GET, deliveries are POSTs. The
# per-IP rate rule rate-limit-webhook runs in front; bodies up to Meta's 3 MB are JSON, so the
# oversized non-JSON rule does not refuse them, and the API's own limits (core.middleware) apply.
resource "aws_lb_listener_rule" "webhooks" {
  count = var.expose_webhooks ? 1 : 0

  listener_arn = aws_lb_listener.https.arn
  priority     = 30

  condition {
    path_pattern {
      values = ["/api/v1/webhooks/*"]
    }
  }

  condition {
    http_request_method {
      values = ["GET", "POST"]
    }
  }

  action {
    type             = "forward"
    target_group_arn = aws_lb_target_group.api[0].arn
  }

  lifecycle {
    precondition {
      condition     = startswith("/api/v1/webhooks/", lower(var.waf_webhook_path_prefix))
      error_message = "expose_webhooks needs waf_webhook_path_prefix to cover /api/v1/webhooks/ (per-IP rate limit)."
    }
  }
}

# --- Route 53 alias records (optional) -------------------------------------------------

resource "aws_route53_record" "alias" {
  for_each = var.route53_zone_id == null ? toset([]) : toset(var.domain_names)

  zone_id = var.route53_zone_id
  name    = each.key
  type    = "A"

  alias {
    name                   = aws_lb.this.dns_name
    zone_id                = aws_lb.this.zone_id
    evaluate_target_health = true
  }
}

# --- WAF ---------------------------------------------------------------------------------

locals {
  managed_rule_groups = [
    # name, priority, overrides-to-count
    { name = "AWSManagedRulesAmazonIpReputationList", priority = 10, count_rules = [] },
    { name = "AWSManagedRulesKnownBadInputsRuleSet", priority = 20, count_rules = [] },
    # Imports and bulk JSON bodies exceed the 8 KB body inspection limit; size is enforced by the app.
    { name = "AWSManagedRulesCommonRuleSet", priority = 30, count_rules = ["SizeRestrictions_BODY"] },
    { name = "AWSManagedRulesSQLiRuleSet", priority = 40, count_rules = [] },
    { name = "AWSManagedRulesLinuxRuleSet", priority = 50, count_rules = [] },
  ]

  # Public surface (SEC-036, docs/07 §11.2): one per-IP rate rule per path group, before the managed
  # groups. The app adds its own per-IP and per-handle limits behind these (public_lookup_fail,
  # cert_verify_ip, webhook_route). Webhooks come from Razorpay's and Meta's shared egress addresses,
  # which carry every school's deliveries, so their limit is higher; a 429 only delays them (both
  # providers retry). Every limit here is at most waf_rate_limit_per_5min (see variables.tf).
  path_rate_rules = [
    # name, priority, limit, URI prefix
    { name = "rate-limit-public-link", priority = 6, limit = var.waf_public_link_rate_limit_per_5min, prefix = var.waf_public_link_path_prefix },
    { name = "rate-limit-verify", priority = 7, limit = var.waf_verify_rate_limit_per_5min, prefix = var.waf_verify_path_prefix },
    { name = "rate-limit-webhook", priority = 8, limit = var.waf_webhook_rate_limit_per_5min, prefix = var.waf_webhook_path_prefix },
    # CBSE disclosure pages (/d/{key}, ADR-0051; NFR-SEC-008), on the parent origin like /p/.
    { name = "rate-limit-disclosure", priority = 9, limit = var.waf_disclosure_rate_limit_per_5min, prefix = var.waf_disclosure_path_prefix },
  ]
}

resource "aws_wafv2_web_acl" "this" {
  name        = "${var.name}-web-acl"
  description = "SchoolOS edge protection - SEC-022"
  scope       = "REGIONAL"

  default_action {
    allow {}
  }

  custom_response_body {
    key          = "rate_limited"
    content_type = "APPLICATION_JSON"
    content      = jsonencode({ type = "https://docs.schoolos.example/errors/rate_limited", title = "Too many requests", status = 429, code = "rate_limited", detail = "Too many requests from this network. Wait a few minutes and try again." })
  }

  # Machine paths (fleet heartbeat, Tally edge agent /api/v1/edge/tally/*; P2-07, D61): a tight
  # per-IP budget in front of the HMAC checks. The app adds its own fail-closed per-IP layer and per-device limits.
  rule {
    name     = "rate-limit-machine"
    priority = 3

    action {
      block {
        custom_response {
          response_code            = 429
          custom_response_body_key = "rate_limited"
          response_header {
            name  = "Retry-After"
            value = tostring(var.waf_rate_window_sec)
          }
        }
      }
    }

    statement {
      rate_based_statement {
        limit                 = var.waf_machine_rate_limit_per_5min
        aggregate_key_type    = "IP"
        evaluation_window_sec = var.waf_rate_window_sec

        scope_down_statement {
          or_statement {
            dynamic "statement" {
              for_each = var.waf_machine_path_prefixes
              content {
                byte_match_statement {
                  search_string         = statement.value
                  positional_constraint = "STARTS_WITH"
                  field_to_match {
                    uri_path {}
                  }
                  text_transformation {
                    priority = 0
                    type     = "URL_DECODE"
                  }
                  text_transformation {
                    priority = 1
                    type     = "NORMALIZE_PATH"
                  }
                  text_transformation {
                    priority = 2
                    type     = "LOWERCASE"
                  }
                }
              }
            }
          }
        }
      }
    }

    visibility_config {
      cloudwatch_metrics_enabled = true
      metric_name                = "${var.name}-rate-limit-machine"
      sampled_requests_enabled   = true
    }
  }

  rule {
    name     = "rate-limit-auth"
    priority = 1

    # 429 problem+json with Retry-After (RFC 6585, RFC 9110), like the app's own limits (P2-07).
    action {
      block {
        custom_response {
          response_code            = 429
          custom_response_body_key = "rate_limited"
          response_header {
            name  = "Retry-After"
            value = tostring(var.waf_rate_window_sec)
          }
        }
      }
    }

    statement {
      rate_based_statement {
        limit                 = var.waf_auth_rate_limit_per_5min
        aggregate_key_type    = "IP"
        evaluation_window_sec = var.waf_rate_window_sec

        scope_down_statement {
          byte_match_statement {
            search_string         = var.waf_auth_path_prefix
            positional_constraint = "STARTS_WITH"
            field_to_match {
              uri_path {}
            }
            text_transformation {
              priority = 0
              type     = "URL_DECODE"
            }
            text_transformation {
              priority = 1
              type     = "NORMALIZE_PATH"
            }
            text_transformation {
              priority = 2
              type     = "LOWERCASE"
            }
          }
        }
      }
    }

    visibility_config {
      cloudwatch_metrics_enabled = true
      metric_name                = "${var.name}-rate-limit-auth"
      sampled_requests_enabled   = true
    }
  }

  # Our own sign-in (ADR-0080, FR-ACC-054): every password, code, forgotten-password request and link is
  # a POST under /bff/auth/. A whole staff room shares one address in the morning, so this is a cap on
  # guessing at speed; the api counts per person, per address and overall (ADR-0075).
  rule {
    name     = "rate-limit-sign-in"
    priority = 4

    action {
      block {
        custom_response {
          response_code            = 429
          custom_response_body_key = "rate_limited"
          response_header {
            name  = "Retry-After"
            value = tostring(var.waf_rate_window_sec)
          }
        }
      }
    }

    statement {
      rate_based_statement {
        limit                 = var.waf_sign_in_rate_limit_per_5min
        aggregate_key_type    = "IP"
        evaluation_window_sec = var.waf_rate_window_sec

        scope_down_statement {
          and_statement {
            statement {
              byte_match_statement {
                search_string         = var.waf_auth_path_prefix
                positional_constraint = "STARTS_WITH"
                field_to_match {
                  uri_path {}
                }
                text_transformation {
                  priority = 0
                  type     = "URL_DECODE"
                }
                text_transformation {
                  priority = 1
                  type     = "NORMALIZE_PATH"
                }
                text_transformation {
                  priority = 2
                  type     = "LOWERCASE"
                }
              }
            }
            statement {
              byte_match_statement {
                search_string         = "POST"
                positional_constraint = "EXACTLY"
                field_to_match {
                  method {}
                }
                text_transformation {
                  priority = 0
                  type     = "NONE"
                }
              }
            }
          }
        }
      }
    }

    visibility_config {
      cloudwatch_metrics_enabled = true
      metric_name                = "${var.name}-rate-limit-sign-in"
      sampled_requests_enabled   = true
    }
  }

  rule {
    name     = "rate-limit-ip"
    priority = 2

    # 429 problem+json with Retry-After (RFC 6585, RFC 9110), like the app's own limits (P2-07).
    action {
      block {
        custom_response {
          response_code            = 429
          custom_response_body_key = "rate_limited"
          response_header {
            name  = "Retry-After"
            value = tostring(var.waf_rate_window_sec)
          }
        }
      }
    }

    statement {
      rate_based_statement {
        limit                 = var.waf_rate_limit_per_5min
        aggregate_key_type    = "IP"
        evaluation_window_sec = var.waf_rate_window_sec
      }
    }

    visibility_config {
      cloudwatch_metrics_enabled = true
      metric_name                = "${var.name}-rate-limit-ip"
      sampled_requests_enabled   = true
    }
  }

  # Audit 2026-10-05 detection gap: an ALB-attached WAF inspects only the first 8 KB of a body and
  # SizeRestrictions_BODY only counts (bulk JSON bodies are legitimate). No route takes anything but
  # JSON (files go to presigned S3 URLs; the API refuses multipart), so a body over 8 KB that is not
  # JSON is blocked. Larger JSON is parsed strictly by the BFF and the API (1 MiB cap, Pydantic).
  rule {
    name     = "block-oversized-non-json-body"
    priority = 5

    action {
      block {}
    }

    statement {
      and_statement {
        statement {
          size_constraint_statement {
            comparison_operator = "GT"
            size                = 8192
            field_to_match {
              body {
                oversize_handling = "MATCH"
              }
            }
            text_transformation {
              priority = 0
              type     = "NONE"
            }
          }
        }
        statement {
          not_statement {
            statement {
              byte_match_statement {
                search_string         = "json"
                positional_constraint = "CONTAINS"
                field_to_match {
                  single_header {
                    name = "content-type"
                  }
                }
                text_transformation {
                  priority = 0
                  type     = "LOWERCASE"
                }
              }
            }
          }
        }
      }
    }

    visibility_config {
      cloudwatch_metrics_enabled = true
      metric_name                = "${var.name}-block-oversized-non-json-body"
      sampled_requests_enabled   = true
    }
  }

  # Parent link pages (/p/), certificate verification pages (/v/, on the verify host), disclosure
  # pages (/d/) and provider
  # webhooks (/api/v1/webhooks/): per-IP rate rules answering 429 like the ones above (SEC-036).
  dynamic "rule" {
    for_each = local.path_rate_rules
    content {
      name     = rule.value.name
      priority = rule.value.priority

      # 429 problem+json with Retry-After (RFC 6585, RFC 9110), like the app's own limits (P2-07).
      action {
        block {
          custom_response {
            response_code            = 429
            custom_response_body_key = "rate_limited"
            response_header {
              name  = "Retry-After"
              value = tostring(var.waf_rate_window_sec)
            }
          }
        }
      }

      statement {
        rate_based_statement {
          limit                 = rule.value.limit
          aggregate_key_type    = "IP"
          evaluation_window_sec = var.waf_rate_window_sec

          scope_down_statement {
            byte_match_statement {
              search_string         = rule.value.prefix
              positional_constraint = "STARTS_WITH"
              field_to_match {
                uri_path {}
              }
              text_transformation {
                priority = 0
                type     = "URL_DECODE"
              }
              text_transformation {
                priority = 1
                type     = "NORMALIZE_PATH"
              }
              text_transformation {
                priority = 2
                type     = "LOWERCASE"
              }
            }
          }
        }
      }

      visibility_config {
        cloudwatch_metrics_enabled = true
        metric_name                = "${var.name}-${rule.value.name}"
        sampled_requests_enabled   = true
      }
    }
  }

  dynamic "rule" {
    for_each = local.managed_rule_groups
    content {
      name     = rule.value.name
      priority = rule.value.priority

      override_action {
        none {}
      }

      statement {
        managed_rule_group_statement {
          vendor_name = "AWS"
          name        = rule.value.name

          # The sign-in routes skip the body-inspecting groups, and so do webhook bodies while webhooks
          # are routed (see locals). Two blocks, because WAF's or_statement needs at least two parts.
          dynamic "scope_down_statement" {
            for_each = !var.expose_webhooks && contains(local.webhook_body_rule_groups, rule.value.name) ? [1] : []
            content {
              not_statement {
                statement {
                  byte_match_statement {
                    search_string         = var.waf_auth_path_prefix
                    positional_constraint = "STARTS_WITH"
                    field_to_match {
                      uri_path {}
                    }
                    text_transformation {
                      priority = 0
                      type     = "URL_DECODE"
                    }
                    text_transformation {
                      priority = 1
                      type     = "NORMALIZE_PATH"
                    }
                    text_transformation {
                      priority = 2
                      type     = "LOWERCASE"
                    }
                  }
                }
              }
            }
          }
          dynamic "scope_down_statement" {
            for_each = var.expose_webhooks && contains(local.webhook_body_rule_groups, rule.value.name) ? [1] : []
            content {
              not_statement {
                statement {
                  or_statement {
                    dynamic "statement" {
                      for_each = [var.waf_auth_path_prefix, var.waf_webhook_path_prefix]
                      content {
                        byte_match_statement {
                          search_string         = statement.value
                          positional_constraint = "STARTS_WITH"
                          field_to_match {
                            uri_path {}
                          }
                          text_transformation {
                            priority = 0
                            type     = "URL_DECODE"
                          }
                          text_transformation {
                            priority = 1
                            type     = "NORMALIZE_PATH"
                          }
                          text_transformation {
                            priority = 2
                            type     = "LOWERCASE"
                          }
                        }
                      }
                    }
                  }
                }
              }
            }
          }

          dynamic "rule_action_override" {
            for_each = rule.value.count_rules
            content {
              name = rule_action_override.value
              action_to_use {
                count {}
              }
            }
          }
        }
      }

      visibility_config {
        cloudwatch_metrics_enabled = true
        metric_name                = "${var.name}-${rule.value.name}"
        sampled_requests_enabled   = true
      }
    }
  }

  visibility_config {
    cloudwatch_metrics_enabled = true
    metric_name                = "${var.name}-web-acl"
    sampled_requests_enabled   = true
  }

  tags = var.tags
}

resource "aws_wafv2_web_acl_association" "alb" {
  resource_arn = aws_lb.this.arn
  web_acl_arn  = aws_wafv2_web_acl.this.arn
}

# WAF log group names must start with aws-waf-logs-.
resource "aws_cloudwatch_log_group" "waf" {
  name              = "aws-waf-logs-${var.name}"
  retention_in_days = var.waf_log_retention_days
  kms_key_id        = var.log_kms_key_arn
  tags              = var.tags
}

resource "aws_wafv2_web_acl_logging_configuration" "this" {
  resource_arn            = aws_wafv2_web_acl.this.arn
  log_destination_configs = [aws_cloudwatch_log_group.waf.arn]

  # Never log credentials or session cookies (invariant 5).
  redacted_fields {
    single_header {
      name = "authorization"
    }
  }
  redacted_fields {
    single_header {
      name = "cookie"
    }
  }
  redacted_fields {
    single_header {
      name = "x-service-token"
    }
  }
  # A query string can hold what a person searched for and, from old clients, the deprecated
  # personal-data search parameters (GET /api/v1/students?query=). WAF can only redact it whole.
  # The ALB access log cannot redact anything, so personal data never goes in a URL (SEC-008).
  redacted_fields {
    query_string {}
  }
}
