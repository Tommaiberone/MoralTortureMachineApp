# Keyless access for GitHub Actions (TASK-396, ADR-172, approved by the user on
# 2026-12-18). GitHub signs a short-lived token for each job and AWS exchanges it
# for temporary credentials, so no AWS key is stored for these jobs. IAM and STS
# are free.

resource "aws_iam_openid_connect_provider" "github" {
  url            = "https://token.actions.githubusercontent.com"
  client_id_list = ["sts.amazonaws.com"]
}

# Reads the two analytics tables for weekly-growth-snapshot.yml, nothing else.
# Only jobs of this repository running from main can use it: pull requests,
# forks, other branches and jobs tied to a GitHub environment carry a different
# `sub` and are refused.
resource "aws_iam_role" "github_analytics_reader" {
  name                 = "${var.stack_name}-github-analytics-reader"
  description          = "Read-only access to the analytics tables for GitHub Actions"
  max_session_duration = 3600

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Action    = "sts:AssumeRoleWithWebIdentity"
      Principal = { Federated = aws_iam_openid_connect_provider.github.arn }
      Condition = {
        StringEquals = {
          "token.actions.githubusercontent.com:aud" = "sts.amazonaws.com"
          "token.actions.githubusercontent.com:sub" = "repo:Tommaiberone/MoralTortureMachineApp:ref:refs/heads/main"
        }
      }
    }]
  })
}

resource "aws_iam_role_policy" "github_analytics_reader" {
  name = "scan-analytics-tables"
  role = aws_iam_role.github_analytics_reader.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect = "Allow"
      Action = "dynamodb:Scan"
      Resource = [
        aws_dynamodb_table.user_analytics.arn,
        aws_dynamodb_table.product_events.arn,
      ]
    }]
  })
}
