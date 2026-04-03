#!/usr/bin/env python3
"""
Upload research documents to S3 bucket.
Usage: python upload_docs.py --bucket YOUR_BUCKET --folder ./docs
"""

import boto3
import os
import argparse
import sys
from pathlib import Path

SUPPORTED_FORMATS = {".pdf", ".txt", ".md", ".docx", ".html", ".csv"}

def upload_documents(bucket_name: str, local_folder: str, s3_prefix: str = "papers/"):
    s3 = boto3.client("s3")
    folder = Path(local_folder)

    if not folder.exists():
        print(f"❌ Folder not found: {local_folder}")
        sys.exit(1)

    files = [f for f in folder.rglob("*") if f.is_file() and f.suffix.lower() in SUPPORTED_FORMATS]

    if not files:
        print(f"⚠️  No supported files found in {local_folder}")
        print(f"   Supported: {', '.join(SUPPORTED_FORMATS)}")
        sys.exit(1)

    print(f"📁 Found {len(files)} files to upload")
    print(f"🪣 Uploading to s3://{bucket_name}/{s3_prefix}\n")

    uploaded = 0
    failed = 0

    for file_path in files:
        s3_key = s3_prefix + file_path.name
        try:
            s3.upload_file(
                str(file_path),
                bucket_name,
                s3_key,
                ExtraArgs={"ContentType": get_content_type(file_path.suffix)}
            )
            print(f"  ✅ {file_path.name} → s3://{bucket_name}/{s3_key}")
            uploaded += 1
        except Exception as e:
            print(f"  ❌ Failed: {file_path.name} → {e}")
            failed += 1

    print(f"\n📊 Summary: {uploaded} uploaded, {failed} failed")
    return uploaded, failed


def get_content_type(suffix: str) -> str:
    types = {
        ".pdf": "application/pdf",
        ".txt": "text/plain",
        ".md": "text/markdown",
        ".html": "text/html",
        ".csv": "text/csv",
        ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    }
    return types.get(suffix.lower(), "application/octet-stream")


def create_bucket_if_not_exists(bucket_name: str, region: str = "us-east-1"):
    s3 = boto3.client("s3", region_name=region)
    try:
        s3.head_bucket(Bucket=bucket_name)
        print(f"✅ Bucket already exists: {bucket_name}")
    except:
        print(f"🪣 Creating bucket: {bucket_name}")
        if region == "us-east-1":
            s3.create_bucket(Bucket=bucket_name)
        else:
            s3.create_bucket(
                Bucket=bucket_name,
                CreateBucketConfiguration={"LocationConstraint": region}
            )
        # Block public access
        s3.put_public_access_block(
            Bucket=bucket_name,
            PublicAccessBlockConfiguration={
                "BlockPublicAcls": True,
                "IgnorePublicAcls": True,
                "BlockPublicPolicy": True,
                "RestrictPublicBuckets": True
            }
        )
        print(f"✅ Bucket created with public access blocked")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Upload docs to S3 for RAG Knowledge Base")
    parser.add_argument("--bucket", required=True, help="S3 bucket name")
    parser.add_argument("--folder", default="./docs", help="Local folder with documents")
    parser.add_argument("--prefix", default="papers/", help="S3 key prefix")
    parser.add_argument("--region", default="us-east-1", help="AWS region")
    parser.add_argument("--create-bucket", action="store_true", help="Create bucket if not exists")
    args = parser.parse_args()

    if args.create_bucket:
        create_bucket_if_not_exists(args.bucket, args.region)

    upload_documents(args.bucket, args.folder, args.prefix)
    print("\n✨ Done! Now sync your Bedrock Knowledge Base to index these documents.")
    print(f"   Run: python sync_kb.py --kb-id YOUR_KB_ID --ds-id YOUR_DS_ID")
