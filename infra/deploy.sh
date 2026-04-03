#!/bin/bash
# =============================================================
# RAG Research Assistant - Full Infrastructure Deploy Script
# Usage: ./deploy.sh
# Prerequisites: AWS CLI configured, Python 3.12+
# =============================================================

set -e  # Exit on any error

# ---- CONFIG (edit these) ------------------------------------
BUCKET_NAME="rag-research-docs-$(aws sts get-caller-identity --query Account --output text)"
KB_NAME="rag-research-kb"
LAMBDA_NAME="rag-query-handler"
API_NAME="rag-research-api"
REGION="us-east-1"
PYTHON_RUNTIME="python3.12"
# -------------------------------------------------------------

RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m'

log() { echo -e "${BLUE}[INFO]${NC} $1"; }
ok()  { echo -e "${GREEN}[OK]${NC} $1"; }
warn(){ echo -e "${YELLOW}[WARN]${NC} $1"; }
err() { echo -e "${RED}[ERROR]${NC} $1"; exit 1; }

ACCOUNT_ID=$(aws sts get-caller-identity --query Account --output text)
log "Account: $ACCOUNT_ID | Region: $REGION"

# -------- STEP 1: S3 BUCKET ----------------------------------
log "Creating S3 bucket: $BUCKET_NAME"
if aws s3 ls "s3://$BUCKET_NAME" 2>&1 | grep -q 'NoSuchBucket'; then
    aws s3 mb "s3://$BUCKET_NAME" --region $REGION
    aws s3api put-public-access-block \
        --bucket "$BUCKET_NAME" \
        --public-access-block-configuration "BlockPublicAcls=true,IgnorePublicAcls=true,BlockPublicPolicy=true,RestrictPublicBuckets=true"
    ok "Bucket created: $BUCKET_NAME"
else
    ok "Bucket already exists: $BUCKET_NAME"
fi

# -------- STEP 2: UPLOAD SAMPLE DOC --------------------------
if [ -d "./docs" ] && [ "$(ls -A ./docs)" ]; then
    log "Uploading documents to S3..."
    aws s3 sync ./docs/ "s3://$BUCKET_NAME/papers/" --exclude ".*"
    ok "Documents uploaded"
else
    warn "No docs/ folder found. Create docs/ and add PDFs/TXTs, then re-run."
fi

# -------- STEP 3: LAMBDA IAM ROLE ----------------------------
LAMBDA_ROLE_NAME="LambdaBedrockRagRole"
log "Creating Lambda IAM role..."

LAMBDA_TRUST='{
  "Version": "2012-10-17",
  "Statement": [{
    "Effect": "Allow",
    "Principal": {"Service": "lambda.amazonaws.com"},
    "Action": "sts:AssumeRole"
  }]
}'

if ! aws iam get-role --role-name "$LAMBDA_ROLE_NAME" 2>/dev/null; then
    aws iam create-role \
        --role-name "$LAMBDA_ROLE_NAME" \
        --assume-role-policy-document "$LAMBDA_TRUST" \
        --description "Lambda role for RAG Research Assistant" > /dev/null
fi

aws iam attach-role-policy \
    --role-name "$LAMBDA_ROLE_NAME" \
    --policy-arn arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole

# Inline policy for Bedrock
LAMBDA_POLICY=$(cat <<EOF
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Effect": "Allow",
      "Action": [
        "bedrock:RetrieveAndGenerate",
        "bedrock:Retrieve",
        "bedrock:InvokeModel"
      ],
      "Resource": "*"
    }
  ]
}
EOF
)
aws iam put-role-policy \
    --role-name "$LAMBDA_ROLE_NAME" \
    --policy-name "BedrockAccess" \
    --policy-document "$LAMBDA_POLICY"

LAMBDA_ROLE_ARN=$(aws iam get-role --role-name "$LAMBDA_ROLE_NAME" --query "Role.Arn" --output text)
ok "Lambda role: $LAMBDA_ROLE_ARN"

# Wait for IAM propagation
log "Waiting 10s for IAM propagation..."
sleep 10

# -------- STEP 4: PACKAGE & DEPLOY LAMBDA -------------------
log "Packaging Lambda function..."
cd backend/lambda
pip install -r requirements.txt -t . -q
zip -r ../../lambda_package.zip . -x "*.pyc" -x "__pycache__/*" > /dev/null
cd ../..
ok "Lambda packaged: lambda_package.zip"

