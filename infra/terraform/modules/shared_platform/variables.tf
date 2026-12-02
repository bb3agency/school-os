variable "env" {
  description = "Environment: staging or prod."
  type        = string

  validation {
    condition     = contains(["staging", "prod"], var.env)
    error_message = "env must be staging or prod."
  }
}

variable "release_version" {
  description = "Image tag deployed to every service (CalVer, e.g. 2026.10.1). Deploys = terraform apply with a new value."
  type        = string
}

variable "app_domain" {
  description = "School-facing hostname, e.g. app.schoolos.in (staging: app.staging.schoolos.in)."
  type        = string
}

variable "admin_domain" {
  description = "Platform admin hostname, e.g. admin.schoolos.in."
  type        = string
}

variable "public_domain" {
  description = "Hostname of the parent pages (/p, /d), e.g. my.schoolos.in (SOS_PUBLIC_BASE_URL, web PUBLIC_BASE_URL; ADR-0046). Null = parent pages off."
  type        = string
  default     = null

  validation {
    condition     = var.public_domain == null || try(!contains([var.app_domain, var.admin_domain], var.public_domain) && can(regex("^[a-z0-9.-]+$", var.public_domain)), false)
    error_message = "public_domain is a host name of its own: never the staff or operator host (no staff cookie may reach it)."
  }
}

variable "verify_domain" {
  description = "Hostname of the certificate checks (/v), e.g. verify.schoolos.in (SOS_VERIFY_BASE_URL, web VERIFY_BASE_URL; D29). Null = verification off."
  type        = string
  default     = null

  validation {
    condition     = var.verify_domain == null || try(!contains(compact([var.app_domain, var.admin_domain, var.public_domain]), var.verify_domain) && can(regex("^[a-z0-9.-]+$", var.verify_domain)), false)
    error_message = "verify_domain is a host name of its own, different from app_domain, admin_domain and public_domain (D29)."
  }
}

variable "route53_zone_id" {
  description = "Route 53 hosted zone for all the domains (null = manage DNS elsewhere; see outputs)."
  type        = string
  default     = null
}

variable "cognito_domain_prefix" {
  description = "Globally unique prefix for Cognito hosted domains (\"-schools\" and \"-ops\" are appended)."
  type        = string
}

variable "bff_callback_path" {
  description = "BFF OIDC callback path for school staff (apps/web: /bff/auth/callback)."
  type        = string
  default     = "/bff/auth/callback"
}

variable "platform_callback_path" {
  description = "BFF OIDC callback path for platform operators, on app_domain like every BFF route (apps/web: /bff/auth/platform/callback)."
  type        = string
  default     = "/bff/auth/platform/callback"
}

variable "ses_email_identity_arn" {
  description = "Verified SES identity for Cognito emails (null = Cognito default sender)."
  type        = string
  default     = null
}

variable "from_email_address" {
  description = "From address for Cognito emails when SES is used."
  type        = string
  default     = null
}

# --- Network ---------------------------------------------------------------------------

variable "nat_mode" {
  description = "none | single | per_az. With none, tasks run in public subnets with public IPs and SGs that only admit the ALB (Stage 0 cost option, docs/10 §3)."
  type        = string
  default     = "single"
}

variable "interface_endpoints" {
  description = "Interface VPC endpoints to add when cost-justified."
  type        = list(string)
  default     = []
}

# --- Data tier --------------------------------------------------------------------------

variable "rds_instance_class" {
  description = "RDS instance class."
  type        = string
  default     = "db.t4g.medium"
}

variable "rds_allocated_storage_gb" {
  description = "RDS storage."
  type        = number
  default     = 50
}

variable "rds_max_allocated_storage_gb" {
  description = "RDS storage autoscaling ceiling."
  type        = number
  default     = 200
}

variable "rds_multi_az" {
  description = "RDS Multi-AZ."
  type        = bool
  default     = false
}

variable "rds_deletion_protection" {
  description = "RDS deletion protection."
  type        = bool
  default     = true
}

