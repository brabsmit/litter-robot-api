# Litter Robot Monitor

AWS Lambda that monitors your Litter Robot 4 every 3 hours and emails you when something needs attention — from hardware faults to early signs of urinary blockage.

## Alert Conditions

### Robot Alerts

- Robot offline / unreachable
- Waste drawer full
- Cat sensor fault, bonnet removed, motor fault
- No cleaning cycles in the last 24 hours

### Per-Cat Health Alerts

Uses the SmartScale to track individual cats by weight and detect potential health issues:

- **No visits** — WARNING after 16 hours, URGENT after 20 hours
- **Frequency drop** — WARNING when 24h visits fall below 50% of the 7-day average
- **Frequency spike** — WARNING at 2x the 7-day average, URGENT at 3x (possible straining/blockage)
- **Weight stability corroboration** — a frequency spike WARNING upgrades to URGENT if the cat's weight is suspiciously stable across visits, suggesting no elimination is occurring

### Dashboard Snapshots

Each run also writes a usage snapshot (per-cat visits, weights, alert levels; robot status) to a Supabase `litter_snapshots` table, feeding the Kitties tab in life-milestones. Snapshot failures are logged and never block alerting.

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
aws ssm put-parameter --name "/litter-robot/supabase-url" --value "https://YOUR-PROJECT.supabase.co" --type String
aws ssm put-parameter --name "/litter-robot/supabase-service-key" --value "YOUR-SERVICE-ROLE-KEY" --type SecureString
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
