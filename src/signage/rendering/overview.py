"""Admin overview of active screens, all at the same instant."""

from datetime import datetime

from signage.integrations.registry import CLIENTS
from signage.links import display_url
from signage.models import Event, Phase, Screen
from signage.rendering.bundle import RenderContext, build_bundle
from signage.rendering.placeholders import UNRESOLVED_MARKER


def _setup_alerts(event: Event) -> list[str]:
    """Identify event fields still holding CHANGE-ME placeholders before the event starts."""
    checks = (
        ("Wi-Fi SSID", event.wifi_ssid),
        ("Wi-Fi password", "" if event.wifi_security == "nopass" else event.wifi_password),
        ("Assembly point (HU)", event.assembly_point_hu),
        ("Assembly point (EN)", event.assembly_point_en),
        ("Discord link", (event.links or {}).get("discord", "")),
    )
    return [label for label, value in checks if value and UNRESOLVED_MARKER in value]


def overview_data(now: datetime) -> dict:
    context = RenderContext.load(now)
    screens = list(Screen.objects.filter(enabled=True))
    if screens:
        context.preload_slides(screens)
    rows = []
    for screen in screens:
        bundle = build_bundle(screen, now, context=context)
        rows.append(
            {
                "screen": screen,
                "url": display_url(screen.slug),
                "passes": len(bundle["passes"]),
                "warnings": bundle["warnings"],
                "announcements": bundle["announcements"],
            }
        )
    integrations = []
    for row in context.integrations.values():
        integrations.append({"row": row, **CLIENTS[row.kind](row).status()})
    return {
        "event": context.event,
        "phase": context.phase,
        "phases": Phase.objects.order_by("order"),
        "screens": rows,
        "active_announcements": context.announcements(),
        "setup_alerts": _setup_alerts(context.event),
        "integrations": integrations,
    }
