from __future__ import annotations


FINLEY = "Finley"
FINLEY_PLACE = "finley-place"
IS_THERE = 2
# One activity per place. The scenes of the game tell the area, and only the first spot is looked up on the map.
PLACES = {
    4426893602374120126: "Marin Woods, at the river west of the Sacrament bridge",
    3160368793083571026: "Orban Glades",
    2771703649680397047: "Mariner's Keep",
    2898907770652621118: "Lowland Meadows",
    376548066159491217: "The Shallows, in the cellar of a tower",
    2267560322600029653: "the Black Trench",
    1289118062804936934: "Nameless Pass",
}


def finley_place(activity_statuses: dict[int, int]) -> str:
    """Where Finley is in this save. Without one clear place, the app says nothing."""
    found = [place for activity, place in PLACES.items() if activity_statuses.get(activity) == IS_THERE]
    return f"Last save: {FINLEY} is in {found[0]}." if len(found) == 1 else ""
