# 🔬 RAG Research Assistant — AWS Bedrock

A full-stack AI Research Assistant using AWS Bedrock Knowledge Bases, OpenSearch Serverless,
Amazon Titan Embeddings, and Claude 3. Upload your PDFs/docs → Ask questions → Get answers with citations.

---

## 📁 Project Structure

```
rag-research-assistant/
├── backend/
│   ├── lambda/
│   │   ├── query_handler.py       # Core Lambda handler
│   │   └── requirements.txt
│   └── scripts/
│       ├── upload_docs.py         # Upload docs to S3
│       ├── create_kb.py           # Create Bedrock Knowledge Base
│       └── sync_kb.py             # Re-sync KB after new docs
├── frontend/
│   └── index.html                 # Chat UI
├── infra/
│   ├── deploy.sh                  # Full infra deploy script
│   └── iam_policies.json          # IAM role policies reference
├── docs/                          # Put your research PDFs here
│   └── sample-architecture-overview.txt
└── .github/
    └── workflows/
        └── deploy.yml             # CI/CD pipeline
```

---

## 🚀 Step-by-Step Setup

### Prerequisites
- AWS Account with Bedrock model access enabled
- AWS CLI installed and configured (`aws configure`)
- Python 3.12+
- Git

### Step 1 — Enable Bedrock Models
```
AWS Console → Amazon Bedrock → Model access → Request access:
  ✅ Amazon Titan Embeddings G1 - Text
  ✅ Anthropic Claude 3 Sonnet
  ✅ Anthropic Claude 3 Haiku (optional, cheaper)
```

### Step 2 — Clone & Setup
```bash
git clone https://github.com/YOUR_USERNAME/rag-research-assistant
cd rag-research-assistant
pip install boto3
```

### Step 3 — Add Your Documents
```bash
# Place your PDFs / TXT / DOCX files in docs/
cp /path/to/your/papers/*.pdf docs/
```

### Step 4 — Run Deploy Script
```bash
chmod +x infra/deploy.sh
./infra/deploy.sh
```
This creates: S3 bucket, IAM roles, Lambda function, API Gateway.

### Step 5 — Create Knowledge Base
```bash
python backend/scripts/upload_docs.py \
  --bucket rag-research-docs-YOUR_ACCOUNT_ID \
  --folder ./docs

python backend/scripts/create_kb.py \
  --bucket rag-research-docs-YOUR_ACCOUNT_ID \
  --sync
```
Save the output `KNOWLEDGE_BASE_ID` and `DATA_SOURCE_ID`.

### Step 6 — Update Lambda with KB ID
```bash
aws lambda update-function-configuration \
  --function-name rag-query-handler \
  --environment "Variables={KNOWLEDGE_BASE_ID=YOUR_KB_ID,AWS_REGION=us-east-1}"
```

### Step 7 — Open Frontend
```bash
# Get your API URL
aws apigatewayv2 get-apis \
  --query "Items[?Name=='rag-research-api'].ApiEndpoint" \
  --output text

# Open frontend/index.html in browser
# Enter your API_URL/query in the config banner
```

### Step 8 — Set GitHub Secrets (for CI/CD)
```
Settings → Secrets → Actions → New secret:
  AWS_ACCESS_KEY_ID     = your access key
  AWS_SECRET_ACCESS_KEY = your secret key
  KNOWLEDGE_BASE_ID     = kb-xxxxxxxx
  DATA_SOURCE_ID        = ds-xxxxxxxx
  S3_BUCKET_NAME        = rag-research-docs-YOUR_ACCOUNT_ID
```

---

## 💡 Adding New Documents

```bash
# 1. Add files to docs/
cp new-paper.pdf docs/

# 2. Sync to S3
aws s3 cp docs/new-paper.pdf s3://rag-research-docs-YOUR_ACCOUNT/papers/

# 3. Re-index
python backend/scripts/sync_kb.py \
  --kb-id YOUR_KB_ID \
  --ds-id YOUR_DS_ID
```

---

## 🔐 Security Notes

- All S3 public access is blocked by default
- Lambda uses least-privilege IAM role
- API Gateway has CORS configured
- For production: add API key authentication to API Gateway
- For production: use VPC endpoints for Bedrock/S3

---

## 💰 Estimated AWS Cost (light usage)

| Service | Cost |
|---|---|
| OpenSearch Serverless | ~$175/month (1 OCU min) |
| Lambda | ~$0 (free tier) |
| API Gateway | ~$1/million requests |
| Bedrock (Claude 3 Haiku) | ~$0.25/1M tokens |
| Titan Embeddings | ~$0.10/1M tokens |
| S3 | ~$0.02/GB |

> 💡 Stop OpenSearch collection when not in use to save costs during dev.
