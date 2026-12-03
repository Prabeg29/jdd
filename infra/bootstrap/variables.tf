variable "region" {
  description = "AWS region for every resource."
  type        = string
  default     = "ap-southeast-2"
}

variable "name" {
  description = "Resource name prefix. Must match var.name in the main stack (infra/), since the deploy role is scoped to resources with this prefix."
  type        = string
  default     = "jdd"
}

variable "github_repo" {
  description = "owner/name of the GitHub repository whose workflows may deploy."
  type        = string
  default     = "Prabeg29/jdd"
}

variable "github_owner_id" {
  description = "Numeric id of the repository owner (api.github.com/repos/<owner>/<name> .owner.id). GitHub puts it in the OIDC sub claim."
  type        = number
  default     = 59678623
}

variable "github_repo_id" {
  description = "Numeric id of the repository (api.github.com/repos/<owner>/<name> .id). GitHub puts it in the OIDC sub claim."
  type        = number
  default     = 1473815701
}

variable "github_environment" {
  description = "The GitHub environment the deploy job runs in."
  type        = string
  default     = "prod"
}
