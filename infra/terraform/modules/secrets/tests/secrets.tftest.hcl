# SEC-009: every secret is KMS-encrypted and written write-only (values never in state).

mock_provider "aws" {}

variables {
  name_prefix = "sos/test"
  kms_key_arn = "arn:aws:kms:ap-south-1:111122223333:key/00000000-0000-0000-0000-000000000001"
  db = {
    host = "db.example.internal"
    port = 5432
    name = "schoolos"
  }
  random_secrets = {
    service_token_key = { description = "service token key" }
  }
  operator_secrets = {
    anthropic_api_key = "Anthropic API key"
  }
}

run "db_roles_match_bootstrap_sql" {
  command = plan

  assert {
    condition     = toset([for s in aws_secretsmanager_secret.db : s.tags["db_role"]]) == toset(["sos_app", "sos_auth", "sos_migrator", "sos_platform", "sos_readonly"])
    error_message = "Secrets exist for every login role in infra/db/bootstrap.sql."
  }

  assert {
    condition     = aws_secretsmanager_secret.db["app"].name == "sos/test/db/app"
    error_message = "Secret naming: <prefix>/db/<role>."
  }
}

run "values_never_in_state" {
  command = plan

  assert {
    condition = alltrue(concat(
      [for v in aws_secretsmanager_secret_version.db : v.secret_string == null],
      [for v in aws_secretsmanager_secret_version.generic : v.secret_string == null],
      [for v in aws_secretsmanager_secret_version.operator : v.secret_string == null],
    ))
    error_message = "Secret values must only be written via secret_string_wo."
  }

  assert {
    condition = alltrue(concat(
      [for s in aws_secretsmanager_secret.db : s.kms_key_id == var.kms_key_arn],
      [for s in aws_secretsmanager_secret.generic : s.kms_key_id == var.kms_key_arn],
      [for s in aws_secretsmanager_secret.operator : s.kms_key_id == var.kms_key_arn],
    ))
    error_message = "All secrets encrypted with the CMK."
  }
}

# FR-ACC-052: the sign-in secret outlives a lost region; no other secret is copied.
run "named_secrets_have_a_copy_in_hyderabad" {
  command = apply # the copy's status is only known after it

  variables {
    operator_secrets = {
      anthropic_api_key = "Anthropic API key"
      auth_secret       = "Sign-in secret"
    }
    replica = {
      region      = "ap-south-2"
      kms_key_arn = "arn:aws:kms:ap-south-2:111122223333:key/00000000-0000-0000-0000-000000000002"
      secrets     = ["auth_secret"]
    }
  }

  assert {
    condition = (
      one(aws_secretsmanager_secret.operator["auth_secret"].replica).region == "ap-south-2"
      && one(aws_secretsmanager_secret.operator["auth_secret"].replica).kms_key_id == var.replica.kms_key_arn
    )
    error_message = "A named secret is replicated to the second region under that region's CMK."
  }

  assert {
    condition     = output.replicated == ["auth_secret"]
    error_message = "Only the named secrets are replicated."
  }
}

run "secrets_never_leave_india" {
  command = plan

  variables {
    replica = {
      region      = "us-east-1"
      kms_key_arn = "arn:aws:kms:us-east-1:111122223333:key/00000000-0000-0000-0000-000000000002"
      secrets     = []
    }
  }

  expect_failures = [var.replica]
}