variable "rds_backup_retention_days" {
  description = "PITR window."
  type        = number
  default     = 14
}

variable "redis_node_type" {
  description = "ElastiCache node type."
  type        = string
  default     = "cache.t4g.micro"
}

variable "redis_num_nodes" {
  description = "ElastiCache nodes (2+ enables failover)."
  type        = number
  default     = 1
}

variable "audit_object_lock_mode" {
  description = "Audit archive Object Lock mode."
  type        = string
  default     = "COMPLIANCE"
}

variable "audit_object_lock_years" {
  description = "Audit archive retention in years."
  type        = number
  default     = 3
}

variable "audit_object_lock_days" {
  description = "Audit archive retention in days (overrides years; staging)."
  type        = number
  default     = null
}

variable "force_destroy_buckets" {
  description = "Allow destroying non-empty files/log buckets (staging only)."
  type        = bool
  default     = false
}

# --- Compute ----------------------------------------------------------------------------

variable "services" {
  description = "Sizing per long-running service."
  type = map(object({
    cpu           = number
    memory        = number
    desired_count = number
    autoscaling = optional(object({
      min_capacity = number
      max_capacity = number
      cpu_target   = optional(number, 60)
    }))
  }))
  default = {
    web    = { cpu = 512, memory = 1024, desired_count = 1 }
    api    = { cpu = 512, memory = 1024, desired_count = 1 }
    worker = { cpu = 1024, memory = 3072, desired_count = 1 }
    beat   = { cpu = 256, memory = 512, desired_count = 1 }
  }

  validation {
    condition     = alltrue([for k in ["web", "api", "worker", "beat"] : contains(keys(var.services), k)])
    error_message = "services must define web, api, worker and beat."
  }

  validation {
    condition     = try(var.services["beat"].desired_count, 1) == 1 && try(var.services["beat"].autoscaling, null) == null
    error_message = "Celery beat must run exactly one instance."
  }
}

variable "worker_queues" {
  description = "Celery queues consumed by the Fargate worker service: every queue of sos_worker.celery_app.QUEUES except pdf, which only the worker-pdf service on the sandbox capacity consumes (ADR-0025). Beat jobs such as audit archiving, billing and the outbox run on maintenance."
  type        = string
  default     = "ingest,embed,ocr,dq,exports,maintenance"

  validation {
    condition     = !contains([for q in split(",", var.worker_queues) : trimspace(q)], "pdf")
    error_message = "The Fargate worker must not consume pdf: Chromium's sandbox cannot run on Fargate (ADR-0025); worker-pdf consumes it."
  }
}

variable "cpu_architecture" {
  description = "CPU architecture of every Fargate task (web, api, worker, beat, migrate, db-bootstrap). X86_64 because CI builds linux/amd64 images only (docker build on x86 runners, no multi-arch manifest); switch to ARM64 only together with arm64 images and a Graviton pdf_worker.instance_type."
  type        = string
  default     = "X86_64"

  validation {
    condition     = contains(["X86_64", "ARM64"], var.cpu_architecture)
    error_message = "cpu_architecture must be X86_64 or ARM64."
  }
}

variable "pdf_worker" {
  description = "The worker-pdf service (queue pdf) and its EC2 capacity whose Docker daemon allows Chromium's sandbox (ADR-0025 option A). Default t3.medium (x86_64): the worker image is linux/amd64 only. A Graviton type (t4g, c7g...) means ARM64 tasks and needs cpu_architecture = ARM64 and arm64 images. concurrency = Celery processes (one Chromium each)."
  type = object({
    instance_type = optional(string, "t3.medium")
    min_instances = optional(number, 1)
    max_instances = optional(number, 2)
    cpu           = optional(number, 1024)
    memory        = optional(number, 1536)
    desired_count = optional(number, 1)
    concurrency   = optional(number, 2)
  })
  default = {}

  validation {
    condition     = var.pdf_worker.max_instances >= 1 && var.pdf_worker.min_instances <= var.pdf_worker.max_instances && var.pdf_worker.concurrency >= 1
    error_message = "pdf_worker: 1 <= max_instances, min_instances <= max_instances, concurrency >= 1."
  }

  validation {
    condition     = (can(regex("^[a-z]+[0-9]+[a-z]*g[a-z]*\\.", var.pdf_worker.instance_type)) ? "ARM64" : "X86_64") == var.cpu_architecture
    error_message = "pdf_worker.instance_type must match cpu_architecture (one worker image for both): x86 types (t3, m6i...) with X86_64, Graviton types (t4g, m7g...) with ARM64."
  }
}

