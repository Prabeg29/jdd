variable "name" {
  description = "Resource name prefix."
  type        = string
}

variable "region" {
  description = "AWS region, passed to the function as AWS__REGION."
  type        = string
}

variable "image_uri" {
  description = "The image the function runs, pinned by digest."
  type        = string
}

variable "runtime_boundary_arn" {
  description = "Permissions boundary for the execution role."
  type        = string
}

variable "ssm_path" {
  description = "SSM path the settings are loaded from."
  type        = string
}

variable "ssm_path_arn" {
  description = "ARN of ssm_path."
  type        = string
}

variable "bucket" {
  description = "The bucket holding the company list, the screening rules and the profile."
  type        = object({ bucket = string, arn = string })
}

variable "companies_key" {
  description = "S3 key of the company list (inputs.companies_key in config/pipeline.yaml)."
  type        = string
}

variable "screening_key" {
  description = "S3 key of the screening rules (inputs.screening_key in config/pipeline.yaml)."
  type        = string
}

variable "profile_key" {
  description = "S3 key of the candidate profile (inputs.profile_key in config/pipeline.yaml)."
  type        = string
}

variable "ingest_queue" {
  description = "The queue that gets one message per company."
  type        = object({ url = string, arn = string })
}
