# Public static website for the Week 16 fantasy "Toilet Bowl" matchup.
# The page calls the public Sleeper API directly from the browser (CORS is open),
# so there is no backend. Source of truth for the site files is the tb_matchup repo;
# copies live in site_content/toilet-bowl/.
# Intentionally public-read — never put anything private in this bucket.
resource "aws_s3_bucket" "toilet_bowl" {
  bucket = "connor-toilet-bowl"
}

resource "aws_s3_bucket_server_side_encryption_configuration" "toilet_bowl" {
  bucket = aws_s3_bucket.toilet_bowl.id
  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = local.encryption_rule.apply_server_side_encryption_by_default.sse_algorithm
    }
    bucket_key_enabled = local.encryption_rule.bucket_key_enabled
  }
}

resource "aws_s3_bucket_public_access_block" "toilet_bowl" {
  bucket                  = aws_s3_bucket.toilet_bowl.id
  block_public_acls       = true
  ignore_public_acls      = true
  block_public_policy     = false
  restrict_public_buckets = false
}

resource "aws_s3_bucket_policy" "toilet_bowl_public_read" {
  bucket = aws_s3_bucket.toilet_bowl.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid       = "PublicReadGetObject"
        Effect    = "Allow"
        Principal = "*"
        Action    = "s3:GetObject"
        Resource  = "${aws_s3_bucket.toilet_bowl.arn}/*"
      }
    ]
  })

  depends_on = [aws_s3_bucket_public_access_block.toilet_bowl]
}

resource "aws_s3_bucket_website_configuration" "toilet_bowl" {
  bucket = aws_s3_bucket.toilet_bowl.id

  index_document {
    suffix = "index.html"
  }
}

resource "aws_s3_object" "toilet_bowl_index" {
  bucket        = aws_s3_bucket.toilet_bowl.id
  key           = "index.html"
  source        = "${path.module}/site_content/toilet-bowl/index.html"
  etag          = filemd5("${path.module}/site_content/toilet-bowl/index.html")
  content_type  = "text/html; charset=utf-8"
  cache_control = "no-cache"
}

resource "aws_s3_object" "toilet_bowl_players" {
  bucket        = aws_s3_bucket.toilet_bowl.id
  key           = "players.json"
  source        = "${path.module}/site_content/toilet-bowl/players.json"
  etag          = filemd5("${path.module}/site_content/toilet-bowl/players.json")
  content_type  = "application/json"
  cache_control = "no-cache"
}

output "toilet_bowl_website_url" {
  value = "http://${aws_s3_bucket_website_configuration.toilet_bowl.website_endpoint}"
}
