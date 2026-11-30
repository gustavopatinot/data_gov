output "datalake_bucket_name" {
  description = "GCS data lake bucket storing Bronze/Silver/Gold Parquet files."
  value       = google_storage_bucket.datalake.name
}

output "bigquery_datasets" {
  description = "BigQuery Medallion dataset IDs for dbt cloud portability."
  value = {
    bronze = google_bigquery_dataset.bronze.dataset_id
    silver = google_bigquery_dataset.silver.dataset_id
    gold   = google_bigquery_dataset.gold.dataset_id
  }
}

output "artifact_registry_repository" {
  description = "Artifact Registry Docker repository ID."
  value       = google_artifact_registry_repository.containers.id
}

output "backend_service_url" {
  description = "Cloud Run URL for the SECOP Intelligence FastAPI backend."
  value       = google_cloud_run_v2_service.backend.uri
}

output "frontend_service_url" {
  description = "Cloud Run URL for the SECOP Intelligence web application."
  value       = google_cloud_run_v2_service.frontend.uri
}
