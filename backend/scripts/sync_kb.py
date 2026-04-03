#!/usr/bin/env python3
"""
Sync/re-index Bedrock Knowledge Base after adding new documents.
Usage: python sync_kb.py --kb-id YOUR_KB_ID --ds-id YOUR_DS_ID
"""

import boto3
import time
import argparse

bedrock_agent = boto3.client("bedrock-agent", region_name="us-east-1")


def sync_kb(kb_id: str, ds_id: str):
    print(f"🔄 Syncing Knowledge Base: {kb_id}")
    print(f"   Data Source: {ds_id}")

    job = bedrock_agent.start_ingestion_job(
        knowledgeBaseId=kb_id,
        dataSourceId=ds_id
    )
    job_id = job["ingestionJob"]["ingestionJobId"]
    print(f"   Job ID: {job_id}\n")

    while True:
        status = bedrock_agent.get_ingestion_job(
            knowledgeBaseId=kb_id,
            dataSourceId=ds_id,
            ingestionJobId=job_id
        )
        job_data = status["ingestionJob"]
        state = job_data["status"]
        stats = job_data.get("statistics", {})

        print(f"   [{state}] Scanned: {stats.get('numberOfDocumentsScanned',0)} | "
              f"Indexed: {stats.get('numberOfNewDocumentsIndexed',0)} | "
              f"Failed: {stats.get('numberOfDocumentsFailed',0)}")

        if state in ["COMPLETE", "FAILED", "STOPPED"]:
            break
        time.sleep(15)

    if state == "COMPLETE":
        print(f"\n✅ Sync complete!")
    else:
        print(f"\n❌ Sync ended with status: {state}")
        failures = job_data.get("failureReasons", [])
        for f in failures:
            print(f"   - {f}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--kb-id", required=True)
    parser.add_argument("--ds-id", required=True)
    args = parser.parse_args()
    sync_kb(args.kb_id, args.ds_id)
