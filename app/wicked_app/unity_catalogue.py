from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .activities import area_of, goal_of
from .game_build import BUNDLE_PATTERNS, find_bundles
from .game_ui import PictureWriter, export_activity_picture, export_game_ui, export_merchant_faces
from .modifier_metadata import (
    classify_modifier_subtype,
    infer_value_kind,
    parse_value_range,
)


SLUG_TOKEN = re.compile(r"[^a-z0-9]+")
LOCALIZED_MESSAGE_CLASS = "Moon.Forsaken.LocalizedMessage"
ITEM_CLASSES = {
    "WeaponStaticDataAsset",
    "QuickItemDataAsset",
    "FoodItemDataAsset",
    "GenericItemDataAsset",
    "RecipeItemDataAsset",
    "EnchantGemItemDataAsset",
    "RingsDataAsset",
    "HeroRuneDataAsset",
    "SeedItemDataAsset",
    "ReadableItemDataAsset",
    "ThrowableItemDataAsset",
    "FuelItemDataAsset",
    "EquipmentManipulationItemDataAsset",
    "WateringCanToolItemDataAsset",
    "BodyDataAsset",
    "PantsDataAsset",
    "GlovesDataAsset",
    "HelmDataAsset",
    "GenericToolItemDataAsset",
    "HouseInventoryItemDataAsset",
    "FishItemDataAsset",
    "FertilizerItemDataAsset",
    "FarmPlotToolItemDataAsset",
    "PlagueCureItemDataAsset",
}
MODIFIER_CLASSES = {"ModifierDataAsset"}
ENCHANTMENT_CLASSES = {"EnchantmentDataAsset"}
ACTIVITY_CLASSES = {"ActivityDataAsset"}
CHARACTER_CLASS_CLASSES = {"CharacterClassDataAsset", "CharacterClassTraitDataAsset"}
TAG_PATTERN = re.compile(r"<[^>]+>|\[/?!?s?[A-Za-z]*\]|\[[A-Za-z0-9]+\]")
SPACE_PATTERN = re.compile(r"\s+")
CAMEL_BOUNDARY = re.compile(r"(?<=[a-z0-9])(?=[A-Z])")

READ_CLASSES = {
    *ITEM_CLASSES,
    *MODIFIER_CLASSES,
    *ENCHANTMENT_CLASSES,
    *ACTIVITY_CLASSES,
    *CHARACTER_CLASS_CLASSES,
}


def slugify(value: str) -> str:
    return SLUG_TOKEN.sub("-", value.lower()).strip("-") or "unknown"


@dataclass(frozen=True)
class UnityCatalogueResult:
    items: tuple[dict[str, object], ...]
    gaps: tuple[str, ...]
    modifier_templates: dict[int, str] = field(default_factory=dict)
    activity_names: dict[int, str] = field(default_factory=dict)
    activities: dict[int, dict[str, str | None]] = field(default_factory=dict)
    class_names: dict[int, str] = field(default_factory=dict)
    trait_names: dict[str, str] = field(default_factory=dict)


def _ref_path_id(value: Any) -> int | None:
    if isinstance(value, dict):
        path_id = value.get("m_PathID")
        return int(path_id) if path_id else None
    return None


def _asset_guid(tree: dict[str, Any]) -> str | None:
    value = tree.get("AssetGuid")
    if isinstance(value, dict) and value.get("Value"):
        return f"assetGuid:{value['Value']}"
    return None


def _message(messages: dict[int, dict[str, Any]], path_id: int | None) -> dict[str, Any]:
    if path_id is None:
        return {}
    return messages.get(path_id, {})


def clean_localized_template(value: str) -> str:
    cleaned = TAG_PATTERN.sub("", value)
    return SPACE_PATTERN.sub(" ", cleaned).strip()


def _unity_slug(value: str) -> str:
    return slugify(CAMEL_BOUNDARY.sub(" ", value))


def _dedupe(values: list[str]) -> list[str]:
    return list(dict.fromkeys(value for value in values if value))


