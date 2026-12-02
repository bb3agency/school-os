# Edge (TB1, SEC-022): only 80/443 are open to the internet; HTTP redirects; TLS 1.2+; WAF managed + rate rules.

mock_provider "aws" {}

variables {
  name               = "sos-test"
  vpc_id             = "vpc-0123456789abcdef0"
  vpc_cidr           = "10.20.0.0/16"
  public_subnet_ids  = ["subnet-00000000000000001", "subnet-00000000000000002"]
  domain_names       = ["app.example.test", "admin.example.test"]
  access_logs_bucket = "sos-test-logs"
  log_kms_key_arn    = "arn:aws:kms:ap-south-1:111122223333:key/00000000-0000-0000-0000-000000000001"
}

run "only_80_and_443_public" {
  command = plan

  assert {
    condition = (aws_vpc_security_group_ingress_rule.https_v4.from_port == 443 && aws_vpc_security_group_ingress_rule.https_v4.to_port == 443
    && aws_vpc_security_group_ingress_rule.http_v4.from_port == 80 && aws_vpc_security_group_ingress_rule.http_v4.to_port == 80)
    error_message = "The ALB admits only 80 and 443 from the internet."
  }

  assert {
    condition     = aws_vpc_security_group_egress_rule.web.cidr_ipv4 == var.vpc_cidr && aws_vpc_security_group_egress_rule.web.from_port == 3000
    error_message = "ALB egress is limited to the web port inside the VPC."
  }
}

run "tls_and_redirect" {
  command = plan

  assert {
    condition     = aws_lb_listener.https.ssl_policy == "ELBSecurityPolicy-TLS13-1-2-Res-2021-06"
    error_message = "TLS 1.2+ with TLS 1.3, restricted to AEAD forward-secret suites (no TLS 1.2 CBC; audit 2026-10-05 hardening)."
  }

  assert {
    condition     = one(aws_lb_listener.http.default_action).type == "redirect" && one(one(aws_lb_listener.http.default_action).redirect).protocol == "HTTPS"
    error_message = "HTTP must redirect to HTTPS."
  }

  assert {
    condition     = aws_lb.this.drop_invalid_header_fields && one(aws_lb.this.access_logs).enabled
    error_message = "Drop invalid headers and keep access logs."
  }
}

# Audit 2026-10-05 hardening: the plain TLS13-1-2 policy still offers TLS 1.2 CBC suites.
run "tls_policy_without_cbc_is_required" {
  command = plan

  variables {
    ssl_policy = "ELBSecurityPolicy-TLS13-1-2-2021-06"
  }

  expect_failures = [var.ssl_policy]
}

# Audit 2026-10-05 detection gap: an ALB-attached WAF inspects only the first 8 KB of a body, and
# SizeRestrictions_BODY counts instead of blocking (large JSON bodies are legitimate). No route
# takes anything but JSON (files go to presigned S3 URLs; multipart is refused by the API), so a
# body over 8 KB that is not JSON is blocked; JSON beyond 8 KB is left to the strict app parsers.
run "oversized_non_json_bodies_are_blocked" {
  command = plan

  assert {
    condition = length([
      for r in aws_wafv2_web_acl.this.rule : r
      if r.name == "block-oversized-non-json-body"
      && length(one(r.action).block) == 1
      && one(one(one(one(r.statement).and_statement).statement[0].size_constraint_statement).field_to_match).body[0].oversize_handling == "MATCH"
      && one(one(one(r.statement).and_statement).statement[0].size_constraint_statement).comparison_operator == "GT"
      && one(one(one(r.statement).and_statement).statement[0].size_constraint_statement).size == 8192
      && one(one(one(one(one(r.statement).and_statement).statement[1].not_statement).statement).byte_match_statement).search_string == "json"
    ]) == 1
    error_message = "A rule blocks bodies over 8 KB (oversize counts as a match) unless the Content-Type is JSON."
  }

  assert {
    condition = one([
      for r in aws_wafv2_web_acl.this.rule : r.priority if r.name == "block-oversized-non-json-body"
      ]) < min([
      for r in aws_wafv2_web_acl.this.rule : r.priority if startswith(r.name, "AWSManagedRules")
    ]...)
    error_message = "The oversize rule runs before the managed rule groups."
  }
}

