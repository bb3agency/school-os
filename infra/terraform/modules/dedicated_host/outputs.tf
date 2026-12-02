output "instance_id" {
  description = "EC2 instance ID (connect with: aws ssm start-session --target <id>)."
  value       = aws_instance.host.id
}

output "public_ip" {
  description = "Elastic IP. Point public_host (and the school's custom domain, if any) here with an A record."
  value       = aws_eip.host.public_ip
}

output "files_bucket" {
  description = "Per-school files bucket."
  value       = module.files.id
}

output "files_browser_origin" {
  description = "Origin of presigned upload/preview URLs. deploy/dedicated/compose.yaml derives the web container's FILES_ORIGIN from SOS_S3_BUCKET_FILES and AWS_REGION to the same value."
  value       = module.files.browser_origin
}

output "files_cors_rules" {
  description = "Rendered CORS rules of the files bucket (presigned POST from the school's app origins)."
  value       = module.files.cors_rules
}

output "audit_bucket" {
  description = "Per-school audit archive bucket (Object Lock COMPLIANCE)."
  value       = module.audit_archive.id
}

output "generated_secret_arn" {
  description = "ARN of the generated-credentials secret (value never output)."
  value       = aws_secretsmanager_secret.generated.arn
}

output "operator_secret_arn" {
  description = "ARN of the operator-supplied secret; set real values with put-secret-value."
  value       = aws_secretsmanager_secret.operator.arn
}

output "auth_secret_arn" {
  description = "ARN of the sign-in secret (ADR-0080): set it with put-secret-value and the file python -m app.identity.make_keys dedicated writes."
  value       = aws_secretsmanager_secret.auth.arn
}

output "audit_signing_key_arn" {
  description = "Asymmetric KMS key that signs this school's audit archives (SOS_AUDIT_SIGNING_KEY_ARN)."
  value       = module.audit_signing_key.key_arns["audit-signing"]
}

output "instance_role_arn" {
  description = "Instance role (grant cross-account ECR pull to this ARN if images live in another account)."
  value       = aws_iam_role.host.arn
}

output "app_role_arns" {
  description = "Per-container roles (audit W3-06): api (no tag/delete on files) and worker. scripts/app-credentials.sh assumes them as sos-ded-<school_code>-<api|worker>."
  value       = { for k, r in aws_iam_role.app : k => r.arn }
}

output "log_group_name" {
  description = "Host CloudWatch log group (containers + backup/upgrade scripts)."
  value       = aws_cloudwatch_log_group.host.name
}

output "data_volume_id" {
  description = "Data EBS volume ID."
  value       = aws_ebs_volume.data.id
}

output "ssm_session_command" {
  description = "Shell access without SSH."
  value       = "aws ssm start-session --region ${data.aws_region.current.region} --target ${aws_instance.host.id}"
}

output "posture" {
  description = "Security posture summary (asserted by tests)."
  value = {
    imdsv2_required      = one(aws_instance.host.metadata_options).http_tokens == "required"
    imds_hop_limit       = one(aws_instance.host.metadata_options).http_put_response_hop_limit
    root_encrypted       = one(aws_instance.host.root_block_device).encrypted
    data_encrypted       = aws_ebs_volume.data.encrypted
    public_ip_on_launch  = aws_instance.host.associate_public_ip_address
    tier_tag             = aws_instance.host.tags["schoolos:tier"]
    deployment_id_tag    = aws_instance.host.tags["schoolos:deployment-id"]
    log_retention_days   = aws_cloudwatch_log_group.host.retention_in_days
    files_bucket_sse     = module.files.sse_algorithm
    files_bucket_private = module.files.public_access_block
    audit_lock_mode      = module.audit_archive.object_lock_mode
    audit_signing_key    = module.audit_signing_key.key_properties["audit-signing"]
  }
}