def _category_for_item(script_class: str, localization_id: str) -> str | None:
    if script_class in {"BodyDataAsset", "PantsDataAsset", "GlovesDataAsset", "HelmDataAsset"}:
        return "armor"
    if script_class == "RingsDataAsset":
        return "rings"
    if script_class == "EnchantGemItemDataAsset":
        return "gems"
    if script_class == "QuickItemDataAsset":
        return "quick-items"
    if script_class == "FoodItemDataAsset":
        return "food"
    if script_class == "RecipeItemDataAsset":
        return "recipes"
    if script_class == "ThrowableItemDataAsset":
        return "throwable-items"
    if script_class == "FuelItemDataAsset":
        return "fuels"
    if script_class == "EquipmentManipulationItemDataAsset":
        return "embers"
    if script_class in {"GenericToolItemDataAsset", "WateringCanToolItemDataAsset", "FarmPlotToolItemDataAsset"}:
        return "tools"
    if script_class == "HouseInventoryItemDataAsset":
        return "house-items"
    if "items.gear.weapons." in localization_id:
        return "weapons"
    if "items.gear.offHands.shields." in localization_id:
        return "shields"
    if "items.gear.offHands.bows." in localization_id:
        return "quivers"
    if "items.keyItems." in localization_id:
        return "keys"
    if "items.questItems." in localization_id:
        return "quest-items"
    if "items.readableItems." in localization_id:
        return "other-items"
    if "items.gems." in localization_id:
        return "gems"
    if "items.runes." in localization_id:
        return "runes"
    if "items.farming.seeds." in localization_id:
        return "ingredients"
    if "items.projectiles." in localization_id:
        return "throwable-items"
    if "items.currency." in localization_id:
        return "embers"
    if "items.craftingMaterials." in localization_id:
        return "resources"
    if "items.upgradeMaterials." in localization_id:
        return "components"
    return "other-items"


def _subcategory_from_localization(localization_id: str) -> str | None:
    parts = localization_id.split(".")
    if len(parts) >= 6 and parts[:3] == ["items", "gear", "weapons"]:
        return " / ".join(parts[3:-2])
    if len(parts) >= 6 and parts[:3] == ["items", "gear", "armor"]:
        return " / ".join(parts[3:-2])
    if len(parts) >= 5 and parts[:3] == ["items", "gear", "offHands"]:
        return " / ".join(parts[3:-2])
    if len(parts) >= 4 and parts[0] == "items":
        return " / ".join(parts[1:-2]) or None
    return None


def normalize_unity_item_record(
    tree: dict[str, Any],
    *,
    script_class: str,
    messages: dict[int, dict[str, Any]],
    icon_path: str | None,
) -> dict[str, object] | None:
    name_msg = _message(messages, _ref_path_id(tree.get("ItemNameMsg")))
    description_msg = _message(messages, _ref_path_id(tree.get("DescriptionData", {}).get("Description")))
    display_name = str(name_msg.get("English") or tree.get("m_Name") or "").strip()
    if not display_name or display_name.startswith("<"):
        return None

    item_slug = slugify(display_name)
    name_id = str(name_msg.get("Id") or "")
    description_id = str(description_msg.get("Id") or "")
    description = clean_localized_template(str(description_msg.get("English") or ""))
    raw_identifiers = _dedupe(
        [
            str(tree.get("m_Name") or ""),
            item_slug,
            name_id,
            description_id,
            _asset_guid(tree) or "",
        ]
    )
    is_rune = script_class == "HeroRuneDataAsset"
    record_type = "rune" if is_rune else "item"
    category_slug = "runes" if is_rune else _category_for_item(script_class, name_id)
    return {
        "catalogue_id": f"local:item:{item_slug}",
        "record_type": record_type,
        "display_name": display_name,
        "category_slug": category_slug,
        "subcategory": _subcategory_from_localization(name_id),
        "item_type": script_class,
        "image_path": icon_path,
        "raw_identifiers": raw_identifiers,
        "modifier_data": {"description": description},
    }


def normalize_unity_modifier_record(
    tree: dict[str, Any],
    *,
    script_class: str,
    messages: dict[int, dict[str, Any]],
) -> dict[str, object] | None:
    description_msg = _message(messages, _ref_path_id(tree.get("DescriptionData", {}).get("Description")))
    template = clean_localized_template(str(description_msg.get("English") or ""))
    if not template:
        return None
    raw_name = str(tree.get("m_Name") or "").strip()
    slug = _unity_slug(raw_name or template)
    description_id = str(description_msg.get("Id") or "")
    raw_identifiers = _dedupe([raw_name, slug, description_id, _asset_guid(tree) or ""])
    modifier_subtype = classify_modifier_subtype(
        raw_name=raw_name,
        template=template,
        unity_class=script_class,
        category_slug=None,
        description_id=description_id,
    )
    return {
        "catalogue_id": f"local:modifier:{slug}",
        "record_type": "enhancement",
        "display_name": template,
        "raw_identifiers": raw_identifiers,
        "modifier_data": {
            "template": template,
            "descriptionId": description_id,
            "modifierSubtype": modifier_subtype,
            "range": parse_value_range(template),
            "valueKind": infer_value_kind(template),
        },
    }


