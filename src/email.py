from src.alerts import AlertResult, PetAlertResult


def format_alert_email(
    alerts: list[AlertResult],
    api_error: str | None = None,
    pet_alerts: list[PetAlertResult] | None = None,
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

    pet_alerts = pet_alerts or []
    sections = []

    # Robot alert sections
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

    # Pet alert sections
    for pet_alert in pet_alerts:
        hours_display = (
            f"{pet_alert.hours_since_last_visit}"
            if pet_alert.hours_since_last_visit >= 0
            else "Unknown"
        )
        sections.append(
            f"Cat: {pet_alert.pet_name}\n"
            f"Tier: {pet_alert.tier}\n"
            f"Problem: {pet_alert.reason}\n"
            f"Hours since last visit: {hours_display}\n"
            f"Visits (24h): {pet_alert.visits_24h}\n"
            f"Avg daily visits (7d): {pet_alert.avg_daily_visits_7d}"
        )

    # Determine subject based on highest severity
    has_urgent = any(pa.tier == "URGENT" for pa in pet_alerts)

    if has_urgent:
        pet_names = ", ".join(
            pa.pet_name for pa in pet_alerts if pa.tier == "URGENT"
        )
        subject = f"URGENT Litter Robot Alert: {pet_names}"
    elif pet_alerts and not alerts:
        pet_names = ", ".join(pa.pet_name for pa in pet_alerts)
        subject = f"Litter Robot Warning: {pet_names}"
    elif pet_alerts and alerts:
        robot_names = ", ".join(a.robot_name for a in alerts)
        pet_names = ", ".join(pa.pet_name for pa in pet_alerts)
        subject = f"Litter Robot Warning: {robot_names}, {pet_names}"
    else:
        robot_names = ", ".join(a.robot_name for a in alerts)
        subject = f"Litter Robot Alert: {robot_names}"

    body = "\n\n---\n\n".join(sections)
    return subject, body
