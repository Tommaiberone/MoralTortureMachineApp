# Keyless deploy access for deploy.yml and tail-logs.yml (TASK-262, ADR-173,
# approved by the user on 2026-12-18). It covers the resources of this project
# only, and it cannot change its own permissions: adding a new AWS service to the
# project needs an account administrator to extend this file's role first.
#
# Deliberately missing, so a bad change fails instead of losing data: deleting a
# DynamoDB table, the user pool, a bucket, the HTTP API or the CloudFront
# distribution, and turning on paid table backups.

locals {
  account_id     = data.aws_caller_identity.current.account_id
  project_prefix = "${var.environment}-${var.stack_name}"
  regional       = "${var.aws_region}:${data.aws_caller_identity.current.account_id}"

  deploy_state_bucket = "arn:aws:s3:::${var.stack_name}-terraform-state"
  frontend_bucket     = "arn:aws:s3:::${local.project_prefix}-frontend"

  # Owned by frontend/terraform, which has its own state.
  frontend_distribution_id   = "E2DTOTV249WKNF"
  frontend_access_control_id = "E4KBKFL3XYC49"

  project_roles = "arn:aws:iam::${local.account_id}:role/${var.stack_name}-*"
  github_roles  = "arn:aws:iam::${local.account_id}:role/${var.stack_name}-github-*"
}

# The most any role used by the project's functions can ever do. Without it the
# deploy role could hand a function the permissions it does not have itself.
resource "aws_iam_policy" "workload_boundary" {
  name        = "${var.stack_name}-workload-boundary"
  description = "Upper limit for the roles used by the functions of this project"

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect = "Allow"
        Action = [
          "dynamodb:BatchGetItem",
          "dynamodb:BatchWriteItem",
          "dynamodb:ConditionCheckItem",
          "dynamodb:DeleteItem",
          "dynamodb:DescribeTable",
          "dynamodb:GetItem",
          "dynamodb:PutItem",
          "dynamodb:Query",
          "dynamodb:Scan",
          "dynamodb:TransactWriteItems",
          "dynamodb:UpdateItem",
        ]
        Resource = "arn:aws:dynamodb:${local.regional}:table/${local.project_prefix}-*"
      },
      {
        Effect   = "Allow"
        Action   = ["ssm:GetParameter", "ssm:GetParameters"]
        Resource = "arn:aws:ssm:${local.regional}:parameter/${var.environment}/${var.stack_name}/*"
      },
      {
        Effect = "Allow"
        Action = [
          "cognito-idp:AdminDeleteUser",
          "cognito-idp:AdminGetUser",
          "cognito-idp:ListUsers",
        ]
        Resource = aws_cognito_user_pool.users.arn
      },
      {
        Effect   = "Allow"
        Action   = "sns:Publish"
        Resource = aws_sns_topic.ops_alerts.arn
      },
      {
        Effect   = "Allow"
        Action   = ["s3:DeleteObject", "s3:PutObject"]
        Resource = "${local.frontend_bucket}/og/*"
      },
      {
        Effect = "Allow"
        Action = [
          "logs:CreateLogGroup",
          "logs:CreateLogStream",
          "logs:PutLogEvents",
        ]
        Resource = "arn:aws:logs:${local.regional}:log-group:/aws/lambda/${var.stack_name}-*"
      },
      {
        Effect   = "Allow"
        Action   = "lambda:InvokeFunction"
        Resource = "arn:aws:lambda:${local.regional}:function:${var.stack_name}-*"
      },
    ]
  })
}

# `sub` limits the role to this repository's `prod` environment and `ref` to the
# main branch: pull requests, forks and other branches (the weekly routine's
# included) are refused.
resource "aws_iam_role" "github_deploy" {
  name                 = "${var.stack_name}-github-deploy"
  description          = "Deploys this project from GitHub Actions without stored keys"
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
          "token.actions.githubusercontent.com:sub" = "repo:Tommaiberone/MoralTortureMachineApp:environment:prod"
          "token.actions.githubusercontent.com:ref" = "refs/heads/main"
        }
      }
    }]
  })
}

