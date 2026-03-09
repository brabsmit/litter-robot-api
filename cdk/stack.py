import subprocess
from pathlib import Path

import aws_cdk as cdk
import jsii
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


@jsii.implements(cdk.ILocalBundling)
class LocalPythonBundling:
    def try_bundle(self, output_dir: str, *, image, command=None, **kwargs) -> bool:
        subprocess.run(
            ["bash", "-c",
             f"pip install -r requirements.txt -t {output_dir}"
             f" --platform manylinux2014_x86_64 --implementation cp"
             f" --python-version 3.12 --only-binary=:all:"
             f" && cp -r src {output_dir}/src"],
            cwd=str(PROJECT_ROOT),
            check=True,
        )
        return True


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
                    local=LocalPythonBundling(),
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
            schedule=events.Schedule.rate(Duration.hours(3)),
            targets=[targets.LambdaFunction(fn)],
        )