variable "container_user" {
  description = "Non-root UID:GID the application images run as."
  type        = string
  default     = "10001:10001"
}

variable "db_ssl_root_cert_path" {
  description = "Path of the RDS CA bundle inside the api/worker images (sslmode=verify-full)."
  type        = string
  default     = "/etc/ssl/certs/rds-global-bundle.pem"
}

variable "db_bootstrap_sql_path" {
  description = "Path of infra/db/bootstrap.sql inside the api image (used by the db-bootstrap one-off task)."
  type        = string
  default     = "/app/infra/db/bootstrap.sql"
}

variable "migrate_command" {
  description = "Shell command of the one-off migration task (runs as sos_migrator via SOS_MIGRATOR_DATABASE_URL)."
  type        = string
  default     = "alembic -c /app/alembic.ini upgrade head && python -m app.audit.partitions --months-ahead 12"
}

variable "celery_app" {
  description = "Celery application module for worker and beat."
  type        = string
  default     = "sos_worker.celery_app"
}

variable "worker_image_repository" {
  description = "ECR repository (api | worker) whose image runs the worker and beat services. CI publishes the `worker` target of apps/api/Dockerfile (api + headless Chromium for the pdf queue) to the worker repository; `api` only for an environment whose release has no worker image (PDF exports then fail)."
  type        = string
  default     = "worker"

  validation {
    condition     = contains(["api", "worker"], var.worker_image_repository)
    error_message = "worker_image_repository must be api or worker."
  }
}

variable "operator_secrets" {
  description = "Operator-supplied secrets: short name => description. Injected into api/worker as the env names in operator_secret_env."
  type        = map(string)
  default = {
    anthropic_api_key  = "Anthropic API key (organisation key, ZDR org) for the knowledge gateway"
    embeddings_api_key = "Embeddings provider API key"
  }
}

variable "operator_secret_env" {
  description = "Env var name => operator secret short name, injected into api and worker."
  type        = map(string)
  default = {
    SOS_ANTHROPIC_API_KEY  = "anthropic_api_key"
    SOS_EMBEDDINGS_API_KEY = "embeddings_api_key"
  }
}

# --- Feature settings (docs/10 §11.2) ----------------------------------------------------------
# Non-secret SOS_* switches of the api and worker, off until an operator sets them here. Secrets go
# through operator_secrets and operator_secret_env. The names are checked against
# apps/api/app/core/config.py by apps/api/tests/deploy/test_env_contract.py.

