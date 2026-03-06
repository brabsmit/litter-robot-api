# Litter Robot Monitor Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Build an AWS Lambda that checks Litter Robot 4 status every 6 hours and emails an alert when something is wrong.

**Architecture:** Single Python Lambda triggered by EventBridge, using `pylitterbot` to query the Whisker API and SES to send alerts. Credentials in SSM Parameter Store. Infrastructure defined with AWS CDK.

**Tech Stack:** Python 3.12, pylitterbot, AWS CDK (Python), Lambda, EventBridge, SES, SSM

---

### Task 1: Project Setup

**Files:**
- Create: `requirements.txt`
- Create: `requirements-dev.txt`
- Create: `src/__init__.py`
- Create: `tests/__init__.py`

**Step 1: Create requirements.txt**

```
pylitterbot>=2024.0.0
boto3>=1.34.0
```

**Step 2: Create requirements-dev.txt**

```
-r requirements.txt
pytest>=8.0.0
pytest-asyncio>=0.23.0
moto[ses,ssm]>=5.0.0
aws-cdk-lib>=2.130.0
constructs>=10.0.0
```

**Step 3: Create empty __init__.py files**

Create empty `src/__init__.py` and `tests/__init__.py`.

**Step 4: Install dependencies**

Run: `python3 -m venv .venv && source .venv/bin/activate && pip install -r requirements-dev.txt`
Expected: All packages install successfully.

**Step 5: Commit**

```bash
git add requirements.txt requirements-dev.txt src/__init__.py tests/__init__.py
git commit -m "chore: project setup with dependencies"
```

---

### Task 2: Alert Evaluation Logic

**Files:**
- Create: `src/alerts.py`
- Create: `tests/test_alerts.py`

This is the core logic — pure functions that decide whether to alert based on robot state. No AWS or API dependencies, easy to test.

**Step 1: Write the failing tests**

```python
# tests/test_alerts.py
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock

import pytest

from src.alerts import evaluate_robot, AlertResult


def _make_robot(
    name="Living Room",
    status_text="Ready",
    is_waste_drawer_full=False,
    is_online=True,
    last_seen=None,
):
    """Create a mock robot with the given properties."""
    robot = MagicMock()
    robot.name = name
    robot.status_text = status_text
    robot.is_waste_drawer_full = is_waste_drawer_full
    robot.is_online = is_online
    robot.last_seen = last_seen or datetime.now(timezone.utc)
    return robot


def _make_activity(timestamp, action):
    """Create a mock activity entry."""
    a = MagicMock()
    a.timestamp = timestamp
    a.action = action
    return a


class TestEvaluateRobot:
    def test_healthy_robot_no_alert(self):
        robot = _make_robot()
        now = datetime.now(timezone.utc)
        activities = [
            _make_activity(now - timedelta(hours=2), "Clean Cycle Complete"),
            _make_activity(now - timedelta(hours=6), "Clean Cycle Complete"),
        ]
        result = evaluate_robot(robot, activities)
        assert result is None

    def test_offline_robot_alerts(self):
        robot = _make_robot(is_online=False, status_text="Offline")
        now = datetime.now(timezone.utc)
        activities = [
            _make_activity(now - timedelta(hours=1), "Clean Cycle Complete"),
        ]
        result = evaluate_robot(robot, activities)
        assert result is not None
        assert "offline" in result.reason.lower()

    def test_drawer_full_alerts(self):
        robot = _make_robot(
            is_waste_drawer_full=True, status_text="Drawer Full"
        )
        now = datetime.now(timezone.utc)
        activities = [
            _make_activity(now - timedelta(hours=1), "Clean Cycle Complete"),
        ]
        result = evaluate_robot(robot, activities)
        assert result is not None
        assert "drawer" in result.reason.lower()

    def test_no_cycles_in_24h_alerts(self):
        robot = _make_robot()
        now = datetime.now(timezone.utc)
        activities = [
            _make_activity(now - timedelta(hours=30), "Clean Cycle Complete"),
        ]
        result = evaluate_robot(robot, activities)
        assert result is not None
        assert "no cleaning cycles" in result.reason.lower()

    def test_empty_activity_alerts(self):
        robot = _make_robot()
        result = evaluate_robot(robot, [])
        assert result is not None
        assert "no cleaning cycles" in result.reason.lower()

    def test_error_status_alerts(self):
        robot = _make_robot(status_text="Cat Sensor Fault")
        now = datetime.now(timezone.utc)
        activities = [
            _make_activity(now - timedelta(hours=1), "Clean Cycle Complete"),
        ]
        result = evaluate_robot(robot, activities)
        assert result is not None
        assert "cat sensor fault" in result.reason.lower()

    def test_bonnet_removed_alerts(self):
        robot = _make_robot(status_text="Bonnet Removed")
        now = datetime.now(timezone.utc)
        activities = [
            _make_activity(now - timedelta(hours=1), "Clean Cycle Complete"),
        ]
        result = evaluate_robot(robot, activities)
        assert result is not None
        assert "bonnet removed" in result.reason.lower()

    def test_multiple_problems_includes_all(self):
        robot = _make_robot(
            is_online=False,
            is_waste_drawer_full=True,
            status_text="Offline",
        )
        result = evaluate_robot(robot, [])
        assert result is not None
        assert "offline" in result.reason.lower()
        assert "drawer" in result.reason.lower()

    def test_alert_result_contains_robot_name(self):
        robot = _make_robot(name="Upstairs", is_online=False, status_text="Offline")
        activities = [
            _make_activity(
                datetime.now(timezone.utc) - timedelta(hours=1),
                "Clean Cycle Complete",
            ),
        ]
        result = evaluate_robot(robot, activities)
        assert result.robot_name == "Upstairs"

    def test_alert_result_contains_last_cycle(self):
        robot = _make_robot(is_online=False, status_text="Offline")
        now = datetime.now(timezone.utc)
        cycle_time = now - timedelta(hours=5)
        activities = [_make_activity(cycle_time, "Clean Cycle Complete")]
        result = evaluate_robot(robot, activities)
        assert result.last_cycle_time == cycle_time
```

**Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/test_alerts.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'src.alerts'`

**Step 3: Write the implementation**

```python
# src/alerts.py
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone


ERROR_STATUSES = {
    "cat sensor fault",
    "cat sensor timing",
    "cat sensor interrupted",
    "bonnet removed",
    "pinch detect",
    "motor fault",
    "torque fault",
}

INACTIVITY_THRESHOLD = timedelta(hours=24)


@dataclass
class AlertResult:
    robot_name: str
    reason: str
    status: str
    last_cycle_time: datetime | None


def evaluate_robot(robot, activities: list) -> AlertResult | None:
    """Evaluate a robot's state and return an AlertResult if something is wrong."""
    problems: list[str] = []

    if not robot.is_online:
        problems.append("Robot is offline")

    if robot.is_waste_drawer_full:
        problems.append("Waste drawer is full")

    status_lower = robot.status_text.lower()
    for error in ERROR_STATUSES:
        if error in status_lower:
            problems.append(f"Error status: {robot.status_text}")
            break

    last_cycle_time = _get_last_cycle_time(activities)

    now = datetime.now(timezone.utc)
    if last_cycle_time is None:
        problems.append("No cleaning cycles found in activity history")
    elif now - last_cycle_time > INACTIVITY_THRESHOLD:
        hours_ago = int((now - last_cycle_time).total_seconds() / 3600)
        problems.append(f"No cleaning cycles in the last {hours_ago} hours")

    if not problems:
        return None

    return AlertResult(
        robot_name=robot.name,
        reason="; ".join(problems),
        status=robot.status_text,
        last_cycle_time=last_cycle_time,
    )


def _get_last_cycle_time(activities: list) -> datetime | None:
    """Find the most recent activity timestamp."""
    if not activities:
        return None
    timestamps = [a.timestamp for a in activities]
    return max(timestamps)
```

**Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/test_alerts.py -v`
Expected: All 10 tests PASS.

**Step 5: Commit**

```bash
git add src/alerts.py tests/test_alerts.py
git commit -m "feat: add alert evaluation logic with tests"
```

---

### Task 3: Email Formatting

**Files:**
- Create: `src/email.py`
- Create: `tests/test_email.py`

**Step 1: Write the failing tests**

