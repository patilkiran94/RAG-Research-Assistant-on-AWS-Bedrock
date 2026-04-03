#!/usr/bin/env python3
"""
Create Bedrock Knowledge Base and sync data source.
Usage: python create_kb.py --bucket YOUR_BUCKET --name rag-research-kb
"""

import boto3
import json
import time
import argparse
import sys

bedrock_agent = boto3.client("bedrock-agent", region_name="us-east-1")
iam = boto3.client("iam")
sts = boto3.client("sts")
aoss = boto3.client("opensearchserverless", region_name="us-east-1")


def get_account_id():
    return sts.get_caller_identity()["Account"]


def create_bedrock_kb_role(account_id: str, bucket_name: str, role_name: str = "BedrockKnowledgeBaseRole"):
    """Create IAM role for Bedrock Knowledge Base"""
    print(f"🔐 Creating IAM role: {role_name}")

    trust_policy = {
        "Version": "2012-10-17",
        "Statement": [{
            "Effect": "Allow",
            "Principal": {"Service": "bedrock.amazonaws.com"},
            "Action": "sts:AssumeRole",
            "Condition": {
                "StringEquals": {"aws:SourceAccount": account_id}
            }
        }]
    }

    permissions_policy = {
        "Version": "2012-10-17",
        "Statement": [
            {
                "Effect": "Allow",
                "Action": ["s3:GetObject", "s3:ListBucket"],
                "Resource": [
                    f"arn:aws:s3:::{bucket_name}",
                    f"arn:aws:s3:::{bucket_name}/*"
                ]
            },
            {
                "Effect": "Allow",
                "Action": ["bedrock:InvokeModel"],
                "Resource": "arn:aws:bedrock:us-east-1::foundation-model/amazon.titan-embed-text-v1"
            },
            {
                "Effect": "Allow",
                "Action": ["aoss:APIAccessAll"],
                "Resource": "*"
            }
        ]
    }

    try:
        role = iam.create_role(
            RoleName=role_name,
            AssumeRolePolicyDocument=json.dumps(trust_policy),
            Description="Role for Bedrock Knowledge Base to access S3 and OpenSearch"
        )
        role_arn = role["Role"]["Arn"]
    except iam.exceptions.EntityAlreadyExistsException:
        role_arn = iam.get_role(RoleName=role_name)["Role"]["Arn"]
        print(f"   Role already exists: {role_arn}")

    # Attach permissions
    policy_name = f"{role_name}Policy"
    try:
        policy = iam.create_policy(
            PolicyName=policy_name,
            PolicyDocument=json.dumps(permissions_policy)
        )
        policy_arn = policy["Policy"]["Arn"]
    except iam.exceptions.EntityAlreadyExistsException:
        policy_arn = f"arn:aws:iam::{account_id}:policy/{policy_name}"

    iam.attach_role_policy(RoleName=role_name, PolicyArn=policy_arn)
    print(f"   ✅ Role ARN: {role_arn}")
    return role_arn


def create_opensearch_collection(collection_name: str = "rag-vectors"):
    """Create OpenSearch Serverless collection for vector storage"""
    print(f"🔍 Creating OpenSearch Serverless collection: {collection_name}")

    # Create encryption policy
    try:
        aoss.create_security_policy(
            name=f"{collection_name}-enc",
            type="encryption",
            policy=json.dumps({
                "Rules": [{"ResourceType": "collection", "Resource": [f"collection/{collection_name}"]}],
                "AWSOwnedKey": True
            })
        )
    except aoss.exceptions.ConflictException:
        pass

    # Create network policy (public access for simplicity - restrict in prod)
    try:
        aoss.create_security_policy(
            name=f"{collection_name}-net",
            type="network",
            policy=json.dumps([{
                "Rules": [
                    {"ResourceType": "collection", "Resource": [f"collection/{collection_name}"]},
                    {"ResourceType": "dashboard", "Resource": [f"collection/{collection_name}"]}
                ],
                "AllowFromPublic": True
            }])
        )
    except aoss.exceptions.ConflictException:
        pass

    # Create collection
    try:
        response = aoss.create_collection(
            name=collection_name,
            type="VECTORSEARCH",
            description="Vector store for RAG Research Assistant"
        )
        collection_id = response["createCollectionDetail"]["id"]
    except aoss.exceptions.ConflictException:
        collections = aoss.list_collections(collectionFilters={"name": collection_name})
        collection_id = collections["collectionSummaries"][0]["id"]
        print(f"   Collection already exists: {collection_id}")
        collection_arn = f"arn:aws:aoss:us-east-1:{get_account_id()}:collection/{collection_id}"
        return collection_arn, collection_id

    collection_arn = f"arn:aws:aoss:us-east-1:{get_account_id()}:collection/{collection_id}"

    # Wait for collection to be active
    print("   ⏳ Waiting for collection to be ACTIVE (2-5 min)...")
    while True:
        status = aoss.batch_get_collection(ids=[collection_id])
        state = status["collectionDetails"][0]["status"]
        print(f"      Status: {state}")
        if state == "ACTIVE":
            break
        elif state == "FAILED":
            print("   ❌ Collection creation failed!")
            sys.exit(1)
        time.sleep(30)

    print(f"   ✅ Collection ARN: {collection_arn}")
    return collection_arn, collection_id


