# Cognito sign-in events into the school audit chain (ADR-0077; FR-IAM-019..025, SEC-055).
# Off unless auth_events_url is set (not applied in any environment yet; ADR-0077 follow-ups).
# Staff pool only: the custom message trigger (CustomMessage_ForgotPassword, reset requested) and
# the post confirmation trigger (PostConfirmation_ConfirmForgotPassword, reset completed) call
# lambda/auth_events.py, which posts {v, kind, sub, ts, nonce} signed with the shared secret to
# SchoolOS's API. The secret lives in Secrets Manager (written outside Terraform, never in state)
# and the API reads it as SOS_COGNITO_AUTH_EVENTS_SECRET. On the PLUS plan, the operator may also
# subscribe the function to the exported user auth event log group (lockout_log_group_name) with
# a lockout rule read from real AUDIT-mode records (lockout_log_rule).

locals {
  auth_events_on = var.auth_events_url != null
}

resource "aws_secretsmanager_secret" "auth_events" {
  count = local.auth_events_on ? 1 : 0

  name        = "${var.secret_name_prefix}/cognito/auth-events-secret"
  description = "HMAC key shared by the Cognito auth-events Lambda and the API (SOS_COGNITO_AUTH_EVENTS_SECRET; ADR-0077, SEC-055). Value set outside Terraform: at least 32 random characters."
  kms_key_id  = var.secrets_kms_key_arn
  tags        = var.tags
}

data "archive_file" "auth_events" {
  count = local.auth_events_on ? 1 : 0

  type        = "zip"
  source_file = "${path.module}/lambda/auth_events.py"
  output_path = "${path.module}/.build/auth_events.zip"
}

resource "aws_iam_role" "auth_events" {
  count = local.auth_events_on ? 1 : 0

  name               = "${var.name_prefix}-cognito-auth-events"
  assume_role_policy = data.aws_iam_policy_document.pre_token_assume.json
  tags               = var.tags
}

data "aws_iam_policy_document" "auth_events" {
  count = local.auth_events_on ? 1 : 0

  statement {
    sid       = "ReadSharedSecret"
    actions   = ["secretsmanager:GetSecretValue"]
    resources = [aws_secretsmanager_secret.auth_events[0].arn]
  }

  statement {
    sid       = "DecryptSharedSecret"
    actions   = ["kms:Decrypt"]
    resources = [var.secrets_kms_key_arn]
  }

  statement {
    sid       = "Logs"
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = ["${aws_cloudwatch_log_group.auth_events[0].arn}:*"]
  }

  # tracing_config Active: without these the function's traces are dropped (no resource-level control).
  statement {
    sid       = "Tracing"
    actions   = ["xray:PutTraceSegments", "xray:PutTelemetryRecords"]
    resources = ["*"]
  }
}

resource "aws_iam_role_policy" "auth_events" {
  count = local.auth_events_on ? 1 : 0

  name   = "cognito-auth-events"
  role   = aws_iam_role.auth_events[0].id
  policy = data.aws_iam_policy_document.auth_events[0].json
}

resource "aws_cloudwatch_log_group" "auth_events" {
  count = local.auth_events_on ? 1 : 0

  name              = "/aws/lambda/${var.name_prefix}-cognito-auth-events"
  retention_in_days = var.log_retention_days
  kms_key_id        = var.logs_kms_key_arn
  tags              = var.tags
}

resource "aws_lambda_function" "auth_events" {
  count = local.auth_events_on ? 1 : 0

  function_name    = "${var.name_prefix}-cognito-auth-events"
  description      = "Posts signed password-reset and lockout events to SchoolOS (ADR-0077)"
  role             = aws_iam_role.auth_events[0].arn
  runtime          = "python3.12"
  architectures    = ["arm64"]
  handler          = "auth_events.handler"
  filename         = data.archive_file.auth_events[0].output_path
  source_code_hash = data.archive_file.auth_events[0].output_base64sha256
  timeout          = 5
  memory_size      = 128

  environment {
    variables = merge(
      {
        SOS_AUTH_EVENTS_URL        = var.auth_events_url
        SOS_AUTH_EVENTS_SECRET_ARN = aws_secretsmanager_secret.auth_events[0].arn
      },
      var.lockout_log_rule == null ? {} : { SOS_LOCKOUT_RULE = var.lockout_log_rule },
    )
  }

  tracing_config {
    mode = "Active"
  }

  logging_config {
    log_format = "Text"
    log_group  = aws_cloudwatch_log_group.auth_events[0].name
  }

  tags = var.tags

  depends_on = [aws_iam_role_policy.auth_events]
}

resource "aws_lambda_permission" "auth_events_cognito" {
  count = local.auth_events_on ? 1 : 0

  statement_id  = "AllowCognito-tenant"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.auth_events[0].function_name
  principal     = "cognito-idp.amazonaws.com"
  source_arn    = aws_cognito_user_pool.this["tenant"].arn
}

# PLUS plan only: exported user auth events -> lockout notices (ADR-0075 decision 6, ADR-0077).
resource "aws_lambda_permission" "auth_events_logs" {
  count = local.auth_events_on && var.lockout_log_group_name != null ? 1 : 0

  statement_id  = "AllowUserAuthEventLogs"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.auth_events[0].function_name
  principal     = "logs.amazonaws.com"
  source_arn    = "arn:${data.aws_partition.current.partition}:logs:${data.aws_region.current.region}:${data.aws_caller_identity.current.account_id}:log-group:${var.lockout_log_group_name}:*"
}

resource "aws_cloudwatch_log_subscription_filter" "auth_events" {
  count = local.auth_events_on && var.lockout_log_group_name != null ? 1 : 0

  name            = "${var.name_prefix}-cognito-lockouts"
  log_group_name  = var.lockout_log_group_name
  filter_pattern  = ""
  destination_arn = aws_lambda_function.auth_events[0].arn

  depends_on = [aws_lambda_permission.auth_events_logs]
}