```python
# tests/test_email.py
from datetime import datetime, timezone

from src.alerts import AlertResult
from src.email import format_alert_email


class TestFormatAlertEmail:
    def test_formats_subject_with_robot_name(self):
        alert = AlertResult(
            robot_name="Living Room",
            reason="Robot is offline",
            status="Offline",
            last_cycle_time=datetime(2026, 3, 6, 12, 0, tzinfo=timezone.utc),
        )
        subject, body = format_alert_email([alert])
        assert "Living Room" in subject
        assert "Alert" in subject or "alert" in subject.lower()

    def test_body_contains_reason(self):
        alert = AlertResult(
            robot_name="Living Room",
            reason="Robot is offline; Waste drawer is full",
            status="Offline",
            last_cycle_time=datetime(2026, 3, 6, 12, 0, tzinfo=timezone.utc),
        )
        _, body = format_alert_email([alert])
        assert "offline" in body.lower()
        assert "drawer" in body.lower()

    def test_body_contains_status(self):
        alert = AlertResult(
            robot_name="Living Room",
            reason="Robot is offline",
            status="Offline",
            last_cycle_time=datetime(2026, 3, 6, 12, 0, tzinfo=timezone.utc),
        )
        _, body = format_alert_email([alert])
        assert "Offline" in body

    def test_body_contains_last_cycle(self):
        cycle_time = datetime(2026, 3, 6, 12, 0, tzinfo=timezone.utc)
        alert = AlertResult(
            robot_name="Living Room",
            reason="Robot is offline",
            status="Offline",
            last_cycle_time=cycle_time,
        )
        _, body = format_alert_email([alert])
        assert "2026" in body

    def test_no_last_cycle_shows_unknown(self):
        alert = AlertResult(
            robot_name="Living Room",
            reason="No cleaning cycles found",
            status="Ready",
            last_cycle_time=None,
        )
        _, body = format_alert_email([alert])
        assert "unknown" in body.lower() or "Unknown" in body

    def test_multiple_robots(self):
        alerts = [
            AlertResult("Upstairs", "Offline", "Offline", None),
            AlertResult("Downstairs", "Drawer full", "Drawer Full", None),
        ]
        subject, body = format_alert_email(alerts)
        assert "Upstairs" in body
        assert "Downstairs" in body

    def test_api_error_email(self):
        subject, body = format_alert_email([], api_error="Connection refused")
        assert "unable" in subject.lower() or "error" in subject.lower()
        assert "Connection refused" in body
```

**Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/test_email.py -v`
Expected: FAIL — `ModuleNotFoundError`

**Step 3: Write the implementation**

```python
# src/email.py
from src.alerts import AlertResult


def format_alert_email(
    alerts: list[AlertResult],
    api_error: str | None = None,
) -> tuple[str, str]:
    """Format alert data into an email subject and plain-text body."""
    if api_error:
        subject = "Litter Robot Monitor: Unable to check status"
        body = (
            "The Litter Robot monitor was unable to check your robot's status.\n\n"
            f"Error: {api_error}\n\n"
            "Please verify your Whisker credentials and network connectivity."
        )
        return subject, body

    robot_names = ", ".join(a.robot_name for a in alerts)
    subject = f"Litter Robot Alert: {robot_names}"

    sections = []
    for alert in alerts:
        last_cycle = (
            alert.last_cycle_time.strftime("%Y-%m-%d %H:%M UTC")
            if alert.last_cycle_time
            else "Unknown"
        )
        sections.append(
            f"Robot: {alert.robot_name}\n"
            f"Status: {alert.status}\n"
            f"Problem: {alert.reason}\n"
            f"Last cycle: {last_cycle}"
        )

    body = "\n\n---\n\n".join(sections)
    return subject, body
```

**Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/test_email.py -v`
Expected: All 7 tests PASS.

**Step 5: Commit**

```bash
git add src/email.py tests/test_email.py
git commit -m "feat: add email formatting with tests"
```

---

### Task 4: Lambda Handler

**Files:**
- Create: `src/handler.py`
- Create: `tests/test_handler.py`

**Step 1: Write the failing tests**

