{% macro normalize_nit(column_name) -%}
  {#-
    Portable Colombian NIT normalization across DuckDB, BigQuery, and Snowflake:
    1. Cast to string/VARCHAR and trim whitespace.
    2. Strip the verification digit suffix after '-' (e.g., '900.412.881-5' -> '900.412.881').
    3. Remove all non-digit characters (dots, spaces, punctuation).
    4. Strip leading zeros ONLY if the resulting digit string has length > 9
       (e.g., '00900412881' -> '900412881'), preserving shorter valid IDs intact.
  -#}
  {%- if target.type == 'bigquery' -%}
    CASE
      WHEN LENGTH(REGEXP_REPLACE(SPLIT(TRIM(CAST({{ column_name }} AS STRING)), '-')[OFFSET(0)], r'[^0-9]', '')) > 9
      THEN COALESCE(
        NULLIF(LTRIM(REGEXP_REPLACE(SPLIT(TRIM(CAST({{ column_name }} AS STRING)), '-')[OFFSET(0)], r'[^0-9]', ''), '0'), ''),
        '0'
      )
      ELSE REGEXP_REPLACE(SPLIT(TRIM(CAST({{ column_name }} AS STRING)), '-')[OFFSET(0)], r'[^0-9]', '')
    END
  {%- elif target.type == 'snowflake' -%}
    CASE
      WHEN LENGTH(REGEXP_REPLACE(SPLIT_PART(TRIM(CAST({{ column_name }} AS VARCHAR)), '-', 1), '[^0-9]', '')) > 9
      THEN COALESCE(
        NULLIF(LTRIM(REGEXP_REPLACE(SPLIT_PART(TRIM(CAST({{ column_name }} AS VARCHAR)), '-', 1), '[^0-9]', ''), '0'), ''),
        '0'
      )
      ELSE REGEXP_REPLACE(SPLIT_PART(TRIM(CAST({{ column_name }} AS VARCHAR)), '-', 1), '[^0-9]', '')
    END
  {%- else -%}
    CAST(
      CASE
        WHEN LENGTH(REGEXP_REPLACE(SPLIT_PART(TRIM(CAST({{ column_name }} AS VARCHAR)), '-', 1), '[^0-9]', '', 'g')) > 9
        THEN COALESCE(
          NULLIF(LTRIM(REGEXP_REPLACE(SPLIT_PART(TRIM(CAST({{ column_name }} AS VARCHAR)), '-', 1), '[^0-9]', '', 'g'), '0'), ''),
          '0'
        )
        ELSE REGEXP_REPLACE(SPLIT_PART(TRIM(CAST({{ column_name }} AS VARCHAR)), '-', 1), '[^0-9]', '', 'g')
      END
      AS VARCHAR
    )
  {%- endif -%}
{%- endmacro %}