variable "app_settings" {
  description = "Non-secret feature settings for the api and worker: SOS_* name => value (docs/10 §11.2)."
  type        = map(string)
  default     = {}

  validation {
    condition = length(setsubtract(keys(var.app_settings), [
      "SOS_AV_SCANNER", "SOS_CLAMAV_HOST", "SOS_CLAMAV_PORT", "SOS_KB_ENABLED", "SOS_KB_CONTEXTUAL_CHUNKS",
      "SOS_KB_RERANK", "SOS_LLM_GCP_PROJECT", "SOS_LLM_GCP_LOCATION", "SOS_LLM_GCP_CREDENTIALS_SOURCE",
      "SOS_LLM_ZDR_CONFIRMED", "SOS_MESSAGING_ENABLED", "SOS_MESSAGING_MANUAL_TOKEN_ALLOWED",
      "SOS_WHATSAPP_RELAY_SERVER_ENABLED", "SOS_META_APP_ID", "SOS_META_EMBEDDED_SIGNUP_CONFIG_ID",
      "SOS_META_GRAPH_API_VERSION", "SOS_RAZORPAY_PARTNER_CLIENT_ID", "SOS_RAZORPAY_OAUTH_REDIRECT_URI",
      "SOS_RAZORPAY_OAUTH_MODE", "SOS_RAZORPAY_MANUAL_KEYS_ALLOWED", "SOS_PLATFORM_PAYMENTS_ENABLED",
      "SOS_PLATFORM_RAZORPAY_KEY_ID", "SOS_HEARTBEAT_ACCEPT_V1_SIGNATURE",
    ])) == 0
    error_message = "app_settings: only the non-secret feature settings listed in modules/shared_platform/variables.tf."
  }

  validation {
    condition     = lookup(var.app_settings, "SOS_AV_SCANNER", "clamav") == "clamav" && contains(keys(var.app_settings), "SOS_AV_SCANNER") == contains(keys(var.app_settings), "SOS_CLAMAV_HOST")
    error_message = "app_settings: SOS_AV_SCANNER = clamav and SOS_CLAMAV_HOST go together (the dev scanner is refused in staging/prod)."
  }
}

variable "anthropic_zdr_confirmed" {
  description = "SOS_ANTHROPIC_ZDR_CONFIRMED: true only once the Anthropic Zero Data Retention agreement and DPA are signed. Without it the api and workers refuse to start while a models.yaml role uses provider anthropic (docs/10 §11)."
  type        = bool
  default     = false
}

# --- Public marketing site (docs/17 §5.6; web task only, not secrets) -----------------------
# Empty (the default) hides the part of the page that needs the value. The web app ignores an
# invalid value too; these validations catch a typo at plan time instead.

variable "public_contact_email" {
  description = "SOS_PUBLIC_CONTACT_EMAIL: the \"Talk to us\" mailto address; empty = hidden."
  type        = string
  default     = ""

  validation {
    condition     = var.public_contact_email == "" || (length(var.public_contact_email) <= 254 && can(regex("^[A-Za-z0-9._%+-]{1,64}@[A-Za-z0-9-]+(\\.[A-Za-z0-9-]+)+$", var.public_contact_email)))
    error_message = "public_contact_email must be a plain address (one @, no spaces, ? or ,), at most 254 characters, or empty."
  }
}

variable "public_company_name" {
  description = "SOS_PUBLIC_COMPANY_NAME: name in the footer and on the About page; empty = hidden."
  type        = string
  default     = ""

  validation {
    condition     = length(trimspace(var.public_company_name)) <= 200
    error_message = "public_company_name must be at most 200 characters."
  }
}

variable "public_company_address" {
  description = "SOS_PUBLIC_COMPANY_ADDRESS: postal address on the About page, lines separated by |; empty = hidden."
  type        = string
  default     = ""

  validation {
    condition     = length(trimspace(var.public_company_address)) <= 200
    error_message = "public_company_address must be at most 200 characters."
  }
}

variable "public_whatsapp_number" {
  description = "SOS_PUBLIC_WHATSAPP_NUMBER: the \"Ask on WhatsApp\" number, e.g. +91 then the number; empty = hidden."
  type        = string
  default     = ""

  validation {
    condition     = var.public_whatsapp_number == "" || can(regex("^\\+?[1-9][0-9]{7,14}$", var.public_whatsapp_number))
    error_message = "public_whatsapp_number must be an international number: optional +, a country code not starting with 0, 8 to 15 digits in all, no spaces or dashes (or empty)."
  }
}

variable "log_level" {
  description = "SOS_LOG_LEVEL."
  type        = string
  default     = "INFO"
}

# --- Billing supplier (GST invoices, FR-PLT-016) ------------------------------------------
# Only the shared tier runs the control plane and issues invoices. The app refuses to start in
# staging/prod with the dev placeholder supplier, so these have no defaults.