KB_ID="${KNOWLEDGE_BASE_ID:-placeholder}"  # Set after KB creation

log "Deploying Lambda function: $LAMBDA_NAME"
if aws lambda get-function --function-name "$LAMBDA_NAME" 2>/dev/null; then
    aws lambda update-function-code \
        --function-name "$LAMBDA_NAME" \
        --zip-file fileb://lambda_package.zip > /dev/null
    ok "Lambda updated"
else
    aws lambda create-function \
        --function-name "$LAMBDA_NAME" \
        --runtime "$PYTHON_RUNTIME" \
        --handler query_handler.lambda_handler \
        --role "$LAMBDA_ROLE_ARN" \
        --zip-file fileb://lambda_package.zip \
        --timeout 60 \
        --memory-size 256 \
        --environment "Variables={KNOWLEDGE_BASE_ID=$KB_ID,AWS_REGION=$REGION}" > /dev/null
    ok "Lambda created"
fi

# -------- STEP 5: API GATEWAY --------------------------------
log "Creating HTTP API Gateway: $API_NAME"

if ! aws apigatewayv2 get-apis --query "Items[?Name=='$API_NAME']" --output text | grep -q "$API_NAME"; then
    API_ID=$(aws apigatewayv2 create-api \
        --name "$API_NAME" \
        --protocol-type HTTP \
        --cors-configuration "AllowOrigins=*,AllowMethods=POST OPTIONS,AllowHeaders=Content-Type" \
        --query "ApiId" --output text)

    LAMBDA_ARN=$(aws lambda get-function --function-name "$LAMBDA_NAME" --query "Configuration.FunctionArn" --output text)

    INTEGRATION_ID=$(aws apigatewayv2 create-integration \
        --api-id "$API_ID" \
        --integration-type AWS_PROXY \
        --integration-uri "$LAMBDA_ARN" \
        --payload-format-version 2.0 \
        --query "IntegrationId" --output text)

    aws apigatewayv2 create-route \
        --api-id "$API_ID" \
        --route-key "POST /query" \
        --target "integrations/$INTEGRATION_ID" > /dev/null

    aws apigatewayv2 create-stage \
        --api-id "$API_ID" \
        --stage-name prod \
        --auto-deploy > /dev/null

    # Grant API Gateway permission to invoke Lambda
    aws lambda add-permission \
        --function-name "$LAMBDA_NAME" \
        --statement-id "apigateway-invoke" \
        --action "lambda:InvokeFunction" \
        --principal "apigateway.amazonaws.com" \
        --source-arn "arn:aws:execute-api:$REGION:$ACCOUNT_ID:$API_ID/*" > /dev/null

    API_URL="https://$API_ID.execute-api.$REGION.amazonaws.com/prod"
    ok "API Gateway created: $API_URL"
else
    API_ID=$(aws apigatewayv2 get-apis --query "Items[?Name=='$API_NAME'].ApiId" --output text)
    API_URL="https://$API_ID.execute-api.$REGION.amazonaws.com/prod"
    ok "API Gateway exists: $API_URL"
fi

# -------- STEP 6: SETUP KNOWLEDGE BASE -----------------------
echo ""
warn "=========================================="
warn "NEXT STEPS (manual or via create_kb.py):"
warn "=========================================="
echo ""
echo "1. Run the Knowledge Base setup script:"
echo "   python backend/scripts/create_kb.py --bucket $BUCKET_NAME --sync"
echo ""
echo "2. Get KB_ID and DS_ID from the output above"
echo ""
echo "3. Update Lambda env var with KB_ID:"
echo "   aws lambda update-function-configuration \\"
echo "     --function-name $LAMBDA_NAME \\"
echo "     --environment \"Variables={KNOWLEDGE_BASE_ID=YOUR_KB_ID,AWS_REGION=$REGION}\""
echo ""
echo "4. Update frontend/index.html API_URL with:"
echo "   $API_URL/query"
echo ""

# -------- SUMMARY --------------------------------------------
echo ""
echo "================================================"
ok "Infrastructure deployed!"
echo ""
echo "  S3 Bucket:    s3://$BUCKET_NAME"
echo "  Lambda:       $LAMBDA_NAME"
echo "  API URL:      $API_URL/query"
echo "  IAM Role:     $LAMBDA_ROLE_ARN"
echo "================================================"
