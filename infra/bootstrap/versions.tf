terraform {
  required_version = ">= 1.11"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.0"
    }
  }

  # Local state for now (gitignored). It can move to the state bucket (state.tf):
  # docs/aws-terraform-ci-plan.md, step 3.8.
}

provider "aws" {
  region = var.region

  default_tags {
    tags = {
      project = "job-discovery-digest"
      stack   = "bootstrap"
    }
  }
}
