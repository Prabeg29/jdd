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
  description = "Name of the data bucket. The shared settings require it; this function never reads it."
  type        = string
}

variable "timeout" {
  description = "Function timeout in seconds. The queue's visibility timeout is derived from it."
  type        = number
}

variable "ingest_queue_arn" {
  description = "The queue that triggers the function, one message per company."
  type        = string
}
