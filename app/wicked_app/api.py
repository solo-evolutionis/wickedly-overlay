from __future__ import annotations

import sys
import time
from contextlib import asynccontextmanager, closing, contextmanager
from email.message import Message
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any, Callable, Iterator, Literal
import threading

from fastapi import FastAPI, File, HTTPException, UploadFile
from pydantic import BaseModel, Field
from fastapi.responses import FileResponse
from fastapi.concurrency import run_in_threadpool
from fastapi.staticfiles import StaticFiles

from .activities import replace_activities
from .app_update import AppUpdate
from .database import (
    clear_game_catalogue_snapshot,
    is_option_on,
    set_option,
    record_game_build,
    recorded_game_build,
    connect_database,
    initialize_database,
    upsert_catalogue_item,
    item_sources,
    known_value,
    replace_character_classes,
    replace_item_sources,
    replace_merchant_sources,
    set_known_value,
)
from .local_only import LocalOnly
from .lookup import enchantment_labels, lookup
from .file_safety import safe_relative_name
from .planner_link import read_planner_link
from .pickups import PickupOverlay, Pickups
from .places import PlaceOwners
from .player_items import merchant_pictures, player_items
from .save_import import (
    SAVE_IMPORT_MAX_BYTES,
    UnreadableSave,
    import_save_files,
    keep_only_new_copies,
    remove_new_copies,
)
from .game_build import detect_save_build, find_bundles, installed_build_number, installed_bundle_dir
from .save_scan import list_save_candidates, select_latest_save_files
from .settings import AppSettings, project_root
from .screen_watch import ON_SCREENS, ScreenWatch
from .storage import ensure_storage, remove_files_of_version_1
from .updates import Updates
from .class_weapons import weapons_by_class
from .builds import TRAIT_NAMES, activate_build, build_advice, class_progress, delete_build, list_builds, name_parts, part_facts, save_build, wearable_items
from .donors import donors_by_effect
from .equipment import SLOT_FLAGS
from .finley import FINLEY, FINLEY_PLACE
from .game_rules import REQUIRED_LEVEL, GameRules, add_game_rules, read_game_rules
from .item_sources import ItemSources, source_rows
from .highlights import OPTION_PREFIX, REASONS, item_answers
from .item_card import ItemCard, ScreenReader
from .key_lists import KeyList, ListSteps, build_list_content, shop_list_content
from .unity_catalogue import extract_unity_qdb_catalogue


WEB_ROOT = Path(__file__).resolve().parent / "web"
UPLOAD_CHUNK_SIZE = 1024 * 1024


class SelectedImportRequest(BaseModel):
    characterPath: str | None = None
    realmPath: str | None = None


class BuildPart(BaseModel):
    id: str = ""
    name: str


class BuildEffect(BaseModel):
    key: str
    label: str


class BuildPiece(BaseModel):
    slot: Literal[tuple(SLOT_FLAGS)]
    catalogueId: str | None = None
    name: str = ""
    image: str | None = None
    rarity: Literal["any", "common", "magical", "plagued", "legendary"] = "magical"
    effects: list[BuildEffect] = []
    gems: list[BuildPart] = []
    runes: list[BuildPart] = []


class BuildRequest(BaseModel):
    id: int | None = None
    name: str = Field(min_length=1, max_length=80)
    pieces: list[BuildPiece] = []
    traits: list[BuildPart] = []


class PlannerLinkRequest(BaseModel):
    link: str


class OverlayRequest(BaseModel):
    option: Literal[("pickup-cards", "shop-list", "build-list", "item-card", "shop-highlights", *(OPTION_PREFIX + name for name in REASONS))]
    on: bool


REVALIDATE = {"Cache-Control": "no-cache"}


class FreshStaticFiles(StaticFiles):
    # The page is made of small modules, so an old one from the browser cache would break it after an update.
    def file_response(self, *args: Any, **kwargs: Any) -> Any:
        response = super().file_response(*args, **kwargs)
        response.headers.update(REVALIDATE)
        return response


CATALOGUE_FORMAT = 12  # raise this when the app reads more from the game, so every catalogue is built again
STEAM_QUIET_SECONDS = 60


def _is_unsafe_manual_upload_filename(filename: str) -> bool:
    return (
        not filename
        or "/" in filename
        or "\\" in filename
        or Path(filename).is_absolute()
        or ".." in Path(filename).parts
    )