resource "aws_iam_role_policy" "github_deploy_access" {
  name = "terraform-state-and-identity"
  role = aws_iam_role.github_deploy.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid      = "StateList"
        Effect   = "Allow"
        Action   = "s3:ListBucket"
        Resource = local.deploy_state_bucket
      },
      {
        Sid    = "StateRead"
        Effect = "Allow"
        Action = "s3:GetObject"
        Resource = [
          "${local.deploy_state_bucket}/terraform.tfstate",
          "${local.deploy_state_bucket}/frontend/terraform.tfstate",
          "${local.deploy_state_bucket}/env:/${var.environment}/*",
        ]
      },
      {
        Sid      = "StateWrite"
        Effect   = "Allow"
        Action   = "s3:PutObject"
        Resource = "${local.deploy_state_bucket}/env:/${var.environment}/*"
      },
      {
        Sid    = "StateLock"
        Effect = "Allow"
        Action = [
          "dynamodb:DeleteItem",
          "dynamodb:DescribeTable",
          "dynamodb:GetItem",
          "dynamodb:PutItem",
        ]
        Resource = [
          "arn:aws:dynamodb:${local.regional}:table/${var.stack_name}-terraform-locks",
          "arn:aws:dynamodb:${local.regional}:table/terraform-lock",
        ]
        Condition = {
          "ForAllValues:StringLike" = {
            "dynamodb:LeadingKeys" = "${var.stack_name}-terraform-state/*"
          }
        }
      },
      {
        Sid    = "IdentityRead"
        Effect = "Allow"
        Action = [
          "iam:GetOpenIDConnectProvider",
          "iam:GetPolicy",
          "iam:GetPolicyVersion",
          "iam:GetRole",
          "iam:GetRolePolicy",
          "iam:ListAttachedRolePolicies",
          "iam:ListInstanceProfilesForRole",
          "iam:ListPolicyVersions",
          "iam:ListRolePolicies",
        ]
        Resource = [
          local.project_roles,
          aws_iam_policy.workload_boundary.arn,
          aws_iam_openid_connect_provider.github.arn,
        ]
      },
      {
        Sid    = "WorkloadRolesInsideBoundary"
        Effect = "Allow"
        Action = [
          "iam:AttachRolePolicy",
          "iam:CreateRole",
          "iam:DeleteRolePolicy",
          "iam:DetachRolePolicy",
          "iam:PutRolePermissionsBoundary",
          "iam:PutRolePolicy",
        ]
        Resource = local.project_roles
        Condition = {
          StringEquals = { "iam:PermissionsBoundary" = aws_iam_policy.workload_boundary.arn }
        }
      },
      {
        Sid    = "WorkloadRolesUpkeep"
        Effect = "Allow"
        Action = [
          "iam:DeleteRole",
          "iam:TagRole",
          "iam:UntagRole",
          "iam:UpdateAssumeRolePolicy",
          "iam:UpdateRole",
          "iam:UpdateRoleDescription",
        ]
        Resource = local.project_roles
      },
      {
        Sid      = "PassWorkloadRoles"
        Effect   = "Allow"
        Action   = "iam:PassRole"
        Resource = local.project_roles
        Condition = {
          StringEquals = {
            "iam:PassedToService" = ["lambda.amazonaws.com", "scheduler.amazonaws.com"]
          }
        }
      },
      {
        Sid    = "NeverTheGitHubRoles"
        Effect = "Deny"
        Action = [
          "iam:Attach*",
          "iam:Create*",
          "iam:Delete*",
          "iam:Detach*",
          "iam:PassRole",
          "iam:Put*",
          "iam:Tag*",
          "iam:Untag*",
          "iam:Update*",
        ]
        Resource = local.github_roles
      },
    ]
  })
}

