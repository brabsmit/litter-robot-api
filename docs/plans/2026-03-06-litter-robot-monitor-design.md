# Litter Robot Monitor — Design

## Problem

The Litter Robot 4 sends noisy real-time push notifications that are easy to ignore. When the robot fails silently (drawer full, network disconnect), it can go undetected for days, leading to a bad experience for the cats.

## Solution

An AWS Lambda function that runs every 6 hours, checks the robot's status and activity history via the Whisker cloud API, and sends an email alert only when something is wrong.

## Architecture

```
EventBridge (every 6h) -> Lambda -> Whisker API (via pylitterbot)
                                 -> SES (only on failure)
```

- **Lambda** (Python 3.12): Single function, stateless
- **EventBridge**: Scheduled rule, every 6 hours
- **SES**: Sends alert emails
- **SSM Parameter Store**: Stores Whisker credentials (SecureString) and email config

## Alert Conditions

### Status-based (immediate problems)
- Drawer full (won't cycle) — SDF/DFS status
- Cat sensor fault
- Bonnet removed
- Device offline / unreachable

### Activity-based (silence detection)
- No cleaning cycles in the last 24 hours

### Email content
- Which alert condition(s) triggered
- Current robot status
- Last known cycle timestamp
- Robot name

## Error Handling

- **Whisker API down / auth failure**: Retry once, then send "unable to check status" alert
- **SES failure**: Log to CloudWatch (future: CloudWatch alarm)
- **Credential expiry**: Auth failure triggers the "unable to check" alert

No persistent state — each invocation queries the activity history fresh.

## Infrastructure (CDK)

- Lambda function (Python 3.12)
- EventBridge scheduled rule
- SSM parameters for config
- SES email identity
- IAM roles with least-privilege (SSM read, SES send)

## Project Structure

```
litter-robot-api/
├── cdk/
│   ├── app.py              # CDK app entry point
│   └── stack.py             # Stack definition
├── src/
│   └── handler.py           # Lambda function
├── tests/
│   └── test_handler.py      # Unit tests
├── requirements.txt         # Lambda dependencies (pylitterbot)
├── requirements-dev.txt     # Dev dependencies (CDK, pytest)
└── docs/
    └── plans/
```

## Key Dependencies

- [pylitterbot](https://github.com/natekspencer/pylitterbot) — Unofficial Python API for Whisker devices (LR3, LR4, Feeder-Robot)
- AWS CDK (Python) — Infrastructure as code
- AWS SES — Email delivery
- AWS SSM Parameter Store — Secrets management

## Deployment

1. `cdk deploy` provisions all infrastructure
2. Verify sender email address in SES (one-time confirmation link)
3. Set Whisker credentials in SSM via AWS CLI