run "waf_rules" {
  command = plan

  assert {
    condition = length(setintersection(
      toset([for r in aws_wafv2_web_acl.this.rule : r.name]),
      toset(["AWSManagedRulesCommonRuleSet", "AWSManagedRulesKnownBadInputsRuleSet", "AWSManagedRulesAmazonIpReputationList", "AWSManagedRulesSQLiRuleSet", "rate-limit-ip", "rate-limit-auth"]),
    )) == 6
    error_message = "WAF must include AWS managed rule groups and per-IP rate rules (SEC-022)."
  }

  assert {
    condition = one([
      for r in aws_wafv2_web_acl.this.rule :
      one(one(one(one(r.statement).rate_based_statement).scope_down_statement).byte_match_statement).search_string
      if r.name == "rate-limit-auth"
    ]) == "/bff/auth/"
    error_message = "The stricter auth rate limit covers the BFF sign-in routes (/bff/auth/*, apps/web)."
  }

  # FR-ACC-054: passwords, codes and links are POSTs under /bff/auth/ and have their own per-IP limit.
  assert {
    condition = one([
      for r in aws_wafv2_web_acl.this.rule : {
        limit = one(one(r.statement).rate_based_statement).limit
        parts = [for s in one(one(one(one(r.statement).rate_based_statement).scope_down_statement).and_statement).statement : one(s.byte_match_statement).search_string]
      }
      if r.name == "rate-limit-sign-in"
    ]) == { limit = 150, parts = ["/bff/auth/", "POST"] }
    error_message = "POSTs under /bff/auth/ have a per-IP limit of their own (ADR-0080)."
  }

  # FR-ACC-054, invariant 5: a password is never matched against the SQL and markup rules, whose matches
  # are logged.
  assert {
    condition = alltrue([
      for r in aws_wafv2_web_acl.this.rule :
      one(one(one(one(one(one(r.statement).managed_rule_group_statement).scope_down_statement).not_statement).statement).byte_match_statement).search_string == "/bff/auth/"
      if contains(["AWSManagedRulesCommonRuleSet", "AWSManagedRulesSQLiRuleSet"], r.name)
    ])
    error_message = "The body-inspecting groups skip the sign-in routes."
  }

  # P2-07: rate rules answer 429 problem+json with Retry-After; the machine paths have their own rule.
  assert {
    condition = alltrue([
      for r in aws_wafv2_web_acl.this.rule :
      one(one(one(r.action).block).custom_response).response_code == 429
      && one(one(one(one(r.action).block).custom_response).response_header).name == "Retry-After"
      if startswith(r.name, "rate-limit-")
    ]) && length([for r in aws_wafv2_web_acl.this.rule : r if startswith(r.name, "rate-limit-")]) == 8
    error_message = "Every WAF rate rule answers 429 with Retry-After (RFC 6585, RFC 9110)."
  }

  assert {
    condition = one([
      for r in aws_wafv2_web_acl.this.rule :
      one(one(r.statement).rate_based_statement).limit
      if r.name == "rate-limit-machine"
    ]) == var.waf_machine_rate_limit_per_5min
    error_message = "The machine paths (fleet heartbeat, Tally edge) have their own per-IP rate rule."
  }

  assert {
    condition     = one(aws_wafv2_web_acl.this.custom_response_body).content_type == "APPLICATION_JSON"
    error_message = "The WAF 429 body is a JSON problem."
  }

  assert {
    condition     = length(aws_wafv2_web_acl_logging_configuration.this.redacted_fields) == 4
    error_message = "WAF logs redact authorization, cookie and service-token headers and the query string (SEC-008)."
  }
}

# SEC-036 (docs/07 §11.2): the public surface has its own per-IP rate rules, scoped to the path
# prefix, before the managed rule groups.
run "public_surface_rate_rules" {
  command = plan

  assert {
    condition = { for r in aws_wafv2_web_acl.this.rule :
      r.name => {
        prefix   = one(one(one(one(r.statement).rate_based_statement).scope_down_statement).byte_match_statement).search_string
        position = one(one(one(one(r.statement).rate_based_statement).scope_down_statement).byte_match_statement).positional_constraint
        limit    = one(one(r.statement).rate_based_statement).limit
        key      = one(one(r.statement).rate_based_statement).aggregate_key_type
      }
      if contains(["rate-limit-public-link", "rate-limit-verify", "rate-limit-webhook", "rate-limit-disclosure"], r.name)
      } == {
      "rate-limit-public-link" = { prefix = "/p/", position = "STARTS_WITH", limit = 300, key = "IP" }
      "rate-limit-verify"      = { prefix = "/v/", position = "STARTS_WITH", limit = 300, key = "IP" }
      "rate-limit-webhook"     = { prefix = "/api/v1/webhooks/", position = "STARTS_WITH", limit = 2000, key = "IP" }
      "rate-limit-disclosure"  = { prefix = "/d/", position = "STARTS_WITH", limit = 300, key = "IP" }
    }
    error_message = "Parent links (/p/), certificate verification (/v/), webhooks (/api/v1/webhooks/) and disclosure pages (/d/) each have a per-IP rate rule (SEC-036, NFR-SEC-008)."
  }

  assert {
    condition = max([
      for r in aws_wafv2_web_acl.this.rule : r.priority if startswith(r.name, "rate-limit-")
      ]...) < min([
      for r in aws_wafv2_web_acl.this.rule : r.priority if startswith(r.name, "AWSManagedRules")
    ]...) && length(distinct([for r in aws_wafv2_web_acl.this.rule : r.priority])) == length(aws_wafv2_web_acl.this.rule)
    error_message = "Rate rules run before the managed rule groups and no two rules share a priority."
  }
}