resource "aws_iam_role_policy" "github_deploy_backend" {
  name = "backend-resources"
  role = aws_iam_role.github_deploy.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        # These read-only calls do not support a narrower resource.
        Sid    = "AccountWideReads"
        Effect = "Allow"
        Action = [
          "cloudwatch:DescribeAlarms",
          "cognito-idp:DescribeUserPoolDomain",
          "logs:DescribeLogGroups",
          "sns:GetSubscriptionAttributes",
          "ssm:DescribeParameters",
        ]
        Resource = "*"
      },
      {
        Sid    = "Parameters"
        Effect = "Allow"
        Action = [
          "ssm:AddTagsToResource",
          "ssm:GetParameter",
          "ssm:GetParameters",
          "ssm:ListTagsForResource",
          "ssm:PutParameter",
          "ssm:RemoveTagsFromResource",
        ]
        Resource = "arn:aws:ssm:${local.regional}:parameter/${var.environment}/${var.stack_name}/*"
      },
      {
        Sid    = "Tables"
        Effect = "Allow"
        Action = [
          "dynamodb:CreateTable",
          "dynamodb:Describe*",
          "dynamodb:ListTagsOfResource",
          "dynamodb:TagResource",
          "dynamodb:UntagResource",
          "dynamodb:UpdateTable",
          "dynamodb:UpdateTimeToLive",
        ]
        Resource = "arn:aws:dynamodb:${local.regional}:table/${local.project_prefix}-*"
      },
      {
        # The optional "populate" job and the daily-votes diagnostic. No other
        # table's content is readable with this role.
        Sid    = "DilemmasAndDailyVotesContent"
        Effect = "Allow"
        Action = [
          "dynamodb:BatchWriteItem",
          "dynamodb:CreateBackup",
          "dynamodb:DeleteItem",
          "dynamodb:GetItem",
          "dynamodb:PutItem",
          "dynamodb:Query",
          "dynamodb:Scan",
          "dynamodb:UpdateItem",
        ]
        Resource = [
          aws_dynamodb_table.dilemmas.arn,
          aws_dynamodb_table.daily_moral_crime_votes.arn,
        ]
      },
      {
        # Concurrency: a deploy must be able to undo the account's cost kill
        # switch, which sets it to 0 (doc-1).
        Sid    = "Functions"
        Effect = "Allow"
        Action = [
          "lambda:AddPermission",
          "lambda:CreateFunction",
          "lambda:DeleteFunction",
          "lambda:DeleteFunctionConcurrency",
          "lambda:Get*",
          "lambda:List*",
          "lambda:PutFunctionConcurrency",
          "lambda:RemovePermission",
          "lambda:TagResource",
          "lambda:UntagResource",
          "lambda:UpdateFunctionCode",
          "lambda:UpdateFunctionConfiguration",
        ]
        Resource = "arn:aws:lambda:${local.regional}:function:${var.stack_name}-*"
      },
      {
        Sid    = "Api"
        Effect = "Allow"
        Action = ["apigateway:GET", "apigateway:PATCH", "apigateway:POST"]
        Resource = [
          "arn:aws:apigateway:${var.aws_region}::/apis/${aws_apigatewayv2_api.api.id}",
          "arn:aws:apigateway:${var.aws_region}::/apis/${aws_apigatewayv2_api.api.id}/*",
        ]
      },
      {
        Sid    = "Logs"
        Effect = "Allow"
        Action = [
          "logs:CreateLogGroup",
          "logs:DeleteLogGroup",
          "logs:DescribeLogStreams",
          "logs:FilterLogEvents",
          "logs:GetLogEvents",
          "logs:ListTagsForResource",
          "logs:PutRetentionPolicy",
          "logs:TagResource",
          "logs:UntagResource",
        ]
        Resource = [
          "arn:aws:logs:${local.regional}:log-group:/aws/lambda/${var.stack_name}-*",
          "arn:aws:logs:${local.regional}:log-group:/aws/apigateway/${var.stack_name}-*",
        ]
      },
      {
        Sid    = "Alarms"
        Effect = "Allow"
        Action = [
          "cloudwatch:DeleteAlarms",
          "cloudwatch:ListTagsForResource",
          "cloudwatch:PutMetricAlarm",
          "cloudwatch:TagResource",
          "cloudwatch:UntagResource",
        ]
        Resource = "arn:aws:cloudwatch:${local.regional}:alarm:${local.project_prefix}-*"
      },
      {
        Sid    = "AlertTopic"
        Effect = "Allow"
        Action = [
          "sns:GetTopicAttributes",
          "sns:ListSubscriptionsByTopic",
          "sns:ListTagsForResource",
          "sns:SetTopicAttributes",
          "sns:Subscribe",
          "sns:TagResource",
          "sns:UntagResource",
        ]
        Resource = aws_sns_topic.ops_alerts.arn
      },
      {
        # Settings only: nothing here lists, reads or deletes a player's account.
        Sid    = "LoginSettings"
        Effect = "Allow"
        Action = [
          "cognito-idp:CreateManagedLoginBranding",
          "cognito-idp:DescribeIdentityProvider",
          "cognito-idp:DescribeManagedLoginBranding",
          "cognito-idp:DescribeManagedLoginBrandingByClient",
          "cognito-idp:DescribeUserPool",
          "cognito-idp:DescribeUserPoolClient",
          "cognito-idp:GetGroup",
          "cognito-idp:GetUserPoolMfaConfig",
          "cognito-idp:ListTagsForResource",
          "cognito-idp:ListUserPoolClients",
          "cognito-idp:SetUserPoolMfaConfig",
          "cognito-idp:TagResource",
          "cognito-idp:UntagResource",
          "cognito-idp:UpdateGroup",
          "cognito-idp:UpdateIdentityProvider",
          "cognito-idp:UpdateManagedLoginBranding",
          "cognito-idp:UpdateUserPool",
          "cognito-idp:UpdateUserPoolClient",
          "cognito-idp:UpdateUserPoolDomain",
        ]
        Resource = aws_cognito_user_pool.users.arn
      },
      {
        Sid    = "Timers"
        Effect = "Allow"
        Action = [
          "events:DeleteRule",
          "events:DescribeRule",
          "events:DisableRule",
          "events:EnableRule",
          "events:ListTagsForResource",
          "events:ListTargetsByRule",
          "events:PutRule",
          "events:PutTargets",
          "events:RemoveTargets",
          "events:TagResource",
          "events:UntagResource",
          "scheduler:CreateSchedule",
          "scheduler:DeleteSchedule",
          "scheduler:GetSchedule",
          "scheduler:UpdateSchedule",
        ]
        Resource = [
          "arn:aws:events:${local.regional}:rule/${var.stack_name}-*",
          "arn:aws:scheduler:${local.regional}:schedule/default/${var.stack_name}-*",
        ]
      },
    ]
  })
}

