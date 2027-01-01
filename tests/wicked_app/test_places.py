import pytest

from app.wicked_app.places import CARD, LIST_SECONDS, LISTS, PICKUPS, PlaceOwners, card_scale, place_on_screen


SCREENS = {"1080p": (0, 0, 1920, 1080), "1440p": (0, 0, 2560, 1440), "4K": (0, 0, 3840, 2160), "ultrawide": (0, 0, 3440, 1440)}


@pytest.mark.parametrize("area", SCREENS.values(), ids=SCREENS)
def test_the_highest_picture_stays_in_its_place_at_its_own_edge(area):
    scale = card_scale(area)
    _left, _top, right, _bottom = area

    def edges(place):
        width, height = round(432 * scale), round(place.height * scale)
        across, down = place_on_screen(place, area, (width, height))
        return across, down, across + width, down + height

    assert edges(LISTS)[:2] == (round(24 * scale), round(250 * scale))
    assert edges(LISTS)[3] == pytest.approx(800 * scale, abs=1)
    for place, top, bottom in ((CARD, 230, 820), (PICKUPS, 840, 1040)):
        assert edges(place)[2] == right - round(24 * scale)
        assert (edges(place)[1], edges(place)[3]) == (pytest.approx(top * scale, abs=1), pytest.approx(bottom * scale, abs=1))
    assert edges(CARD)[3] < edges(PICKUPS)[1]


def test_a_small_picture_starts_at_the_top_and_a_pickup_stands_at_the_bottom():
    window = (100, 50, 2020, 1130)  # a game in a window that is not in the corner

    assert place_on_screen(LISTS, window, (432, 100)) == (124, 300)
    assert place_on_screen(CARD, window, (368, 100)) == (1628, 280)
    assert place_on_screen(PICKUPS, window, (432, 50)) == (1564, 1040)


@pytest.fixture
def clock():
    return [0.0]


@pytest.fixture
def owners(clock):
    return PlaceOwners(lambda: clock[0])


def test_a_list_and_the_card_share_the_screen_in_the_world_and_one_place_in_a_shop(owners):
    owners.open("shops", LISTS)
    owners.open("item", CARD)
    assert (owners.is_open("shops"), owners.is_open("item")) == (True, True)

    owners.set_lists_place(CARD)
    assert (owners.is_open("shops"), owners.is_open("item")) == (False, True)
    owners.open("build", LISTS)
    assert (owners.is_open("build"), owners.is_open("item")) == (True, False)
    assert owners.place_now(LISTS) == CARD


def test_a_key_takes_the_place_from_what_comes_by_itself_and_gives_it_back(owners):
    owners.open("shops", LISTS)
    assert not owners.is_taken(CARD)
    owners.set_lists_place(CARD)
    assert owners.is_taken(CARD)
    owners.toggle("shops", LISTS)
    assert not owners.is_taken(CARD)


def test_a_list_closes_after_its_time_in_the_world_but_not_in_a_shop(owners, clock):
    def is_open_after(seconds):
        clock[0] += seconds
        owners.close_old_list("shops")
        return owners.is_open("shops")

    owners.open("shops", LISTS)
    assert is_open_after(LIST_SECONDS - 1)
    owners.set_lists_place(CARD)
    assert is_open_after(LIST_SECONDS * 10)
    owners.set_lists_place(LISTS)
    assert is_open_after(LIST_SECONDS - 1)
    assert not is_open_after(1)


def test_a_screen_without_room_closes_the_list_and_keeps_it_closed(owners):
    owners.open("shops", LISTS)
    owners.open("item", CARD)
    owners.set_lists_place(None)
    assert (owners.is_open("shops"), owners.is_open("item"), owners.place_now(LISTS)) == (False, True, None)

    owners.toggle("shops", LISTS)
    assert (owners.is_open("shops"), owners.is_open("item")) == (False, True)
    owners.set_lists_place(LISTS)
    owners.toggle("shops", LISTS)
    assert owners.is_open("shops")


def test_a_change_is_told_once(owners):
    told = []
    owners.tell_change = lambda: told.append(True)

    owners.toggle("item", CARD)
    owners.close("item")
    owners.close("item")
    assert len(told) == 2