variable "billing_supplier_legal_name" {
  description = "Supplier legal name printed on GST invoices (SOS_BILLING_SUPPLIER_LEGAL_NAME)."
  type        = string

  validation {
    condition     = length(trimspace(var.billing_supplier_legal_name)) >= 3 && var.billing_supplier_legal_name != "SchoolOS Synthetic Supplier (dev)"
    error_message = "billing_supplier_legal_name must be the registered legal name, not the dev placeholder."
  }
}

variable "billing_supplier_gstin" {
  description = "Supplier GSTIN (SOS_BILLING_SUPPLIER_GSTIN): 15 characters, starting with the state code."
  type        = string

  validation {
    condition     = can(regex("^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$", var.billing_supplier_gstin))
    error_message = "billing_supplier_gstin must be a valid Indian GSTIN (e.g. 37ABCDE1234F1Z5)."
  }

  validation {
    condition     = var.billing_supplier_gstin != "37AAAAA0000A1Z5"
    error_message = "billing_supplier_gstin is the dev placeholder; the app refuses it in staging/prod."
  }

  validation {
    condition     = substr(var.billing_supplier_gstin, 0, 2) == var.billing_supplier_state_code
    error_message = "The GSTIN's first two digits must equal billing_supplier_state_code."
  }
}

variable "billing_supplier_state_code" {
  description = "Supplier GST state code (SOS_BILLING_SUPPLIER_STATE_CODE); 37 = Andhra Pradesh."
  type        = string
  default     = "37"

  validation {
    condition     = can(regex("^[0-9]{2}$", var.billing_supplier_state_code))
    error_message = "billing_supplier_state_code is two digits, e.g. 37."
  }
}

variable "billing_supplier_address" {
  description = "Supplier registered address printed on invoice PDFs (SOS_BILLING_SUPPLIER_ADDRESS; CGST Rule 46(a)); ';' separates printed lines. No default: staging/prod refuse to render invoices with the app's dev placeholder."
  type        = string

  validation {
    condition     = length(trimspace(var.billing_supplier_address)) >= 10 && length(var.billing_supplier_address) <= 300
    error_message = "billing_supplier_address is the registered postal address (10-300 characters)."
  }

  validation {
    condition     = !startswith(var.billing_supplier_address, "Synthetic supplier address (dev)")
    error_message = "billing_supplier_address is the app's dev placeholder; staging/prod refuse to render invoices with it."
  }
}

variable "platform_invoice_bucket" {
  description = "Optional control-plane bucket for invoice PDFs (SOS_PLATFORM_INVOICE_BUCKET). Null = the files bucket under platform/invoices/ (never a school prefix). A separate bucket must be private, in ap-south-1 and encrypted with the data CMK (the app writes with SOS_S3_KMS_KEY_ID)."
  type        = string
  default     = null

  validation {
    condition     = var.platform_invoice_bucket == null || can(regex("^[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]$", var.platform_invoice_bucket))
    error_message = "platform_invoice_bucket must be an S3 bucket name, or null."
  }
}

variable "email_provider" {
  description = "Staff invitation email (SOS_EMAIL_PROVIDER): off (default) or ses. The fake provider is local/CI only (staging/prod refuse it)."
  type        = string
  default     = "off"

  validation {
    condition     = contains(["off", "ses"], var.email_provider)
    error_message = "email_provider must be off or ses (fake is refused in staging/prod)."
  }
}

variable "email_domain" {
  description = "SES sending domain (Easy DKIM identity, modules/ses_email), e.g. mail.schoolos.in. Null = no SES identity. Needed before email_provider = ses."
  type        = string
  default     = null
}

variable "email_route53_zone_id" {
  description = "Hosted zone of email_domain for the three DKIM CNAMEs (null = publish them by hand from the ses output)."
  type        = string
  default     = null
}

