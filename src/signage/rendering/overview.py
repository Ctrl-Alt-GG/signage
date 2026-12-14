"""Admin overview of active screens, all at the same instant."""

from datetime import datetime

from signage.integrations.registry import CLIENTS
from signage.links import display_url
from signage.models import Phase, Screen
from signage.rendering.bundle import RenderContext, build_bundle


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
    return {
        "event": context.event,
        "phase": context.phase,
        "phases": Phase.objects.order_by("order"),
        "screens": rows,
        "integrations": [CLIENTS[row.kind](row).status() for row in context.integrations.values()],
    }