def normalize_unity_enchantment_record(tree: dict[str, Any]) -> dict[str, object] | None:
    raw_name = str(tree.get("m_Name") or "").strip()
    if not raw_name:
        return None
    slug = _unity_slug(raw_name)
    raw_identifiers = _dedupe([raw_name, slug, _asset_guid(tree) or ""])
    display_name = CAMEL_BOUNDARY.sub(" ", raw_name).replace("_", " ").strip().title()

    return {
        "catalogue_id": f"local:enchantment:{slug}",
        "record_type": "enchantment-ref",
        "display_name": display_name,
        "raw_identifiers": raw_identifiers,
        "modifier_data": {"enchantmentId": raw_name},
    }


def _script_classes(env: Any) -> dict[int, str]:
    script_names: dict[int, str] = {}
    for obj in env.objects:
        if str(obj.type.name) != "MonoScript":
            continue
        data = obj.read()
        namespace = getattr(data, "m_Namespace", "")
        class_name = getattr(data, "m_ClassName", "")
        script_names[obj.path_id] = f"{namespace}.{class_name}".strip(".")
    return script_names


def _sprite_at(object_by_path_id: dict[int, Any], reference: Any) -> Any | None:
    found = object_by_path_id.get(_ref_path_id(reference))
    return found if found is not None and str(found.type.name) == "Sprite" else None


def _export_sprite_icon(object_by_path_id: dict[int, Any], reference: Any, output: Path, pictures: PictureWriter) -> str | None:
    sprite = _sprite_at(object_by_path_id, reference)
    if sprite is None:
        return None
    if pictures.needs(output):
        picture = sprite.read()
        pictures.save(picture.image, output, place_in_canvas(picture))
    return f"assets/catalogue/{output.name}"


def place_in_canvas(sprite: Any) -> list[int]:
    """Where the game draws this picture on its canvas. The game counts from the bottom, a picture file from the top."""
    canvas, offset = sprite.m_Rect, sprite.m_RD.textureRectOffset
    return [round(offset.x), round(canvas.height - offset.y - sprite.m_RD.textureRect.height), round(canvas.width), round(canvas.height)]


def _picture_name(slug: str, reference: Any, asset_guid: str | None, names: dict[str, int | None]) -> str:
    """Two items can share a name and still look different."""
    return slug if names.setdefault(slug, _ref_path_id(reference)) == _ref_path_id(reference) else f"{slug}-{asset_guid}"


def _asset_guid_value_text(tree: dict[str, Any]) -> str | None:
    value = tree.get("AssetGuid")
    if isinstance(value, dict) and value.get("Value") is not None:
        text = str(value["Value"]).strip()
        if text.isdigit():
            return text
    return None


def _keep_same_name_record_separate(record: dict[str, object], asset_guid: str | None, seen_ids: set[str]) -> None:
    if record["catalogue_id"] in seen_ids and asset_guid:
        record["catalogue_id"] = f"{record['catalogue_id']}-{asset_guid}"


def read_activities(
    trees: list[dict[str, Any]],
    messages: dict[int, dict[str, Any]],
    object_by_path_id: dict[int, Any],
    ui_root: Path,
    pictures: PictureWriter,
) -> dict[int, dict[str, str | None]]:
    activities = {}
    for tree in trees:
        name, description = (
            str(_message(messages, _ref_path_id(tree.get(field_name))).get("English") or "")
            for field_name in ("LocalizedName", "LocalizedDescription")
        )
        guid = _asset_guid_value_text(tree)
        if guid and name:
            sprite = _sprite_at(object_by_path_id, tree.get("MenuIcon"))
            activities[int(guid)] = {
                "name": clean_localized_template(name),
                "area": area_of(str(tree.get("m_Name") or "")),
                "goal": goal_of(description),
                "picture": None if sprite is None else export_activity_picture(sprite, ui_root, pictures),
            }
    return activities


def read_trait_names(modifiers: list[dict[str, Any]], messages: dict[int, dict[str, Any]]) -> dict[str, str]:
    """The name on the screen of each class trait, per name in the files. Its modifier points to the description, and the name stands next to that."""
    texts = {message.get("Id"): clean_localized_template(str(message.get("English") or "")) for message in messages.values()}
    names = {}
    for tree in modifiers:
        modifier, description = str(tree.get("m_Name") or ""), _message(messages, _ref_path_id(tree.get("DescriptionData", {}).get("Description")))
        name = texts.get(f"{str(description.get('Id') or '').removesuffix('.Description')}.Name")
        if name and "Trait" in modifier:
            names[modifier.removesuffix("Modifier")] = name
    return names