# A path limit above the general per-IP limit would never apply (rate-limit-ip blocks first).
run "path_limit_above_general_limit_is_refused" {
  command = plan

  variables {
    waf_webhook_rate_limit_per_5min = 5000
  }

  expect_failures = [var.waf_webhook_rate_limit_per_5min]
}

run "api_not_routed_by_default" {
  command = plan

  assert {
    condition     = length(aws_lb_target_group.api) == 0 && length(aws_lb_listener_rule.fleet_heartbeat) == 0 && length(aws_lb_listener_rule.tally_edge) == 0 && length(aws_lb_listener_rule.webhooks) == 0
    error_message = "The API is internal unless the fleet heartbeat, the Tally edge routes or the webhooks are explicitly exposed."
  }
}

run "heartbeat_exposes_only_one_path" {
  command = plan

  variables {
    expose_fleet_heartbeat = true
  }

  assert {
    condition     = flatten([for c in aws_lb_listener_rule.fleet_heartbeat[0].condition : [for p in c.path_pattern : tolist(p.values)]]) == ["/api/v1/fleet/heartbeat", "/api/v1/fleet/whatsapp-relay/pull"]
    error_message = "Only POST /api/v1/fleet/heartbeat and the relay pull reach the API."
  }

  assert {
    condition     = length(aws_lb_listener_rule.tally_edge) == 0
    error_message = "The heartbeat switch does not expose the Tally edge routes."
  }
}

# D61 (ADR-0032; docs/10 §13): the Tally edge agent reaches the API only on /api/v1/edge/tally/*.
run "tally_edge_not_routed_by_default" {
  command = plan

  assert {
    condition     = length(aws_lb_listener_rule.tally_edge) == 0 && length(aws_lb_target_group.api) == 0
    error_message = "The Tally edge routes are not exposed unless expose_tally_edge is set."
  }
}

run "tally_edge_exposes_only_its_path" {
  command = plan

  variables {
    expose_tally_edge = true
  }

  assert {
    condition     = flatten([for c in aws_lb_listener_rule.tally_edge[0].condition : [for p in c.path_pattern : tolist(p.values)]]) == ["/api/v1/edge/tally/*"]
    error_message = "Only /api/v1/edge/tally/* reaches the API; no wider /api/v1 pattern."
  }

  assert {
    condition     = toset(flatten([for c in aws_lb_listener_rule.tally_edge[0].condition : [for m in c.http_request_method : tolist(m.values)]])) == toset(["GET", "POST", "PUT"])
    error_message = "Only the methods the edge agent uses (GET config, PUT catalog, POST enrol, syncs and key-rotation)."
  }

  assert {
    condition     = one(aws_lb_listener_rule.tally_edge[0].action).type == "forward" && length(aws_lb_target_group.api) == 1 && length(aws_vpc_security_group_egress_rule.api) == 1
    error_message = "The rule forwards to the API target group."
  }

  # Every other path, /api/v1 included, stays on the web/BFF default action.
  assert {
    condition     = length(aws_lb_listener_rule.fleet_heartbeat) == 0 && one(aws_lb_listener.https.default_action).type == "forward"
    error_message = "Exposing the edge routes opens nothing else of the API."
  }

  assert {
    condition = length([
      for r in aws_wafv2_web_acl.this.rule : r
      if r.name == "rate-limit-machine"
      && one(one(r.statement).rate_based_statement).aggregate_key_type == "IP"
      && contains([
        for s in one(one(one(one(r.statement).rate_based_statement).scope_down_statement).or_statement).statement :
        one(s.byte_match_statement).search_string
      ], "/api/v1/edge/")
    ]) == 1
    error_message = "The per-IP machine rate rule covers /api/v1/edge/ (WAF, before the signature checks)."
  }
}

