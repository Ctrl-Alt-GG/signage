"""Upstream clients used for both the display and the admin status report."""

from signage.integrations.base import IntegrationClient
from signage.integrations.bracket import BracketClient
from signage.integrations.projectile import ProjectileClient
from signage.integrations.streams import StreamsClient
from signage.models import Integration

CLIENTS: dict[str, type[IntegrationClient]] = {
    Integration.Kind.PROJECTILE: ProjectileClient,
    Integration.Kind.BRACKET: BracketClient,
    Integration.Kind.STREAMS: StreamsClient,
}