```python
# tests/test_handler.py
import json
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.handler import handler


@pytest.fixture
def mock_ssm():
    with patch("src.handler.ssm") as mock:
        mock.get_parameter.side_effect = lambda Name, WithDecryption=False: {
            "/litter-robot/whisker-username": {
                "Parameter": {"Value": "user@example.com"}
            },
            "/litter-robot/whisker-password": {
                "Parameter": {"Value": "secret123"}
            },
            "/litter-robot/alert-email-from": {
                "Parameter": {"Value": "from@example.com"}
            },
            "/litter-robot/alert-email-to": {
                "Parameter": {"Value": "to@example.com"}
            },
        }[Name]
        yield mock


@pytest.fixture
def mock_ses():
    with patch("src.handler.ses") as mock:
        yield mock


@pytest.fixture
def mock_account():
    with patch("src.handler.Account") as MockAccount:
        account = AsyncMock()
        MockAccount.return_value = account

        robot = MagicMock()
        robot.name = "Living Room"
        robot.status_text = "Ready"
        robot.is_waste_drawer_full = False
        robot.is_online = True
        robot.last_seen = datetime.now(timezone.utc)

        now = datetime.now(timezone.utc)
        activity = MagicMock()
        activity.timestamp = now - timedelta(hours=2)
        activity.action = "Clean Cycle Complete"
        robot.get_activity_history = AsyncMock(return_value=[activity])

        account.robots = [robot]
        yield account, robot


class TestHandler:
    def test_healthy_robot_no_email(self, mock_ssm, mock_ses, mock_account):
        result = handler({}, {})
        assert result["statusCode"] == 200
        assert "no alerts" in result["body"].lower()
        mock_ses.send_email.assert_not_called()

    def test_offline_robot_sends_email(self, mock_ssm, mock_ses, mock_account):
        account, robot = mock_account
        robot.is_online = False
        robot.status_text = "Offline"

        result = handler({}, {})
        assert result["statusCode"] == 200
        mock_ses.send_email.assert_called_once()
        call_args = mock_ses.send_email.call_args
        assert "to@example.com" in call_args[1]["Destination"]["ToAddresses"]

    def test_api_failure_sends_error_email(self, mock_ssm, mock_ses):
        with patch("src.handler.Account") as MockAccount:
            account = AsyncMock()
            account.connect.side_effect = Exception("Auth failed")
            MockAccount.return_value = account

            result = handler({}, {})
            assert result["statusCode"] == 200
            mock_ses.send_email.assert_called_once()
            body = mock_ses.send_email.call_args[1]["Message"]["Body"]["Text"]["Data"]
            assert "Auth failed" in body

    def test_api_failure_retries_once(self, mock_ssm, mock_ses):
        with patch("src.handler.Account") as MockAccount:
            account = AsyncMock()
            account.connect.side_effect = Exception("Timeout")
            MockAccount.return_value = account

            handler({}, {})
            assert account.connect.call_count == 2
```

**Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/test_handler.py -v`
Expected: FAIL — `ModuleNotFoundError`

**Step 3: Write the implementation**

```python
# src/handler.py
import asyncio
import logging

import boto3
from pylitterbot import Account

from src.alerts import evaluate_robot
from src.email import format_alert_email

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)

ssm = boto3.client("ssm")
ses = boto3.client("ses")


def _get_param(name: str, decrypt: bool = False) -> str:
    resp = ssm.get_parameter(Name=name, WithDecryption=decrypt)
    return resp["Parameter"]["Value"]


async def _check_robots() -> tuple[list, str | None]:
    """Connect to Whisker API and evaluate all robots. Returns (alerts, error)."""
    username = _get_param("/litter-robot/whisker-username", decrypt=True)
    password = _get_param("/litter-robot/whisker-password", decrypt=True)

    account = Account()
    try:
        await account.connect(username=username, password=password, load_robots=True)

        alerts = []
        for robot in account.robots:
            activities = await robot.get_activity_history(limit=100)
            result = evaluate_robot(robot, activities)
            if result is not None:
                alerts.append(result)

        return alerts, None
    finally:
        await account.disconnect()


def _send_email(subject: str, body: str) -> None:
    from_addr = _get_param("/litter-robot/alert-email-from")
    to_addr = _get_param("/litter-robot/alert-email-to")

    ses.send_email(
        Source=from_addr,
        Destination={"ToAddresses": [to_addr]},
        Message={
            "Subject": {"Data": subject},
            "Body": {"Text": {"Data": body}},
        },
    )


