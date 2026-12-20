# Deploying Multi-Format Validator to AWS Cloud (Optional Post-Hackathon Guide)

The repository root `template.yaml` targets local execution with **AWS SAM CLI + Docker + OpenSearch 2.x** (no cloud account required). When you have an active AWS account, use `deploy/Dockerfile.lambda` to ship pre-warmed container-image Lambdas with zero cold-start model downloads.

## Architecture Mapping (Local -> AWS Cloud)
| Local Component | AWS Managed Equivalent |
| --- | --- |
| AWS SAM Local (`:3000`) | **AWS Lambda (Container Image)** + **Amazon API Gateway** |
| OpenSearch (`docker-compose.yml`) | **Amazon OpenSearch Service** or **OpenSearch Serverless** |
| LocalStack S3 (`:4566`) | **Amazon S3** (`multi-format-validator-inputs`) |
| LocalStack DynamoDB (`:4566`) | **Amazon DynamoDB** (`multi-format-validator-reports`, PK: `report_id`) |
| Companion worker (`:8001`) | **Amazon ECS Fargate** task running Playwright/Stagehand |
| `scripts/check_drift.py` | **Amazon EventBridge Scheduler** or GitHub Actions |

## Build & Push Image to Amazon ECR
```bash
export AWS_REGION=ap-south-1
export ACCOUNT_ID=$(aws sts get-caller-identity --query Account --output text)
export REPO_URI="$ACCOUNT_ID.dkr.ecr.$AWS_REGION.amazonaws.com/multi-format-validator-lambda"

aws ecr create-repository --repository-name multi-format-validator-lambda --region "$AWS_REGION"
aws ecr get-login-password --region "$AWS_REGION" | docker login --username AWS --password-stdin "$ACCOUNT_ID.dkr.ecr.$AWS_REGION.amazonaws.com"

docker build -f deploy/Dockerfile.lambda \
  --build-arg FASTEMBED_MODEL=BAAI/bge-large-en-v1.5 \
  -t "$REPO_URI:latest" .
docker push "$REPO_URI:latest"
```

## Required Environment Variables in Lambda
- `OPENSEARCH_URL` — managed OpenSearch endpoint (`https://...`)
- `LOCALSTACK_URL` — leave **unset** in AWS cloud so `boto3` uses real S3 & DynamoDB IAM role endpoints
- `LOCALSTACK_S3_BUCKET` — real S3 bucket name
- `LOCALSTACK_DYNAMODB_TABLE` — real DynamoDB table name
- `FIRECRAWL_API_KEY` / `OPENAI_API_KEY` — stored in **AWS Secrets Manager** or SSM Parameter Store
- `STAGEHAND_WORKER_URL` — private ALB / Cloud Map endpoint for the ECS browser worker