def extract_unity_qdb_catalogue(
    bundle_dir: Path,
    *,
    assets_root: Path,
    replace_pictures: bool = False,
) -> UnityCatalogueResult:
    bundles = find_bundles(bundle_dir)
    if "qdb" not in bundles:
        return UnityCatalogueResult((), (f"Unity qdb bundle not found: {bundle_dir / BUNDLE_PATTERNS['qdb']}",))

    try:
        import UnityPy  # type: ignore[import-not-found]
    except ImportError as exc:
        return UnityCatalogueResult((), (f"UnityPy is not installed; cannot decode Unity bundles ({exc})",))

    gaps = [
        f"Optional Unity dependency bundle missing: {pattern}"
        for name, pattern in BUNDLE_PATTERNS.items()
        if name not in bundles
    ]

    env = UnityPy.load(*(str(path) for path in bundles.values()))
    with PictureWriter(replace=replace_pictures) as pictures:
        if missing_art := export_game_ui(env.objects, assets_root / "ui", pictures):
            gaps.append(f"Game interface art not found: {', '.join(missing_art)}")
        return _read_records(env, assets_root, gaps, pictures)


def _read_records(
    env: Any,
    assets_root: Path,
    gaps: list[str],
    pictures: PictureWriter,
) -> UnityCatalogueResult:
    script_names = _script_classes(env)
    object_by_path_id = {obj.path_id: obj for obj in env.objects}
    messages: dict[int, dict[str, Any]] = {}
    game_records: list[tuple[str, dict[str, Any]]] = []
    for obj in env.objects:
        if str(obj.type.name) != "MonoBehaviour":
            continue
        try:
            tree = obj.read_typetree()
        except Exception:
            continue
        script_class = script_names.get(tree.get("m_Script", {}).get("m_PathID"), "")
        if script_class == LOCALIZED_MESSAGE_CLASS:
            messages[obj.path_id] = tree
        elif (short_class := script_class.split(".")[-1]) in READ_CLASSES:
            game_records.append((short_class, tree))

    activity_trees = [tree for short_class, tree in game_records if short_class in ACTIVITY_CLASSES]
    export_merchant_faces(activity_trees, object_by_path_id, assets_root / "ui", pictures)
    activities = read_activities(activity_trees, messages, object_by_path_id, assets_root / "ui", pictures)

    modifier_templates: dict[int, str] = {}
    activity_names: dict[int, str] = {}
    class_names: dict[int, str] = {}
    for short_class, tree in game_records:
        guid_value = _asset_guid_value_text(tree)
        if short_class in MODIFIER_CLASSES and guid_value:
            description = _message(messages, _ref_path_id(tree.get("DescriptionData", {}).get("Description")))
            modifier_templates[int(guid_value)] = clean_localized_template(str(description.get("English") or ""))
        if short_class in ACTIVITY_CLASSES and guid_value:
            activity_names[int(guid_value)] = str(tree.get("m_Name") or "").strip()
        if short_class in CHARACTER_CLASS_CLASSES and guid_value:
            class_names[int(guid_value)] = str(tree.get("m_Name") or "").strip()

    trait_names = read_trait_names([tree for short_class, tree in game_records if short_class in MODIFIER_CLASSES], messages)
    records: list[dict[str, object]] = []
    seen_ids: set[str] = set()
    picture_names: dict[str, int | None] = {}
    for short_class, tree in game_records:
        record: dict[str, object] | None = None
        if short_class in ITEM_CLASSES:
            name_msg = _message(messages, _ref_path_id(tree.get("ItemNameMsg")))
            display_name = str(name_msg.get("English") or tree.get("m_Name") or "")
            slug = _unity_slug(display_name or str(tree.get("m_Name") or "item"))
            picture_name = _picture_name(slug, tree.get("ItemIcon"), _asset_guid_value_text(tree), picture_names)
            icon_path = _export_sprite_icon(object_by_path_id, tree.get("ItemIcon"), assets_root / "catalogue" / f"{picture_name}.png", pictures)
            record = normalize_unity_item_record(
                tree,
                script_class=short_class,
                messages=messages,
                icon_path=icon_path,
            )
        elif short_class in MODIFIER_CLASSES:
            record = normalize_unity_modifier_record(tree, script_class=short_class, messages=messages)
        elif short_class in ENCHANTMENT_CLASSES:
            record = normalize_unity_enchantment_record(tree)
        if record is None:
            continue
        if short_class in ITEM_CLASSES | ENCHANTMENT_CLASSES:
            _keep_same_name_record_separate(record, _asset_guid_value_text(tree), seen_ids)
        catalogue_id = str(record["catalogue_id"])
        if catalogue_id in seen_ids:
            continue
        seen_ids.add(catalogue_id)
        records.append(record)

    return UnityCatalogueResult(tuple(records), tuple(gaps), modifier_templates, activity_names, activities, class_names, trait_names)