# ADR-0047 decision 4, ADR-0070, ADR-0072 (FR-DED-013..017; docs/10 §11.2): provider webhooks reach
# the API only on /api/v1/webhooks/*, only with GET (Meta's challenge) and POST, behind the per-IP
# webhook rate rule; the body-inspecting managed groups skip that prefix only while it is routed.
# FR-DED-013 (not routed by default), FR-DED-015 (no webhook scope-down without routed webhooks).
run "webhooks_not_routed_by_default" {
  command = plan

  assert {
    condition     = length(aws_lb_listener_rule.webhooks) == 0
    error_message = "The webhooks stay on the web/BFF default action (which refuses them) unless expose_webhooks is set."
  }

  assert {
    condition = alltrue([
      for r in aws_wafv2_web_acl.this.rule :
      length(one(one(r.statement).managed_rule_group_statement).scope_down_statement) == 0
      if startswith(r.name, "AWSManagedRules") && !contains(["AWSManagedRulesCommonRuleSet", "AWSManagedRulesSQLiRuleSet"], r.name)
    ])
    error_message = "Without routed webhooks only the two body groups skip anything (the sign-in routes, see waf_rules)."
  }
}

# FR-DED-013 (only GET and POST on /api/v1/webhooks/*, nothing else of the API),
# FR-DED-015 (only Common and SQLi skip the prefix; the rate rule still applies).
run "webhooks_expose_only_their_prefix" {
  command = plan

  variables {
    expose_webhooks = true
  }

  assert {
    condition     = flatten([for c in aws_lb_listener_rule.webhooks[0].condition : [for p in c.path_pattern : tolist(p.values)]]) == ["/api/v1/webhooks/*"]
    error_message = "Only /api/v1/webhooks/* reaches the API; no wider /api/v1 pattern."
  }

  assert {
    condition     = toset(flatten([for c in aws_lb_listener_rule.webhooks[0].condition : [for m in c.http_request_method : tolist(m.values)]])) == toset(["GET", "POST"])
    error_message = "GET for Meta's subscription challenge, POST for deliveries; nothing else."
  }

  assert {
    condition     = one(aws_lb_listener_rule.webhooks[0].action).type == "forward" && length(aws_lb_target_group.api) == 1 && length(aws_vpc_security_group_egress_rule.api) == 1
    error_message = "The rule forwards to the API target group."
  }

  assert {
    condition     = length(aws_lb_listener_rule.fleet_heartbeat) == 0 && length(aws_lb_listener_rule.tally_edge) == 0 && one(aws_lb_listener.https.default_action).type == "forward"
    error_message = "Exposing the webhooks opens nothing else of the API."
  }

  assert {
    condition = toset([
      for r in aws_wafv2_web_acl.this.rule : r.name
      if startswith(r.name, "AWSManagedRules") && length(one(one(r.statement).managed_rule_group_statement).scope_down_statement) == 1
    ]) == toset(["AWSManagedRulesCommonRuleSet", "AWSManagedRulesSQLiRuleSet"])
    error_message = "Only the Common and SQLi groups (body rules) skip a prefix; IP reputation, known bad inputs and Linux still run."
  }

  assert {
    condition = alltrue([
      for r in aws_wafv2_web_acl.this.rule :
      [for s in one(one(one(one(one(one(r.statement).managed_rule_group_statement).scope_down_statement).not_statement).statement).or_statement).statement : one(s.byte_match_statement).search_string] == ["/bff/auth/", "/api/v1/webhooks/"]
      if contains(["AWSManagedRulesCommonRuleSet", "AWSManagedRulesSQLiRuleSet"], r.name)
    ])
    error_message = "The scope-down excludes exactly the sign-in routes and the webhook prefix."
  }

  assert {
    condition = one([
      for r in aws_wafv2_web_acl.this.rule :
      one(one(one(one(r.statement).rate_based_statement).scope_down_statement).byte_match_statement).search_string
      if r.name == "rate-limit-webhook"
    ]) == "/api/v1/webhooks/"
    error_message = "The per-IP webhook rate rule covers the routed prefix."
  }
}

# FR-DED-014: the listener rule refuses to plan unless the webhook rate rule covers the prefix.
run "webhooks_need_the_webhook_rate_rule" {
  command = plan

  variables {
    expose_webhooks         = true
    waf_webhook_path_prefix = "/api/v1/hooks/"
  }

  expect_failures = [aws_lb_listener_rule.webhooks]
}

# Exposing the edge routes without a per-IP rate rule over them is refused.
run "tally_edge_needs_the_machine_rate_rule" {
  command = plan

  variables {
    expose_tally_edge         = true
    waf_machine_path_prefixes = ["/api/v1/fleet/", "/api/v1/other/"]
  }

  expect_failures = [aws_lb_listener_rule.tally_edge]
}
