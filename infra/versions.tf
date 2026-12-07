terraform {
  required_version = ">= 1.11"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.0"
    }
  }

  # The bucket is created by infra/bootstrap. Its name holds the account id, so it is passed
  # at init: terraform init -backend-config="bucket=<name>-tfstate-<account id>"
  backend "s3" {
    key          = "jdd/terraform.tfstate" # the deploy role is scoped to this key
    region       = "ap-southeast-2"
    encrypt      = true
    use_lockfile = true
  }
}

provider "aws" {
  region = var.region

  default_tags {
    tags = {
      project = "job-discovery-digest"
      stack   = "main"
    }
  }
}