variable "email_from" {
  description = "Sender (SOS_EMAIL_FROM), e.g. \"SchoolOS <no-reply@mail.schoolos.in>\"; its address must be in email_domain."
  type        = string
  default     = null

  validation {
    condition     = var.email_provider == "off" || (var.email_from != null && var.email_domain != null)
    error_message = "email_provider = ses needs email_domain (the SES identity) and email_from."
  }

  validation {
    condition = var.email_from == null || (
      var.email_domain != null
      && can(regex("^([^<>]*<)?[A-Za-z0-9._%+-]+@([a-z0-9.-]+)>?$", var.email_from))
      && try(endswith(lower(regex("@([^>]+)>?$", var.email_from)[0]), var.email_domain), false)
    )
    error_message = "email_from must be an address (optionally 'Name <address>') in email_domain."
  }
}

variable "enable_execute_command" {
  description = "ECS Exec on services (staging only)."
  type        = bool
  default     = false
}

# --- Edge -------------------------------------------------------------------------------

variable "alb_deletion_protection" {
  description = "ALB deletion protection."
  type        = bool
  default     = true
}

variable "waf_rate_limit_per_5min" {
  description = "WAF per-IP rate limit."
  type        = number
  default     = 3000
}

variable "expose_fleet_heartbeat" {
  description = "Route POST /api/v1/fleet/heartbeat from dedicated hosts to the API."
  type        = bool
  default     = true
}

variable "expose_tally_edge" {
  description = "Route the signed Tally edge-agent routes /api/v1/edge/tally/* to the API (ADR-0032, D61; WAF rate-limit-machine in front). The connector stays off per school until its feature flag is on."
  type        = bool
  default     = true
}

variable "expose_webhooks" {
  description = "Route the provider webhooks /api/v1/webhooks/* (Razorpay, Meta, the WhatsApp relay for dedicated schools, SchoolOS billing) to the API (ADR-0047, ADR-0070, ADR-0072; WAF rate-limit-webhook in front). Each route stays 404 until its own switch is on."
  type        = bool
  default     = true
}

# --- Operations -------------------------------------------------------------------------

variable "alarm_emails" {
  description = "Emails that receive alarms."
  type        = list(string)
  default     = []
}

variable "monthly_budget_usd" {
  description = "AWS Budgets monthly limit (null disables)."
  type        = number
  default     = null
}

# --- CI ---------------------------------------------------------------------------------

variable "github_owner" {
  description = "GitHub owner."
  type        = string
  default     = "bb3agency"
}

variable "github_repository" {
  description = "GitHub repository."
  type        = string
  default     = "school-os"
}

variable "github_deploy_environment" {
  description = "GitHub Environment allowed to deploy (staging | production)."
  type        = string
}

variable "github_allow_main_branch" {
  description = "Allow main-branch jobs without an environment to deploy (staging only)."
  type        = bool
  default     = false
}

variable "create_github_oidc_provider" {
  description = "Create the account's GitHub OIDC provider."
  type        = bool
  default     = true
}

variable "existing_github_oidc_provider_arn" {
  description = "Existing provider ARN when not creating one."
  type        = string
  default     = null
}

variable "create_plan_role" {
  description = "Create the PR plan role."
  type        = bool
  default     = true
}

variable "plan_can_read_secrets" {
  description = "Plan role may refresh secret versions (staging only, and only with github_plan_environment; audit W3-04)."
  type        = bool
  default     = false
}

variable "github_plan_environment" {
  description = "GitHub Environment (required reviewers) that gates the plan role. Null = every same-repo pull request and main, without secrets."
  type        = string
  default     = null
}

variable "create_apply_role" {
  description = "Create the environment-gated terraform apply role."
  type        = bool
  default     = false
}

variable "github_apply_environment" {
  description = "GitHub Environment for the apply role."
  type        = string
  default     = "infra"
}

variable "state_bucket_arn" {
  description = "Terraform state bucket ARN (from the bootstrap stack)."
  type        = string
  default     = null
}

variable "state_kms_key_arn" {
  description = "Terraform state CMK ARN (from the bootstrap stack)."
  type        = string
  default     = null
}

variable "tags" {
  description = "Extra tags."
  type        = map(string)
  default     = {}
}
