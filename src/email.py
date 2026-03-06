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
