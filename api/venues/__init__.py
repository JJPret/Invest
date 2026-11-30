"""Venue configuration and request helpers shared by live and historical collection."""

from . import bybit, okx

VENUES = {venue.VENUE: venue for venue in (bybit, okx)}