def handler(event, context):
    """Lambda entry point."""
    # Try up to 2 times
    last_error = None
    for attempt in range(2):
        try:
            alerts, error = asyncio.run(_check_robots())
            last_error = None
            break
        except Exception as e:
            logger.warning("Attempt %d failed: %s", attempt + 1, e)
            last_error = str(e)

    if last_error:
        subject, body = format_alert_email([], api_error=last_error)
        _send_email(subject, body)
        return {"statusCode": 200, "body": f"API error, alert sent: {last_error}"}

    if alerts:
        subject, body = format_alert_email(alerts)
        _send_email(subject, body)
        return {"statusCode": 200, "body": f"Alerts sent for {len(alerts)} robot(s)"}

    logger.info("All robots healthy, no alerts.")
    return {"statusCode": 200, "body": "No alerts, all robots healthy"}
```

**Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/test_handler.py -v`
Expected: All 4 tests PASS.

**Step 5: Commit**

```bash
git add src/handler.py tests/test_handler.py
git commit -m "feat: add Lambda handler with retry and email dispatch"
```

---

### Task 5: CDK Infrastructure

**Files:**
- Create: `cdk/__init__.py`
- Create: `cdk/app.py`
- Create: `cdk/stack.py`
- Create: `cdk.json`

**Step 1: Create cdk.json**

```json
{
  "app": "python3 cdk/app.py"
}
```

**Step 2: Create the CDK stack**

```python
# cdk/__init__.py
```

```python
# cdk/app.py
import aws_cdk as cdk

from stack import LitterRobotMonitorStack

app = cdk.App()
LitterRobotMonitorStack(app, "LitterRobotMonitorStack")
app.synth()
```

```python
# cdk/stack.py
from pathlib import Path

import aws_cdk as cdk
from aws_cdk import (
    Duration,
    Stack,
    aws_events as events,
    aws_events_targets as targets,
    aws_iam as iam,
    aws_lambda as lambda_,
)
from constructs import Construct

PROJECT_ROOT = Path(__file__).resolve().parent.parent


class LitterRobotMonitorStack(Stack):
    def __init__(self, scope: Construct, construct_id: str, **kwargs) -> None:
        super().__init__(scope, construct_id, **kwargs)

        fn = lambda_.Function(
            self,
            "MonitorFunction",
            runtime=lambda_.Runtime.PYTHON_3_12,
            handler="src.handler.handler",
            code=lambda_.Code.from_asset(
                str(PROJECT_ROOT),
                bundling=cdk.BundlingOptions(
                    image=lambda_.Runtime.PYTHON_3_12.bundling_image,
                    command=[
                        "bash", "-c",
                        "pip install -r requirements.txt -t /asset-output"
                        " && cp -r src /asset-output/src",
                    ],
                ),
            ),
            timeout=Duration.seconds(60),
            memory_size=256,
            environment={
                "POWERTOOLS_LOG_LEVEL": "INFO",
            },
        )

        fn.add_to_role_policy(
            iam.PolicyStatement(
                actions=["ssm:GetParameter"],
                resources=[
                    f"arn:aws:ssm:{self.region}:{self.account}:parameter/litter-robot/*"
                ],
            )
        )

        fn.add_to_role_policy(
            iam.PolicyStatement(
                actions=["ses:SendEmail"],
                resources=["*"],
            )
        )

        events.Rule(
            self,
            "ScheduleRule",
            schedule=events.Schedule.rate(Duration.hours(6)),
            targets=[targets.LambdaFunction(fn)],
        )
```

**Step 3: Verify CDK synth works**

Run: `cd /home/bryan/Github/litter-robot-api && source .venv/bin/activate && cdk synth --no-staging 2>&1 | head -20`
Expected: CloudFormation template YAML output (or a clear error if AWS credentials aren't configured — that's fine at this stage).

**Step 4: Commit**

```bash
git add cdk/ cdk.json
git commit -m "feat: add CDK infrastructure for Lambda, EventBridge, IAM"
```

---

### Task 6: Deployment Documentation

**Files:**
- Create: `README.md`

**Step 1: Write README**

```markdown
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
```

**Step 2: Commit**

```bash
git add README.md
git commit -m "docs: add README with setup and deployment instructions"
```

---

Plan complete and saved to `docs/plans/2026-03-06-litter-robot-monitor-plan.md`. Two execution options:

**1. Subagent-Driven (this session)** — I dispatch a fresh subagent per task, review between tasks, fast iteration

**2. Parallel Session (separate)** — Open a new session with executing-plans, batch execution with checkpoints

Which approach?