resource "aws_iam_role" "lambda_meta_ads_api_to_sf" {
  name = "lambda-meta-ads-api-to-sf-role"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect    = "Allow"
        Principal = { Service = "lambda.amazonaws.com" }
        Action    = "sts:AssumeRole"
      }
    ]
  })
}

resource "aws_iam_policy" "lambda_meta_ads_api_to_sf_execution" {
  name = "lambda-meta-ads-api-to-sf-execution"

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect   = "Allow"
        Action   = "logs:CreateLogGroup"
        Resource = "arn:aws:logs:us-east-2:${local.account_id}:*"
      },
      {
        Effect = "Allow"
        Action = ["logs:CreateLogStream", "logs:PutLogEvents"]
        Resource = [
          "arn:aws:logs:us-east-2:${local.account_id}:log-group:/aws/lambda/lambda-meta-ads-api-to-sf:*"
        ]
      },
      {
        Effect   = "Allow"
        Action   = ["secretsmanager:GetSecretValue"]
        Resource = "arn:aws:secretsmanager:us-east-2:${local.account_id}:secret:meta-jr-author-ads-api-token-BTDODD"
      },
      {
        # the handler re-invokes itself asynchronously to get past API Gateway's 29s limit
        Effect   = "Allow"
        Action   = ["lambda:InvokeFunction"]
        Resource = "arn:aws:lambda:us-east-2:${local.account_id}:function:lambda-meta-ads-api-to-sf"
      },
      {
        Effect   = "Allow"
        Action   = ["s3:PutObject"]
        Resource = "arn:aws:s3:::connors-misc-blob-for-blobs/books/meta/*"
      }
    ]
  })
}

resource "aws_iam_role_policy_attachment" "lambda_meta_ads_api_to_sf_execution" {
  role       = aws_iam_role.lambda_meta_ads_api_to_sf.name
  policy_arn = aws_iam_policy.lambda_meta_ads_api_to_sf_execution.arn
}
