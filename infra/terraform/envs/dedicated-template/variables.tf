variable "aws_region" {
  description = "Host region (guarded to ap-south-1)."
  type        = string
  default     = "ap-south-1"

  validation {
    condition     = var.aws_region == "ap-south-1"
    error_message = "Dedicated hosts run in ap-south-1 (NFR-PRV-001)."
  }
}

variable "backup_region" {
  description = "Backup region (guarded to ap-south-2)."
  type        = string
  default     = "ap-south-2"

  validation {
    condition     = var.backup_region == "ap-south-2"
    error_message = "Backups go to ap-south-2 (NFR-PRV-001)."
  }
}

variable "aws_account_id" {
  description = "AWS account that hosts dedicated schools (normally the prod account)."
  type        = string

  validation {
    condition     = can(regex("^[0-9]{12}$", var.aws_account_id))
    error_message = "aws_account_id must be 12 digits."
  }
}

variable "owner" {
  description = "Mandatory tag: owner."
  type        = string
}

variable "cost_center" {
  description = "Mandatory tag: cost centre (e.g. the school's billing account)."
  type        = string
}

variable "school_code" {
  description = "Short stable school identifier (matches the control-plane deployment record)."
  type        = string

  validation {
    condition     = can(regex("^[a-z0-9][a-z0-9-]{1,30}[a-z0-9]$", var.school_code))
    error_message = "school_code: 3-32 lowercase letters, digits or hyphens."
  }
}

variable "deployment_id" {
  description = "Deployment UUID from the platform panel (Provision school -> Dedicated)."
  type        = string
}

variable "tenant_id" {
  description = "Tenant UUID from the platform panel (Provision school -> Dedicated). The host creates its school with this ID (SOS_DEDICATED_TENANT_ID)."
  type        = string
}

variable "domain" {
  description = "Platform hostname for this school, e.g. svhs-guntur.schoolos.in."
  type        = string
}

variable "custom_domain" {
  description = "Optional school-owned hostname (e.g. office.svhs.edu.in); the school creates an A record to the Elastic IP."
  type        = string
  default     = ""
}

variable "parent_host" {
  description = "Optional host name of the school's parent link pages (ADR-0072), e.g. parents.svhs-guntur.schoolos.in (under the platform zone: set parent_host_in_zone) or parents.svhs.edu.in (the school creates the A record). Empty = no parent pages."
  type        = string
  default     = ""
}

variable "parent_host_in_zone" {
  description = "parent_host is a name under route53_zone_id: Terraform creates its A record."
  type        = bool
  default     = false
}

variable "acme_email" {
  description = "ACME (Let's Encrypt) contact email."
  type        = string
}

variable "instance_type" {
  description = "EC2 instance type. x86_64 (t3.medium) because release images are linux/amd64 only; Graviton only once CI publishes arm64 images."
  type        = string
  default     = "t3.medium"
}

variable "data_volume_gb" {
  description = "Data volume size."
  type        = number
  default     = 100
}

variable "vpc_cidr" {
  description = "Per-school VPC CIDR (schools are isolated, so overlapping ranges are fine)."
  type        = string
  default     = "10.40.0.0/16"
}

variable "release_version" {
  description = "Initial release (image tag)."
  type        = string
}

variable "bundle_sha256" {
  description = "SHA-256 of the release bundle (from the CI release notes)."
  type        = string
  default     = ""
}

variable "artifacts_bucket" {
  description = "Artifacts bucket of the shared prod stack (terraform output buckets.artifacts)."
  type        = string
}

variable "artifacts_kms_key_arn" {
  description = "KMS key of the artifacts bucket (shared prod stack output kms_key_arns.artifacts; its own key since audit 2026-10-05, never the data key)."
  type        = string
}

variable "ecr_account_id" {
  description = "Account that owns the ECR repositories (defaults to aws_account_id)."
  type        = string
  default     = null
}

variable "control_plane_url" {
  description = "Control-plane URL for heartbeats, e.g. https://app.schoolos.in."
  type        = string
}

variable "security_alarm_topic_arn" {
  description = "The prod stack's alarm topic (prod output alarm_topic_arn): receives this host's security alarms (audit 2026-10-05)."
  type        = string
}

variable "operator_user_pool_id" {
  description = "Break-glass support sign-in (ADR-0023): the prod OPERATOR pool ID (prod output oidc.platform_user_pool_id). Creates this host's own support app client there. Null = off (approved break-glass access cannot be used on this host)."
  type        = string
  default     = null

  validation {
    condition     = var.operator_user_pool_id == null || can(regex("^ap-south-1_[A-Za-z0-9]+$", var.operator_user_pool_id))
    error_message = "operator_user_pool_id is a Cognito pool ID in ap-south-1 (ap-south-1_XXXX), or null."
  }
}

variable "route53_zone_id" {
  description = "Hosted zone of the platform domain (null = create the A record manually)."
  type        = string
  default     = null
}

variable "imds_hop_limit" {
  description = "IMDSv2 hop limit of the host: 1 (default, audit W3-06). 2 only for the apply before upgrading a host from a release older than the per-container credentials (deploy/dedicated/README.md: Upgrading)."
  type        = number
  default     = 1
}

variable "walg_enabled" {
  description = "Continuous WAL archiving (RPO <= 15 min)."
  type        = bool
  default     = false
}

variable "backup_object_lock_days" {
  description = "GOVERNANCE-mode Object Lock on backups (ransomware protection); 0 disables."
  type        = number
  default     = 30
}

variable "daily_backup_retention_days" {
  description = "Retention of nightly pg_dump files (daily/ prefix). WAL-G base backups and WAL (wal-g/) are pruned by WAL-G itself (retain 14 full)."
  type        = number
  default     = 35
}

variable "monthly_backup_retention_days" {
  description = "Retention of the first-of-month dump (monthly/ prefix)."
  type        = number
  default     = 400
}

variable "termination_protection" {
  description = "EC2 termination protection (disable only for decommissioning)."
  type        = bool
  default     = true
}

variable "files_replica_retention_days" {
  description = "Object Lock (GOVERNANCE) retention of the files bucket's locked copy in ap-south-2, in days (audit W3-06; >= the 90-day recovery window)."
  type        = number
  default     = 90
}
