"""Where an event is: venue names from the alias list, places in Oman from the place list, and the region.

Both lists live in sources.json ("venue_aliases", "places"); the rules here only match names, they never guess.
"""

from .text import count_words, has_word, mentions_place


def canonical_venue(text, aliases):
    """The venue's canonical name from the alias list, when the text names it or one of its aliases, or "".
    canonical_venue("held at OCEC", aliases) → "Oman Convention & Exhibition Centre"."""
    for name, words in (aliases or {}).items():
        if has_word(text, [name] + list(words)):
            return name
    return ""


def place_of(text, places):
    """The place from the place list that a text names (English whole words; Arabic with a one-letter prefix
    such as بـ / و / لـ / فـ allowed, never inside another word). A specific place wins over a busy city.
    Matching uses each place's "aliases" only; its "wilayat" field is information for people editing the list."""
    named = [place for place in places or [] if mentions_place(text, place["aliases"])]
    # a specific place beats a busy city: "MUSCAT: … the Wilayat of Al Awabi" is about Al Awabi
    # …and a neighbourhood beats the city it is in: "Qurum Beach, Muscat" is in Qurum
    return next((p for p in named if not p.get("busy")),
                next((p for p in named if p["name"] != p.get("governorate")), named[0] if named else None))


def region(event, regions, places=None):
    """"Oman", "GCC", … from the region word lists, "Oman" for a place on the place list, else "Other" (a place we
    do not know) or "Unknown" (no place at all)."""
    text = f"{event.city} {event.venue} {event.title}"
    for name, words in regions.items():
        if count_words(words, text):
            return name
    if place_of(text, places):
        return "Oman"                                  # a wilayat or village on the place list
    return "Other" if (event.city or event.venue) else "Unknown"


def locate(events, places):
    """A record with no city takes the place its title or description names."""
    for ev in events:
        if not ev.city:
            # the venue and title say where it is; the description only when they do not (IRONMAN's description
            # mentions Barka, but its venue is Qurum Beach)
            place = place_of(f"{ev.title} {ev.venue}", places) or place_of(ev.description, places)
            if place:
                ev.city = place["name"]
    return events
