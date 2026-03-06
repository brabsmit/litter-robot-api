import os

# Set a default AWS region for tests so boto3 clients can be created
# without requiring environment configuration.
os.environ.setdefault("AWS_DEFAULT_REGION", "us-east-1")
