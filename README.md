# Litter Robot Monitor

AWS Lambda that checks your Litter Robot 4 status every 6 hours and emails you when something is wrong.

## Alert Conditions

- Robot offline / unreachable
- Waste drawer full
- Cat sensor fault, bonnet removed, motor fault
- No cleaning cycles in the last 24 hours

## Prerequisites

- AWS account with CLI configured
- Python 3.12+
- Node.js (for CDK CLI): `npm install -g aws-cdk`
- Verified email address in SES

## Setup

1. Install dependencies:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
```

2. Store your Whisker credentials in SSM:

```bash
aws ssm put-parameter --name "/litter-robot/whisker-username" --value "your-email" --type SecureString
aws ssm put-parameter --name "/litter-robot/whisker-password" --value "your-password" --type SecureString
aws ssm put-parameter --name "/litter-robot/alert-email-from" --value "alerts@yourdomain.com" --type String
aws ssm put-parameter --name "/litter-robot/alert-email-to" --value "you@yourdomain.com" --type String
```

3. Verify your sender email in SES:

```bash
aws ses verify-email-identity --email-address alerts@yourdomain.com
```

4. Deploy:

```bash
cdk deploy
```

## Testing

```bash
python -m pytest tests/ -v
```

## Invoke Manually

```bash
aws lambda invoke --function-name LitterRobotMonitorStack-MonitorFunction* /dev/stdout
```
