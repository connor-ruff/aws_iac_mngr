resource "aws_api_gateway_resource" "meta_ads" {
  rest_api_id = aws_api_gateway_rest_api.snowflake_ext_func.id
  parent_id   = aws_api_gateway_rest_api.snowflake_ext_func.root_resource_id
  path_part   = "lambda-meta-ads-refresh"
}

resource "aws_api_gateway_method" "meta_ads_post" {
  rest_api_id   = aws_api_gateway_rest_api.snowflake_ext_func.id
  resource_id   = aws_api_gateway_resource.meta_ads.id
  http_method   = "POST"
  authorization = "AWS_IAM"
}

resource "aws_api_gateway_integration" "meta_ads_post" {
  rest_api_id             = aws_api_gateway_rest_api.snowflake_ext_func.id
  resource_id             = aws_api_gateway_resource.meta_ads.id
  http_method             = aws_api_gateway_method.meta_ads_post.http_method
  integration_http_method = "POST"
  type                    = "AWS_PROXY"
  uri                     = "arn:aws:apigateway:${local.region}:lambda:path/2015-03-31/functions/arn:aws:lambda:${local.region}:${local.account_id}:function:lambda-meta-ads-api-to-sf/invocations"
  passthrough_behavior    = "WHEN_NO_MATCH"
  content_handling        = "CONVERT_TO_TEXT"
  timeout_milliseconds    = 29000
}

resource "aws_api_gateway_method_response" "meta_ads_post_200" {
  rest_api_id = aws_api_gateway_rest_api.snowflake_ext_func.id
  resource_id = aws_api_gateway_resource.meta_ads.id
  http_method = aws_api_gateway_method.meta_ads_post.http_method
  status_code = "200"

  response_models = {
    "application/json" = "Empty"
  }
}

resource "aws_lambda_permission" "apigw_invoke_meta_ads" {
  statement_id  = "AllowAPIGatewayInvokeMetaAds"
  action        = "lambda:InvokeFunction"
  function_name = "lambda-meta-ads-api-to-sf"
  principal     = "apigateway.amazonaws.com"
  source_arn    = "arn:aws:execute-api:${local.region}:${local.account_id}:${local.api_id}/*/POST/lambda-meta-ads-refresh"
}