resource "aws_iam_role_policy" "github_deploy_frontend" {
  name = "frontend-resources"
  role = aws_iam_role.github_deploy.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid    = "SiteBucket"
        Effect = "Allow"
        Action = [
          "s3:Get*",
          "s3:List*",
          "s3:PutBucketPolicy",
          "s3:PutBucketPublicAccessBlock",
          "s3:PutBucketTagging",
          "s3:PutBucketWebsite",
          "s3:PutLifecycleConfiguration",
        ]
        Resource = local.frontend_bucket
      },
      {
        Sid      = "SiteFiles"
        Effect   = "Allow"
        Action   = ["s3:DeleteObject", "s3:GetObject", "s3:PutObject"]
        Resource = "${local.frontend_bucket}/*"
      },
      {
        Sid    = "SiteDelivery"
        Effect = "Allow"
        Action = [
          "cloudfront:CreateFunction",
          "cloudfront:CreateInvalidation",
          "cloudfront:DeleteFunction",
          "cloudfront:DescribeFunction",
          "cloudfront:GetDistribution",
          "cloudfront:GetDistributionConfig",
          "cloudfront:GetFunction",
          "cloudfront:GetInvalidation",
          "cloudfront:GetOriginAccessControl",
          "cloudfront:GetOriginAccessControlConfig",
          "cloudfront:ListTagsForResource",
          "cloudfront:PublishFunction",
          "cloudfront:TagResource",
          "cloudfront:UntagResource",
          "cloudfront:UpdateDistribution",
          "cloudfront:UpdateFunction",
          "cloudfront:UpdateOriginAccessControl",
        ]
        Resource = [
          "arn:aws:cloudfront::${local.account_id}:distribution/${local.frontend_distribution_id}",
          "arn:aws:cloudfront::${local.account_id}:origin-access-control/${local.frontend_access_control_id}",
          "arn:aws:cloudfront::${local.account_id}:function/${local.project_prefix}-*",
        ]
      },
      {
        # CloudFront certificates live in us-east-1 and renew on their own.
        Sid      = "SiteCertificateRead"
        Effect   = "Allow"
        Action   = ["acm:DescribeCertificate", "acm:ListTagsForCertificate"]
        Resource = "arn:aws:acm:us-east-1:${local.account_id}:certificate/*"
      },
    ]
  })
}
