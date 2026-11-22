import boto3
import pandas as pd
import io
import os

s3 = boto3.client("s3")


def _parse_name_list(value):
    """Turn a comma-separated string (or None/empty) into a list of stripped names."""
    if value is None:
        return []
    return [s.strip() for s in str(value).split(",") if s.strip()]


def _resolve_sheets(available, include, exclude, source_key):
    """include empty -> all sheets in the file. exclude is applied afterwards."""
    if include:
        missing = [s for s in include if s not in available]
        if missing:
            raise ValueError(f"Sheets {missing} not found in {source_key}. Available: {available}")
        sheets = include
    else:
        sheets = list(available)
    return [s for s in sheets if s not in exclude]


def _upload_sheet(excel_file, source_key, sheet_name, dest_bucket, dest_folder):
    df = excel_file.parse(sheet_name)

    csv_buffer = io.StringIO()
    df.to_csv(csv_buffer, index=False, encoding="utf-8")

    excel_base = os.path.splitext(source_key.split("/")[-1])[0]
    dest_folder = dest_folder if dest_folder.endswith("/") else dest_folder + "/"
    sheet_folder = sheet_name.lower().replace(" ", "_")
    dest_key = f"{dest_folder}{sheet_folder}/{excel_base}-{sheet_folder}.csv"

    s3.put_object(
        Bucket=dest_bucket,
        Key=dest_key,
        Body=csv_buffer.getvalue().encode("utf-8"),
        ContentType="text/csv; charset=utf-8",
    )

    return dest_key


def _move_to_processed(source_bucket, source_key):
    filename = source_key.split("/")[-1]
    folder = "/".join(source_key.split("/")[:-1])
    processed_key = f"{folder}/processed/{filename}"
    s3.copy_object(
        Bucket=source_bucket,
        CopySource={"Bucket": source_bucket, "Key": source_key},
        Key=processed_key,
    )
    s3.delete_object(Bucket=source_bucket, Key=source_key)


def _process_file(source_bucket, source_key, include_sheets, exclude_sheets, dest_bucket, dest_folder, move_after_operation):
    response = s3.get_object(Bucket=source_bucket, Key=source_key)
    excel_file = pd.ExcelFile(io.BytesIO(response["Body"].read()))

    sheets = _resolve_sheets(excel_file.sheet_names, include_sheets, exclude_sheets, source_key)

    converted = [_upload_sheet(excel_file, source_key, sheet, dest_bucket, dest_folder) for sheet in sheets]
    if move_after_operation:
        _move_to_processed(source_bucket, source_key)
    return converted


def lambda_handler(event, context):
    source_bucket = event["source_bucket"]
    source_key = event["source_key"]
    # Both optional. include empty/null/missing -> all sheets; exclude is applied after include.
    include_sheets = _parse_name_list(event.get("include_sheet_names"))
    exclude_sheets = _parse_name_list(event.get("exclude_sheet_names"))
    dest_bucket = event["dest_bucket"]
    dest_folder = event["dest_folder"]
    processing_type = event["processing_type"]
    move_after_operation = event.get("move_after_operation", False)

    if processing_type == "single-file":
        converted = _process_file(source_bucket, source_key, include_sheets, exclude_sheets, dest_bucket, dest_folder, move_after_operation)
        return {
            "statusCode": 200,
            "body": f"Converted s3://{source_bucket}/{source_key} → {converted}",
        }

    elif processing_type == "whole-folder":
        prefix = source_key if source_key.endswith("/") else source_key + "/"

        response = s3.list_objects_v2(Bucket=source_bucket, Prefix=prefix, Delimiter="/")
        files = [obj["Key"] for obj in response.get("Contents", []) if not obj["Key"].endswith("/")]

        converted = []
        for file_key in files:
            converted.extend(_process_file(source_bucket, file_key, include_sheets, exclude_sheets, dest_bucket, dest_folder, move_after_operation))

        return {
            "statusCode": 200,
            "body": f"Converted {len(files)} files ({len(converted)} sheets total) from s3://{source_bucket}/{prefix} → {converted}",
        }

    else:
        raise ValueError(f"Unknown processing_type '{processing_type}': must be 'single-file' or 'whole-folder'.")
