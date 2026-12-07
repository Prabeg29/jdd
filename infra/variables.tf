variable "region" {
  description = "AWS region for every resource."
  type        = string
  default     = "ap-southeast-2"
}

variable "name" {
  description = "Resource name prefix. Must match var.name in infra/bootstrap, since the deploy role and the runtime boundary are scoped to resources with this prefix."
  type        = string
  default     = "jdd"
}

variable "image_digest" {
  description = "The image digest (sha256:...) the functions run; the image workflow (.github/workflows/image.yml) prints it in its job summary."
  type        = string

  validation {
    condition     = can(regex("^sha256:[0-9a-f]{64}$", var.image_digest))
    error_message = "image_digest must look like sha256:<64 hex characters>."
  }
}
