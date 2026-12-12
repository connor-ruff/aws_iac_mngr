resource "aws_lambda_function" "meta_ads_api_to_sf" {
  function_name = "lambda-meta-ads-api-to-sf"
  role          = "arn:aws:iam::${local.account_id}:role/lambda-meta-ads-api-to-sf-role"
  handler       = "lambda_handler.lambda_handler"
  runtime       = "python3.13"
  timeout       = 300 # the async worker invocation needs this; the Snowflake-facing invocation returns immediately
  memory_size   = 512 # pages are held in memory until the whole pull succeeds (all-or-nothing upload)

  filename         = "${path.module}/function_code/meta-ads-api-to-sf/lambda-package.zip"
  source_code_hash = filebase64sha256("${path.module}/function_code/meta-ads-api-to-sf/lambda-package.zip")
}

# The worker invocation is async (InvocationType=Event). A failed pull writes a FAILED manifest to S3 instead,
# so never let Lambda auto-retry (it would just re-hit Meta's rate limits).
resource "aws_lambda_function_event_invoke_config" "meta_ads_api_to_sf" {
  function_name          = aws_lambda_function.meta_ads_api_to_sf.function_name
  maximum_retry_attempts = 0
}