def _content_disposition_filename(content_disposition: str) -> str:
    message = Message()
    message["content-disposition"] = content_disposition
    params = dict(message.get_params(header="content-disposition")[1:])
    return params.get("filename", "")


def _can_draw() -> bool:
    from . import overlay  # needs Windows

    return overlay.draw_in_window is not None or any(path.is_file() for path in overlay.EDGE_PATHS)


def create_app(
    settings: AppSettings | None = None,
    *,
    follow_game: bool = False,
    overlay_address: str | None = None,
    restart: Callable[[], None] | None = None,
    show_window: Callable[[], None] | None = None,
) -> FastAPI:
    app_settings = settings or AppSettings.from_env()
    paths = ensure_storage(app_settings)
    remove_files_of_version_1(paths)
    connection = connect_database(paths.database)
    initialize_database(connection)
    database_lock = threading.RLock()

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        if follow_game:
            updates.start()
            app_update.check_in_background()
        for part in overlay_parts:
            part.start()
        if overlay_parts:
            list_steps.start()
        yield
        updates.stop()
        list_steps.stop()
        for part in overlay_parts:
            part.stop()

    app = FastAPI(title="Wickedly Overlay", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(LocalOnly)
    app_update = AppUpdate(project_root(), restart)
    app.state.settings = app_settings
    app.state.storage = paths
    app.state.database = connection
    app.state.database_lock = database_lock
    app.state.route_cache = {}

    def _invalidate_route_cache() -> None:
        app.state.route_cache = {}

    def _cached_db_payload(cache_name: str, cache_key: tuple[object, ...], loader) -> dict[str, object]:
        with database_lock:
            bucket = app.state.route_cache.setdefault(cache_name, {})
            cached = bucket.get(cache_key)
            if isinstance(cached, dict):
                return cached
            payload = loader()
            bucket[cache_key] = payload
            return payload

    def latest_save_build_or_error() -> Path:
        if app_settings.save_root is None:
            raise HTTPException(status_code=404, detail="Save root is not configured")
        build = detect_save_build(app_settings.save_root, installed_build_number(app_settings.game_install))
        if build is None:
            raise HTTPException(status_code=404, detail="No numeric save build directory found")
        return build

    def selected_import_paths_or_error(request: SelectedImportRequest) -> list[Path]:
        build = latest_save_build_or_error()
        candidates = list_save_candidates(build)
        allowed_paths = {str(candidate.path.resolve()): candidate.path for candidate in candidates}
        selected: list[Path] = []
        for raw_path in (request.characterPath, request.realmPath):
            if not raw_path:
                continue
            resolved = str(Path(raw_path).expanduser().resolve())
            if resolved not in allowed_paths:
                raise HTTPException(status_code=400, detail=f"Selected save path is not in the active build: {raw_path}")
            selected.append(allowed_paths[resolved])
        if not selected:
            raise HTTPException(status_code=400, detail="Select at least one save file to import")
        return selected

    @app.get("/api/health")
    def health() -> dict[str, object]:
        return {"ok": True, "app": "wickedly-overlay"}

    @app.get("/api/status")
    def status() -> dict[str, object]:
        installed_build = installed_build_number(app_settings.game_install)
        with database_lock:
            catalogue_game_build = recorded_game_build(connection, "catalogue")
        warnings = []
        if None not in (installed_build, catalogue_game_build) and installed_build != catalogue_game_build:
            warnings.append(
                f"The catalogue is from game build {catalogue_game_build}, but build {installed_build} is installed. "
                "The app reads the game again by itself."
            )
        return {
            "dataRoot": str(paths.data_root),
            "gameInstall": str(app_settings.game_install),
            "gameBuild": installed_build,
            "catalogueBuild": catalogue_game_build,
            "warnings": warnings,
            "overlay": overlay_state(),
            "gameArt": (paths.assets / "ui" / "font-text.otf").is_file(),
            "saveRoot": str(app_settings.save_root) if app_settings.save_root else None,
        }

    @app.get("/api/player-items")
    def player_items_route() -> dict[str, object]:
        payload = _cached_db_payload("player-items", (), lambda: player_items(connection))
        merchants = {str(item["merchant"]) for item in payload["items"] if item["merchant"]}
        return {**payload, "pictures": merchant_pictures(paths.assets / "ui", merchants)}

    @app.get("/api/lookup")
    def lookup_route() -> dict[str, object]:
        return _cached_db_payload("lookup", (), lambda: lookup(connection))

    def read_cards() -> list[dict[str, Any]]:
        return _cached_db_payload("player-items", (), lambda: player_items(connection))["items"]

    def builds_payload(cards: list[dict[str, Any]]) -> dict[str, Any]:
        with database_lock:
            builds, classes = list_builds(connection), class_progress(connection)
            place = known_value(connection, FINLEY_PLACE)
        name_parts(builds, _cached_db_payload("enchantment-labels", (), lambda: enchantment_labels(connection)), classes)
        active = next((build for build in builds if build["active"]), None)
        wearable = {build["id"]: wearable_items(build, cards) for build in builds}
        protected = {card_id: build["name"] for build in builds if not build["active"] for card_id in wearable[build["id"]]}
        sources = ItemSources(_cached_db_payload("item-sources", (), lambda: item_sources(connection)), cards, {FINLEY: place})
        facts = _cached_db_payload("part-facts", (), lambda: part_facts(connection))
        weapons = _cached_db_payload("class-weapons", (), lambda: weapons_by_class(connection))
        advice = build_advice(active, cards, classes, protected, sources, facts, weapons) if active else None
        answers = item_answers(cards, advice, enabled_reasons())
        if advice:
            del advice["cards"]
        return {
            "builds": builds,
            "classes": classes,
            "advice": advice,
            "answers": answers,
            "donors": donors_by_effect(cards, set().union(*wearable.values())),
        }

    def changed_builds() -> dict[str, object]:
        draw_again()
        return builds_payload(read_cards())

    @app.get("/api/builds")
    def builds_route() -> dict[str, object]:
        return builds_payload(read_cards())

    @app.post("/api/builds")
    def save_build_route(request: BuildRequest) -> dict[str, object]:
        pieces = [piece.model_dump() for piece in request.pieces]
        traits = [trait.model_dump() for trait in request.traits]
        try:
            with database_lock:
                save_build(connection, request.name.strip(), pieces, traits, request.id)
        except LookupError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return changed_builds()

    @app.post("/api/builds/planner-link")
    def planner_link_route(request: PlannerLinkRequest) -> dict[str, object]:
        look = lookup_route()
        try:
            with database_lock:
                return read_planner_link(connection, look, request.link)
        except ValueError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error

    @app.post("/api/builds/{build_id}/activate")
    def activate_build_route(build_id: int) -> dict[str, object]:
        with database_lock:
            activate_build(connection, build_id)
        return changed_builds()

    @app.delete("/api/builds/{build_id}")
    def delete_build_route(build_id: int) -> dict[str, object]:
        with database_lock:
            delete_build(connection, build_id)
        return changed_builds()

    def read_game(writer) -> int:
        bundle_dir = installed_bundle_dir(app_settings.game_install)
        if "qdb" not in find_bundles(bundle_dir):
            raise HTTPException(status_code=409, detail=f"The item files of the game were not found in {bundle_dir}.")
        updates.progress = "Step 1 of 3: names and pictures"
        result = extract_unity_qdb_catalogue(
            bundle_dir,
            assets_root=paths.assets,
            replace_pictures=_has_older_pictures(),
        )
        if not result.items:
            raise HTTPException(
                status_code=409,
                detail=f"No game items were read, so the old list was kept. {'; '.join(result.gaps)}",
            )

        updates.progress = "Step 2 of 3: enchantment values"
        items = result.items
        rules = GameRules()
        try:
            if found := read_game_rules(app_settings.game_install):
                items, rules = add_game_rules(items, found, result.modifier_templates), found
        except Exception as error:  # a new game build can change the format; names and pictures still work
            print(f"Enchantment values could not be read from quantumDatabase.bin ({error})")

        updates.progress = "Step 3 of 3: item list"
        clear_game_catalogue_snapshot(writer)
        for item in items:
            upsert_catalogue_item(writer, item)
        replace_merchant_sources(writer, result.activity_names, rules.trade_costs, rules.first_talks)
        replace_activities(writer, result.activities)
        replace_character_classes(writer, result.class_names, rules.character_classes)
        set_known_value(writer, TRAIT_NAMES, result.trait_names)
        game_build = installed_build_number(app_settings.game_install)
        replace_item_sources(writer, source_rows(rules, items, result.activity_names, game_build))
        set_known_value(writer, REQUIRED_LEVEL, rules.curves.get(REQUIRED_LEVEL))
        record_game_build(writer, "catalogue", game_build)
        record_game_build(writer, "catalogue-format", CATALOGUE_FORMAT)
        return len(items)

    @contextmanager
    def _write() -> Iterator[Any]:
        """One update on its own connection, so the pages keep the old data until the new data is complete."""
        with closing(connect_database(paths.database)) as writer, writer.all_or_nothing():
            yield writer
        with database_lock:
            _invalidate_route_cache()
        screen_watch.save_was_read()  # it keeps the cards until they change

    def _has_older_pictures() -> bool:
        with database_lock:
            catalogue_build, catalogue_format = (recorded_game_build(connection, subject) for subject in ("catalogue", "catalogue-format"))
        newest = (installed_build_number(app_settings.game_install), CATALOGUE_FORMAT)
        return catalogue_build is not None and (catalogue_build, catalogue_format) != newest

    def newest_saves() -> list[Path]:
        if app_settings.save_root is None:
            return []
        build = detect_save_build(app_settings.save_root, installed_build_number(app_settings.game_install))
        if build is None:
            return []
        selected = select_latest_save_files(build)
        return [path for path in (selected.character, selected.realm) if path is not None]

    def import_saves(writer, files: list[Path]) -> dict[str, object]:
        return import_save_files(writer, paths.imports, files, game_install=app_settings.game_install)

    def refresh_game() -> dict[str, object]:
        copies, warnings = [], []
        with _write() as writer:
            items = read_game(writer)
            if files := updates.saves() or newest_saves():
                try:
                    copies = import_saves(writer, files)["copied"]
                except UnreadableSave as error:
                    warnings.append(str(error))
        keep_only_new_copies(copies)
        return {"items": items, "warnings": warnings}

    def read_followed_saves(files: list[Path]) -> None:
        with _write() as writer:
            had_items = writer.execute("select 1 from owned_items limit 1").fetchone()
            copies = import_saves(writer, files)["copied"]
            if had_items and any(copy["decodedItems"] == 0 for copy in copies):
                remove_new_copies(copies)
                raise ValueError("the save has no readable items")
        keep_only_new_copies(copies)
        for part in overlay_parts:
            part.save_was_read()

    pickups = Pickups()

    def cards_and_answers() -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]:
        cards = read_cards()
        return cards, builds_payload(cards)["answers"]

    def read_items_on_screens() -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]:
        cards, answers = cards_and_answers()
        shown = [card for card in cards if card["place"] in ON_SCREENS]
        return shown, {card["key"]: answers[card["key"]] for card in shown}

    def read_shop_list() -> str:
        cards = read_cards()
        payload = builds_payload(cards)
        return shop_list_content(cards, payload["answers"], payload["advice"] is not None)

    def read_build_list() -> str:
        cards = read_cards()
        payload = builds_payload(cards)
        active = next((build for build in payload["builds"] if build["active"]), None)
        return build_list_content(active, payload["advice"], cards, payload["classes"], payload["answers"])

    def find_pickups() -> tuple[list[str], list[str]]:
        found = pickups.find(*cards_and_answers())
        return found if is_overlay_option_on("pickup-cards") else ([], [])

    def enabled_reasons() -> set[str]:
        with database_lock:
            return {name for name, (_label, starts_on) in REASONS.items() if is_option_on(connection, OPTION_PREFIX + name, starts_on)}

    def is_overlay_option_on(name: str) -> bool:
        with database_lock:
            return is_option_on(connection, name)

    is_overlay_possible = overlay_address is not None and sys.platform == "win32"
    pickup_overlay = PickupOverlay(find_pickups=find_pickups, address=overlay_address or "", work_dir=paths.scratch / "overlay")
    owners = PlaceOwners()

    def keys_on() -> list[bool]:
        return [part.is_on for part in (shop_list, build_list, item_card)]

    shop_list = KeyList(
        name="shop list",
        query="list=1",
        make_key=lambda overlay: overlay.HotKey(overlay.VK_F7),
        taken_message="Another program uses F7. The controller buttons still work.",
        owners=owners,
        read_content=lambda: (keys_on(), read_shop_list()),
        is_on=is_overlay_option_on("shop-list"),
        address=overlay_address or "",
        work_dir=paths.scratch / "shop-list",
    )
    build_list = KeyList(
        name="build list",
        query="build=1",
        make_key=lambda overlay: overlay.HotKey(overlay.VK_F8),
        taken_message="Another program uses F8.",
        owners=owners,
        read_content=lambda: (keys_on(), read_build_list()),
        is_on=is_overlay_option_on("build-list"),
        address=overlay_address or "",
        work_dir=paths.scratch / "build-list",
    )
    screen_reader = ScreenReader()
    item_card = ItemCard(
        read_cards=read_cards,
        read_answers=lambda: cards_and_answers()[1],
        reader=screen_reader,
        owners=owners,
        is_on=is_overlay_option_on("item-card"),
        address=overlay_address or "",
        work_dir=paths.scratch / "item-card",
    )
    screen_watch = ScreenWatch(
        read_cards=read_items_on_screens,
        read_keys=keys_on,
        reader=screen_reader,
        owners=owners,
        assets=paths.data_root,
        is_on=is_overlay_option_on("shop-highlights"),
        address=overlay_address or "",
        work_dir=paths.scratch / "shop-watch",
    )
    switched_parts = {"shop-list": shop_list, "build-list": build_list, "item-card": item_card, "shop-highlights": screen_watch}
    owners.tell_change = screen_watch.owners_changed
    list_steps = ListSteps((shop_list, build_list))
    overlay_parts = (pickup_overlay, *switched_parts.values()) if is_overlay_possible else ()

    def draw_again() -> None:
        for part in switched_parts.values():
            part.save_was_read()

    def overlay_state() -> dict[str, object]:
        enabled = enabled_reasons()
        return {
            "highlights": [{"option": OPTION_PREFIX + name, "label": label, "on": name in enabled} for name, (label, _starts_on) in REASONS.items()],
            "possible": is_overlay_possible,
            "canDraw": is_overlay_possible and _can_draw(),
            "pickupCards": {"on": is_overlay_option_on("pickup-cards"), "error": pickup_overlay.error},
            "shopList": {"on": shop_list.is_on, "error": shop_list.error},
            "buildList": {"on": build_list.is_on, "error": build_list.error},
            "itemCard": {"on": item_card.is_on, "error": item_card.error},
            "shopHighlights": {"on": screen_watch.is_on, "error": screen_watch.error},
        }

    def outdated_game() -> object | None:
        installed_build = installed_build_number(app_settings.game_install)
        with database_lock:
            known = [recorded_game_build(connection, subject) for subject in ("catalogue", "catalogue-format")]
        if installed_build is None or known == [installed_build, CATALOGUE_FORMAT]:
            return None
        changes = [path.stat().st_mtime for path in find_bundles(installed_bundle_dir(app_settings.game_install)).values()]
        is_steam_done = bool(changes) and time.time() - max(changes) > STEAM_QUIET_SECONDS
        return (installed_build, max(changes)) if is_steam_done else None

    def run_import(files: list[Path]) -> dict[str, object]:
        def work() -> dict[str, object]:
            with _write() as writer:
                payload = import_saves(writer, files)
            keep_only_new_copies(payload["copied"])
            return payload

        try:
            return updates.run("save", work)
        except UnreadableSave as error:
            raise HTTPException(status_code=422, detail=str(error)) from error

    updates = Updates(
        outdated_game=outdated_game,
        newest_saves=newest_saves,
        read_game=refresh_game,
        read_saves=read_followed_saves,
    )

    @app.get("/api/updates")
    def updates_route() -> dict[str, object]:
        return updates.as_api_dict()

    @app.get("/api/app")
    def app_route() -> dict[str, object]:
        return app_update.as_api_dict()

    @app.post("/api/app/check")
    def app_check_route() -> dict[str, object]:
        app_update.check()
        return app_update.as_api_dict()

    @app.post("/api/app/show")
    def app_show_route() -> dict[str, object]:
        if show_window is None:
            raise HTTPException(status_code=409, detail="The app runs without its own window.")
        show_window()
        return {"shown": True}

    @app.post("/api/app/update")
    def app_install_route() -> dict[str, object]:
        try:
            app_update.install()
        except ValueError as error:
            raise HTTPException(status_code=409, detail=str(error)) from error
        return {"restarts": app_update.as_api_dict()["restarts"]}

    @app.post("/api/updates/game")
    def updates_game() -> dict[str, object]:
        return updates.run("game", refresh_game)

    @app.post("/api/overlay")
    def set_overlay_route(request: OverlayRequest) -> dict[str, object]:
        with database_lock:
            set_option(connection, request.option, request.on)
        if part := switched_parts.get(request.option):
            part.is_on = request.on
        draw_again()  # a reason can change what they all show
        return overlay_state()

    @app.post("/api/overlay/example")
    def overlay_example_route() -> dict[str, object]:
        if not is_overlay_possible:
            raise HTTPException(status_code=409, detail="Cards over the game need Windows and the normal start of the app.")
        pickup_overlay.show_example()
        return overlay_state()

    @app.get("/api/saves/candidates")
    def save_candidates() -> dict[str, object]:
        build = latest_save_build_or_error()
        selected = select_latest_save_files(build)
        return {
            "selected": {
                "characterPath": str(selected.character) if selected.character else None,
                "realmPath": str(selected.realm) if selected.realm else None,
            },
            "candidates": [candidate.as_api_dict() for candidate in list_save_candidates(build)],
        }

    @app.post("/api/imports/select")
    def imports_select(request: SelectedImportRequest) -> dict[str, object]:
        files = selected_import_paths_or_error(request)
        payload = run_import(files)
        updates.follow(files)
        return payload

    @app.post("/api/imports/auto")
    def imports_auto() -> dict[str, object]:
        latest_save_build_or_error()
        files = newest_saves()
        if not files:
            raise HTTPException(status_code=400, detail="No current character or realm save files found")
        payload = run_import(files)
        updates.follow(None)
        return payload

    @app.post("/api/imports/manual")
    async def imports_manual(files: list[UploadFile] = File(...)) -> dict[str, object]:
        if not files:
            raise HTTPException(status_code=400, detail="Upload at least one save file")
        for upload in files:
            filename = upload.filename or ""
            raw_filename = _content_disposition_filename(upload.headers.get("content-disposition", ""))
            if _is_unsafe_manual_upload_filename(filename) or _is_unsafe_manual_upload_filename(raw_filename):
                raise HTTPException(status_code=400, detail=f"Manual save uploads must use a plain filename: {filename}")
            if Path(filename).suffix.lower() != ".cerimal":
                raise HTTPException(status_code=400, detail=f"Manual save uploads must use a .cerimal filename: {filename}")
            if "accountsettings" in filename.lower():
                raise HTTPException(status_code=400, detail="AccountSettings has no items. Choose a Character or Realm file.")

        with TemporaryDirectory(prefix="upload-", dir=paths.scratch) as scratch_dir:
            scratch_files: list[Path] = []
            for index, upload in enumerate(files, start=1):
                scratch_name = f"{index:03d}-{safe_relative_name(Path(upload.filename or 'uploaded-save.cerimal'))}"
                scratch_path = Path(scratch_dir) / scratch_name
                bytes_written = 0
                with scratch_path.open("wb") as target:
                    while chunk := await upload.read(UPLOAD_CHUNK_SIZE):
                        bytes_written += len(chunk)
                        if bytes_written > SAVE_IMPORT_MAX_BYTES:
                            raise HTTPException(status_code=413, detail="Manual save uploads must be 25 MB or smaller")
                        target.write(chunk)
                scratch_files.append(scratch_path)

            payload = await run_in_threadpool(run_import, scratch_files)
        updates.follow([])
        return payload

    def close_database() -> None:
        with database_lock:
            connection.close()

    app.router.on_shutdown.append(close_database)

    app.mount("/static", FreshStaticFiles(directory=WEB_ROOT), name="static")
    app.mount("/assets", StaticFiles(directory=paths.assets), name="assets")

    @app.get("/overlay")
    def overlay_page() -> FileResponse:
        return FileResponse(WEB_ROOT / "overlay.html", headers=REVALIDATE)

    @app.get("/")
    def index() -> FileResponse:
        return FileResponse(WEB_ROOT / "index.html", headers=REVALIDATE)

    return app
