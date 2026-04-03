import boto3
import json
import os
import logging

logger = logging.getLogger()
logger.setLevel(logging.INFO)

bedrock_agent_runtime = boto3.client("bedrock-agent-runtime", region_name=os.environ.get("AWS_REGION", "us-east-1"))

KNOWLEDGE_BASE_ID = os.environ["KNOWLEDGE_BASE_ID"]
MODEL_ARN = os.environ.get(
    "MODEL_ARN",
    "arn:aws:bedrock:us-east-1::foundation-model/anthropic.claude-3-sonnet-20240229-v1:0"
)

SYSTEM_PROMPT = """You are an expert AI Research Assistant. 
Your job is to answer questions based ONLY on the research documents provided.

Rules:
- Always cite the source document name when answering
- If the answer is not in the documents, say: "I don't have enough information in the provided documents to answer this."
- Be concise but thorough
- Use bullet points for complex answers
- Highlight key findings

$search_results$

Question: $query$

Answer with citations:"""


def lambda_handler(event, context):
    logger.info(f"Event received: {json.dumps(event)}")

    # Handle CORS preflight
    if event.get("httpMethod") == "OPTIONS" or event.get("requestContext", {}).get("http", {}).get("method") == "OPTIONS":
        return cors_response(200, {})

    try:
        body = json.loads(event.get("body", "{}"))
        user_query = body.get("query", "").strip()
        num_results = int(body.get("numResults", 5))

        if not user_query:
            return cors_response(400, {"error": "Query cannot be empty"})

        if len(user_query) > 2000:
            return cors_response(400, {"error": "Query too long (max 2000 chars)"})

        logger.info(f"Processing query: {user_query[:100]}...")

        response = bedrock_agent_runtime.retrieve_and_generate(
            input={"text": user_query},
            retrieveAndGenerateConfiguration={
                "type": "KNOWLEDGE_BASE",
                "knowledgeBaseConfiguration": {
                    "knowledgeBaseId": KNOWLEDGE_BASE_ID,
                    "modelArn": MODEL_ARN,
                    "retrievalConfiguration": {
                        "vectorSearchConfiguration": {
                            "numberOfResults": num_results
                        }
                    },
                    "generationConfiguration": {
                        "promptTemplate": {
                            "textPromptTemplate": SYSTEM_PROMPT
                        },
                        "inferenceConfig": {
                            "textInferenceConfig": {
                                "maxTokens": 1024,
                                "temperature": 0.1,
                                "topP": 0.9
                            }
                        }
                    }
                }
            }
        )

        answer = response["output"]["text"]

        # Extract citations
        citations = []
        seen_sources = set()
        for citation in response.get("citations", []):
            for ref in citation.get("retrievedReferences", []):
                source_uri = ref.get("location", {}).get("s3Location", {}).get("uri", "unknown")
                source_name = source_uri.split("/")[-1] if source_uri != "unknown" else "unknown"
                excerpt = ref.get("content", {}).get("text", "")[:300]

                if source_name not in seen_sources:
                    seen_sources.add(source_name)
                    citations.append({
                        "source": source_name,
                        "uri": source_uri,
                        "excerpt": excerpt
                    })

        logger.info(f"Answer generated with {len(citations)} citations")

        return cors_response(200, {
            "answer": answer,
            "citations": citations,
            "query": user_query,
            "model": MODEL_ARN.split("/")[-1]
        })

    except bedrock_agent_runtime.exceptions.ThrottlingException:
        logger.error("Bedrock throttling")
        return cors_response(429, {"error": "Too many requests. Please try again in a moment."})
    except Exception as e:
        logger.error(f"Error: {str(e)}", exc_info=True)
        return cors_response(500, {"error": f"Internal error: {str(e)}"})


def cors_response(status_code, body):
    return {
        "statusCode": status_code,
        "headers": {
            "Content-Type": "application/json",
            "Access-Control-Allow-Origin": "*",
            "Access-Control-Allow-Methods": "POST, OPTIONS",
            "Access-Control-Allow-Headers": "Content-Type"
        },
        "body": json.dumps(body)
    }
