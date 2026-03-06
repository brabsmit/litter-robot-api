import aws_cdk as cdk

from stack import LitterRobotMonitorStack

app = cdk.App()
LitterRobotMonitorStack(app, "LitterRobotMonitorStack")
app.synth()
