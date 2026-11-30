terraform {
  required_version = ">= 1.7.0"

  required_providers {
    google = {
      source  = "hashicorp/google"
      version = "~> 6.0"
    }
  }
}

provider "google" {
  project = var.project_id
  region  = var.region
}

locals {
  name_prefix = "secop-${var.environment}"
  common_labels = {
    project     = "secop-intelligence"
    environment = var.environment
    managed_by  = "terraform"
    governance  = "contract-first-decimal-18-2"
  }
}

# 1. Google Cloud Storage Data Lake (Bronze / Silver / Gold Parquet + Snapshots)
resource "google_storage_bucket" "datalake" {
  name                        = "${var.project_id}-${local.name_prefix}-datalake"
  location                    = var.region
  storage_class               = "STANDARD"
  uniform_bucket_level_access = true
  public_access_prevention    = "enforced"
  force_destroy               = var.environment != "prod"
  labels                      = local.common_labels

  versioning {
    enabled = true
  }

  lifecycle_rule {
    condition {
      age = 180
    }
    action {
      type          = "SetStorageClass"
      storage_class = "NEARLINE"
    }
  }
}

# 2. BigQuery Medallion Datasets (zero-rewrite portability for dbt_project/)
resource "google_bigquery_dataset" "bronze" {
  dataset_id                  = "secop_bronze_${var.environment}"
  friendly_name               = "SECOP Intelligence Bronze (${var.environment})"
  description                 = "Raw SECOP I/II, TVEC, DIVIPOLA, UNSPSC, and PACO snapshots with STRING IDs and NUMERIC(18,2)."
  location                    = var.bigquery_location
  delete_contents_on_destroy  = var.environment != "prod"
  labels                      = local.common_labels
}

resource "google_bigquery_dataset" "silver" {
  dataset_id                  = "secop_silver_${var.environment}"
  friendly_name               = "SECOP Intelligence Silver OCDS (${var.environment})"
  description                 = "Normalized OCDS contracts, DIAN NIT canonicalization, and reference joins."
  location                    = var.bigquery_location
  delete_contents_on_destroy  = var.environment != "prod"
  labels                      = local.common_labels
}

resource "google_bigquery_dataset" "gold" {
  dataset_id                  = "secop_gold_${var.environment}"
  friendly_name               = "SECOP Intelligence Gold Analytics (${var.environment})"
  description                 = "Pre-computed Gold marts, resolved entities, UT memberships, graph edges, and Ley 80/1150 Red Flags."
  location                    = var.bigquery_location
  delete_contents_on_destroy  = var.environment != "prod"
  labels                      = local.common_labels
}

# 3. Artifact Registry for Backend & Frontend container images
resource "google_artifact_registry_repository" "containers" {
  location      = var.region
  repository_id = "${local.name_prefix}-containers"
  description   = "Container registry for SECOP Intelligence backend, pipeline, and frontend."
  format        = "DOCKER"
  labels        = local.common_labels
}

# 4. Least-Privilege Service Accounts (Gate 3 IAM separation)
resource "google_service_account" "pipeline" {
  account_id   = "${local.name_prefix}-pipeline-sa"
  display_name = "SECOP Intelligence Batch DE+DS Pipeline SA"
}

resource "google_service_account" "api" {
  account_id   = "${local.name_prefix}-api-sa"
  display_name = "SECOP Intelligence Read-Only FastAPI SA"
}

resource "google_storage_bucket_iam_member" "pipeline_bucket_rw" {
  bucket = google_storage_bucket.datalake.name
  role   = "roles/storage.objectAdmin"
  member = "serviceAccount:${google_service_account.pipeline.email}"
}

resource "google_storage_bucket_iam_member" "api_bucket_ro" {
  bucket = google_storage_bucket.datalake.name
  role   = "roles/storage.objectViewer"
  member = "serviceAccount:${google_service_account.api.email}"
}

resource "google_bigquery_dataset_iam_member" "api_gold_viewer" {
  dataset_id = google_bigquery_dataset.gold.dataset_id
  role       = "roles/bigquery.dataViewer"
  member     = "serviceAccount:${google_service_account.api.email}"
}

resource "google_bigquery_dataset_iam_member" "pipeline_gold_editor" {
  dataset_id = google_bigquery_dataset.gold.dataset_id
  role       = "roles/bigquery.dataEditor"
  member     = "serviceAccount:${google_service_account.pipeline.email}"
}

# 5. Cloud Run v2 Services (Backend API & Frontend SPA)
resource "google_cloud_run_v2_service" "backend" {
  name     = "${local.name_prefix}-api"
  location = var.region
  ingress  = "INGRESS_TRAFFIC_ALL"
  labels   = local.common_labels

  template {
    service_account = google_service_account.api.email

    scaling {
      min_instance_count = 0
      max_instance_count = var.max_instances
    }

    containers {
      image = var.backend_image

      ports {
        container_port = 8000
      }

      env {
        name  = "SECOP_DATA_DIR"
        value = "/app/data"
      }
      env {
        name  = "SECOP_DB_PATH"
        value = "/app/data/secop.duckdb"
      }
      env {
        name  = "GCP_PROJECT_ID"
        value = var.project_id
      }
      env {
        name  = "BQ_GOLD_DATASET"
        value = google_bigquery_dataset.gold.dataset_id
      }
      env {
        name  = "GCS_DATALAKE_BUCKET"
        value = google_storage_bucket.datalake.name
      }

      resources {
        limits = {
          cpu    = "1"
          memory = "1Gi"
        }
      }

      liveness_probe {
        http_get {
          path = "/health"
        }
      }
    }
  }
}

resource "google_cloud_run_v2_service" "frontend" {
  name     = "${local.name_prefix}-web"
  location = var.region
  ingress  = "INGRESS_TRAFFIC_ALL"
  labels   = local.common_labels

  template {
    scaling {
      min_instance_count = 0
      max_instance_count = var.max_instances
    }

    containers {
      image = var.frontend_image

      ports {
        container_port = 80
      }

      env {
        name  = "BACKEND_URL"
        value = google_cloud_run_v2_service.backend.uri
      }

      resources {
        limits = {
          cpu    = "1"
          memory = "512Mi"
        }
      }
    }
  }
}
