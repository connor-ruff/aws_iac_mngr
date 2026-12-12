# API Gateway Module

This module manages the REST API used by Snowflake external functions to invoke Lambda functions.

## Overview

Snowflake external functions work by calling an HTTP endpoint (API Gateway) which in turn invokes a Lambda. The `sf-external-function-role` IAM role (managed in the `iam/` module) is the trust bridge: Snowflake assumes that role, then uses it to call this API.

## Resources

**API:** `snowflake-ext-func-trigger` (id: `1dmrv6cveg`)
- Regional endpoint
- Resource policy restricts access to `sf-external-function-role` assumed by Snowflake

**Routes (all POST, AWS_IAM auth, Lambda proxy integration):**

| Path | Lambda target |
|---|---|
| `POST /lambda-ebird-general-refresher` | `lambda-ebird-general-refresher` |
| `POST /lambda-zeta-ball-refresh` | `lambda-zeta-ball-api-to-sf` |
| `POST /lambda-zeta-ball-walter-refresh` | `lambda-zeta-ball-walter-api-to-sf` |
| `POST /lambda-meta-ads-refresh` | `lambda-meta-ads-api-to-sf` |

**Stage:** `prod`

**Lambda permissions:** One `aws_lambda_permission` per route grants API Gateway the right to invoke each Lambda. These are the resource-based policy statements on the Lambda side.

## File structure

| File | Contents |
|---|---|
| `main.tf` | S3 backend, AWS provider, and shared `locals` |
| `rest_api.tf` | `aws_api_gateway_rest_api` + import |
| `route_ebird.tf` | ebird resource, method, integration, method response, Lambda permission + imports |
| `route_zeta_ball.tf` | zeta ball resource, method, integration, method response, Lambda permission + imports |
| `route_zeta_ball_walter.tf` | Walter API route: resource, method, integration, method response, Lambda permission (new, no imports) |
| `route_meta_ads.tf` | Meta Ads API route: resource, method, integration, method response, Lambda permission (new, no imports) |
| `deployment.tf` | `aws_api_gateway_deployment` + `aws_api_gateway_stage` + imports |
| `api_gateway.md` | This file |
