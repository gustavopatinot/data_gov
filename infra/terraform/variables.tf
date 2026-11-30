variable "project_id" {
  description = "Google Cloud Platform project ID."
  type        = string
}

variable "region" {
  description = "Primary GCP region for Cloud Run, GCS, and Artifact Registry."
  type        = string
  default     = "us-central1"
}

variable "bigquery_location" {
  description = "BigQuery dataset location (aligned with GCS region for zero-egress loads)."
  type        = string
  default     = "US"
}

variable "environment" {
  description = "Deployment environment identifier (dev, staging, prod)."
  type        = string
  default     = "dev"

  validation {
    condition     = contains(["dev", "staging", "prod"], var.environment)
    error_message = "environment must be one of: dev, staging, prod."
  }
}

variable "backend_image" {
  description = "Container image URI for the SECOP Intelligence FastAPI backend."
  type        = string
}

variable "frontend_image" {
  description = "Container image URI for the SECOP Intelligence React/Nginx frontend."
  type        = string
}

variable "max_instances" {
  description = "Maximum Cloud Run autoscaling instances."
  type        = number
  default     = 4
}