def create_knowledge_base(name: str, role_arn: str, collection_arn: str, bucket_name: str, s3_prefix: str = "papers/"):
    """Create Bedrock Knowledge Base"""
    print(f"🧠 Creating Bedrock Knowledge Base: {name}")

    try:
        kb = bedrock_agent.create_knowledge_base(
            name=name,
            description="RAG Research Assistant Knowledge Base",
            roleArn=role_arn,
            knowledgeBaseConfiguration={
                "type": "VECTOR",
                "vectorKnowledgeBaseConfiguration": {
                    "embeddingModelArn": "arn:aws:bedrock:us-east-1::foundation-model/amazon.titan-embed-text-v1"
                }
            },
            storageConfiguration={
                "type": "OPENSEARCH_SERVERLESS",
                "opensearchServerlessConfiguration": {
                    "collectionArn": collection_arn,
                    "vectorIndexName": "rag-research-index",
                    "fieldMapping": {
                        "vectorField": "embedding",
                        "textField": "text",
                        "metadataField": "metadata"
                    }
                }
            }
        )
        kb_id = kb["knowledgeBase"]["knowledgeBaseId"]
        print(f"   ✅ Knowledge Base ID: {kb_id}")
    except bedrock_agent.exceptions.ConflictException:
        kbs = bedrock_agent.list_knowledge_bases()
        for k in kbs["knowledgeBaseSummaries"]:
            if k["name"] == name:
                kb_id = k["knowledgeBaseId"]
                print(f"   Already exists: {kb_id}")
                break

    # Create S3 data source
    print(f"📎 Adding S3 data source: s3://{bucket_name}/{s3_prefix}")
    ds = bedrock_agent.create_data_source(
        knowledgeBaseId=kb_id,
        name="s3-research-docs",
        description="Research documents from S3",
        dataSourceConfiguration={
            "type": "S3",
            "s3Configuration": {
                "bucketArn": f"arn:aws:s3:::{bucket_name}",
                "inclusionPrefixes": [s3_prefix]
            }
        },
        vectorIngestionConfiguration={
            "chunkingConfiguration": {
                "chunkingStrategy": "FIXED_SIZE",
                "fixedSizeChunkingConfiguration": {
                    "maxTokens": 512,
                    "overlapPercentage": 20
                }
            }
        }
    )
    ds_id = ds["dataSource"]["dataSourceId"]
    print(f"   ✅ Data Source ID: {ds_id}")

    return kb_id, ds_id


def sync_knowledge_base(kb_id: str, ds_id: str):
    """Start ingestion job to sync documents"""
    print(f"🔄 Starting ingestion sync...")
    job = bedrock_agent.start_ingestion_job(
        knowledgeBaseId=kb_id,
        dataSourceId=ds_id
    )
    job_id = job["ingestionJob"]["ingestionJobId"]
    print(f"   Job ID: {job_id}")

    print("   ⏳ Waiting for sync to complete...")
    while True:
        status = bedrock_agent.get_ingestion_job(
            knowledgeBaseId=kb_id,
            dataSourceId=ds_id,
            ingestionJobId=job_id
        )
        state = status["ingestionJob"]["status"]
        stats = status["ingestionJob"].get("statistics", {})
        print(f"   Status: {state} | Scanned: {stats.get('numberOfDocumentsScanned',0)} | Indexed: {stats.get('numberOfNewDocumentsIndexed',0)}")

        if state in ["COMPLETE", "FAILED", "STOPPED"]:
            break
        time.sleep(20)

    print(f"   ✅ Sync {state}")
    return state


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Set up Bedrock RAG Knowledge Base")
    parser.add_argument("--bucket", required=True, help="S3 bucket name with documents")
    parser.add_argument("--name", default="rag-research-kb", help="Knowledge Base name")
    parser.add_argument("--prefix", default="papers/", help="S3 prefix for documents")
    parser.add_argument("--sync", action="store_true", help="Sync after creation")
    args = parser.parse_args()

    account_id = get_account_id()
    print(f"🔑 Account ID: {account_id}\n")

    role_arn = create_bedrock_kb_role(account_id, args.bucket)
    print()
    time.sleep(10)  # IAM propagation

    collection_arn, collection_id = create_opensearch_collection()
    print()

    kb_id, ds_id = create_knowledge_base(args.name, role_arn, collection_arn, args.bucket, args.prefix)
    print()

    if args.sync:
        sync_knowledge_base(kb_id, ds_id)

    print("\n" + "="*50)
    print("✅ Setup Complete!")
    print(f"   KNOWLEDGE_BASE_ID = {kb_id}")
    print(f"   DATA_SOURCE_ID    = {ds_id}")
    print("\nNext: Set these as Lambda env vars and GitHub Secrets")
