"""Tests for scripts/catalogue_data.py: the shared identity of the catalogue.

The seed, the image curation and the frontend e2e tests all key off these rows,
so their shape is checked here, independently of any database.
"""

import re
from collections import Counter, defaultdict
from decimal import Decimal

from scripts import catalogue_data as cd
from scripts.catalogue_content import (
    ARM_LABELS,
    ARM_SKUS,
    CONTENT,
    LABELS,
    STOCK_PROFILE,
)

SLUG_PATTERN = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
BRANDS_BY_CATEGORY = {
    "keyboards": {"Halden", "Marlow", "Tessel", "Fennick", "Varden"},
    "mice": {"Kestrel", "Marlow", "Fennick", "Varden"},
    "monitors": {"Aster", "Tessel", "Varden"},
    "audio": {"Orrin", "Marlow", "Solvig"},
    "desk": {"Lumi", "Halden", "Tessel", "Wrenley"},
    "cables": {"Corda", "Marlow", "Fennick"},
    "laptops": {"Fennick", "Varden"},
    "printers": {"Wolden", "Marlow"},
    "networking": {"Kelda", "Corda"},
}

# The 55 products the catalogue started with. The storefront, its e2e tests and
# old orders know them by these values, so they never change.
EXISTING_55 = [
    ('HD-QUILL-GRY', 'halden-quill-low-profile-wireless-keyboard', 'Quill Low Profile Wireless Keyboard', 'Halden', 'keyboards'),
    ('HD-K4-GRY', 'halden-k4-full-size-low-profile-keyboard', 'K4 Full Size Low Profile Keyboard', 'Halden', 'keyboards'),
    ('HD-S1-BLK', 'halden-s1-split-ergonomic-keyboard', 'S1 Split Ergonomic Keyboard', 'Halden', 'keyboards'),
    ('MR-SLIM2-WHT', 'marlow-slim-2-wireless-keyboard', 'Slim 2 Wireless Keyboard', 'Marlow', 'keyboards'),
    ('MR-QT87-BLK', 'marlow-qt87-quiet-tenkeyless-keyboard', 'QT87 Quiet Tenkeyless Keyboard', 'Marlow', 'keyboards'),
    ('MR-NP1-WHT', 'marlow-np1-wireless-numeric-keypad', 'NP1 Wireless Numeric Keypad', 'Marlow', 'keyboards'),
    ('TS-T75-GRY', 'tessel-t75-mechanical-keyboard', 'T75 Mechanical Keyboard', 'Tessel', 'keyboards'),
    ('TS-T100-BLK', 'tessel-t100-full-size-mechanical-keyboard', 'T100 Full Size Mechanical Keyboard', 'Tessel', 'keyboards'),
    ('TS-FOLD-BLK', 'tessel-fold-travel-bluetooth-keyboard', 'Fold Travel Bluetooth Keyboard', 'Tessel', 'keyboards'),
    ('KS-ARC-WHT', 'kestrel-arcus-silent-wireless-mouse', 'Arcus Silent Wireless Mouse', 'Kestrel', 'mice'),
    ('KS-V3-GRY', 'kestrel-v3-vertical-ergonomic-mouse', 'V3 Vertical Ergonomic Mouse', 'Kestrel', 'mice'),
    ('KS-P5-BLK', 'kestrel-p5-precision-wireless-mouse', 'P5 Precision Wireless Mouse', 'Kestrel', 'mice'),
    ('KS-TB2-GRY', 'kestrel-tb2-wireless-trackball', 'TB2 Wireless Trackball', 'Kestrel', 'mice'),
    ('KS-GLIDE-BLU', 'kestrel-glide-compact-travel-mouse', 'Glide Compact Travel Mouse', 'Kestrel', 'mice'),
    ('MR-M2-WHT', 'marlow-m2-quiet-click-mouse', 'M2 Quiet Click Mouse', 'Marlow', 'mice'),
    ('MR-W1-BLK', 'marlow-w1-wired-office-mouse', 'W1 Wired Office Mouse', 'Marlow', 'mice'),
    ('MR-L1-BLK', 'marlow-l1-left-handed-ergonomic-mouse', 'L1 Left Handed Ergonomic Mouse', 'Marlow', 'mice'),
    ('MR-PAD1-GRY', 'marlow-pad-1-wireless-glass-trackpad', 'Pad 1 Wireless Glass Trackpad', 'Marlow', 'mice'),
    ('AS-F24-BLK', 'aster-f24-24-inch-full-hd-monitor', 'F24 24-inch Full HD Monitor', 'Aster', 'monitors'),
    ('AS-Q27-BLK', 'aster-q27-27-inch-qhd-monitor', 'Q27 27-inch QHD Monitor', 'Aster', 'monitors'),
    ('AS-U27-SLV', 'aster-u27-27-inch-4k-usb-c-monitor', 'U27 27-inch 4K USB-C Monitor', 'Aster', 'monitors'),
    ('AS-U32-SLV', 'aster-u32-32-inch-4k-monitor', 'U32 32-inch 4K Monitor', 'Aster', 'monitors'),
    ('AS-W34-BLK', 'aster-w34-34-inch-curved-ultrawide-monitor', 'W34 34-inch Curved Ultrawide Monitor', 'Aster', 'monitors'),
    ('AS-P16-GRY', 'aster-p16-16-inch-portable-usb-c-monitor', 'P16 16-inch Portable USB-C Monitor', 'Aster', 'monitors'),
    ('TS-ARM1-BLK', 'tessel-arm-1-single-monitor-arm', 'Arm 1 Single Monitor Arm', 'Tessel', 'monitors'),
    ('TS-ARM2-BLK', 'tessel-arm-2-dual-monitor-arm', 'Arm 2 Dual Monitor Arm', 'Tessel', 'monitors'),
    ('TS-ARMHD-BLK', 'tessel-arm-hd-heavy-duty-monitor-arm', 'Arm HD Heavy Duty Monitor Arm', 'Tessel', 'monitors'),
    ('OR-H1-BLK', 'orrin-h1-wireless-headset', 'H1 Wireless Headset', 'Orrin', 'audio'),
    ('OR-H3-BLK', 'orrin-h3-noise-cancelling-headphones', 'H3 Noise Cancelling Headphones', 'Orrin', 'audio'),
    ('OR-E2-WHT', 'orrin-e2-wireless-earbuds', 'E2 Wireless Earbuds', 'Orrin', 'audio'),
    ('OR-S2-GRY', 'orrin-s2-desktop-speakers', 'S2 Desktop Speakers', 'Orrin', 'audio'),
    ('OR-C1-BLK', 'orrin-c1-usb-conference-speakerphone', 'C1 USB Conference Speakerphone', 'Orrin', 'audio'),
    ('MR-H2-BLK', 'marlow-h2-usb-office-headset', 'H2 USB Office Headset', 'Marlow', 'audio'),
    ('MR-H2M-BLK', 'marlow-h2-mono-usb-headset', 'H2 Mono USB Headset', 'Marlow', 'audio'),
    ('MR-MIC1-BLK', 'marlow-mic-1-usb-condenser-microphone', 'Mic 1 USB Condenser Microphone', 'Marlow', 'audio'),
    ('MR-BAR1-BLK', 'marlow-bar-1-monitor-soundbar', 'Bar 1 Monitor Soundbar', 'Marlow', 'audio'),
    ('MR-BUD1-BLK', 'marlow-bud-1-wired-headset', 'Bud 1 Wired Headset', 'Marlow', 'audio'),
    ('LM-ARC-LAMP', 'lumi-arc-led-desk-lamp', 'Arc LED Desk Lamp', 'Lumi', 'desk'),
    ('LM-BEAM-BLK', 'lumi-beam-monitor-light-bar', 'Beam Monitor Light Bar', 'Lumi', 'desk'),
    ('LM-C1-BLK', 'lumi-c1-1080p-webcam', 'C1 1080p Webcam', 'Lumi', 'desk'),
    ('HD-FELT-GRY', 'halden-field-felt-desk-mat', 'Field Felt Desk Mat', 'Halden', 'desk'),
    ('HD-LTHR-BRN', 'halden-field-leather-desk-mat', 'Field Leather Desk Mat', 'Halden', 'desk'),
    ('HD-REST-GRY', 'halden-rest-memory-foam-wrist-rest', 'Rest Memory Foam Wrist Rest', 'Halden', 'desk'),
    ('TS-LS1-SLV', 'tessel-ls1-aluminium-laptop-stand', 'LS1 Aluminium Laptop Stand', 'Tessel', 'desk'),
    ('TS-VS1-SLV', 'tessel-vs1-vertical-laptop-stand', 'VS1 Vertical Laptop Stand', 'Tessel', 'desk'),
    ('TS-DR1-BLK', 'tessel-dr1-standing-desk-converter', 'DR1 Standing Desk Converter', 'Tessel', 'desk'),
    ('CD-D12-GRY', 'corda-d12-usb-c-docking-station', 'D12 USB-C Docking Station', 'Corda', 'cables'),
    ('CD-H7-GRY', 'corda-h7-7-port-usb-hub', 'H7 7-Port USB Hub', 'Corda', 'cables'),
    ('CD-C2-BLK', 'corda-c2-usb-c-cable-2m', 'C2 USB-C Cable 2m', 'Corda', 'cables'),
    ('CD-HD2-BLK', 'corda-hd2-hdmi-2-1-cable-2m', 'HD2 HDMI 2.1 Cable 2m', 'Corda', 'cables'),
    ('CD-DP2-BLK', 'corda-dp2-displayport-cable-2m', 'DP2 DisplayPort Cable 2m', 'Corda', 'cables'),
    ('MR-T4-GRY', 'marlow-t4-travel-usb-c-hub', 'T4 Travel USB-C Hub', 'Marlow', 'cables'),
    ('MR-P65-WHT', 'marlow-p65-65w-usb-c-charger', 'P65 65W USB-C Charger', 'Marlow', 'cables'),
    ('MR-E1-GRY', 'marlow-e1-usb-c-ethernet-adapter', 'E1 USB-C Ethernet Adapter', 'Marlow', 'cables'),
    ('MR-A1-WHT', 'marlow-a1-usb-c-to-usb-a-adapter', 'A1 USB-C to USB-A Adapter', 'Marlow', 'cables'),
]


def slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def by_sku() -> dict[str, tuple[str, str, str, str, str]]:
    return {row[0]: row for row in cd.PRODUCTS}


def active_rows():
    return [row for row in cd.PRODUCTS if row[0] != cd.DISCONTINUED_SKU]


def test_nine_categories_in_nav_order():
    assert cd.CATEGORIES == [
        ("keyboards", "Keyboards", "Low-profile, mechanical and compact."),
        ("mice", "Mice", "Quiet, ergonomic and precise."),
        ("monitors", "Monitors", "Sharp screens and the arms to hold them."),
        ("audio", "Audio", "Headsets, speakers and microphones for calls."),
        ("desk", "Desk", "Lamps, stands, mats and webcams."),
        ("cables", "Cables & docks", "Docks, hubs and the cables between them."),
        ("laptops", "Laptops", "Everyday, business and pro laptops."),
        ("printers", "Printers & ink", "Printers, scanners and the ink to go with them."),
        ("networking", "Networking", "Routers, mesh Wi-Fi and switches."),
    ]


def test_fourteen_brands_current_eight_first():
    assert cd.BRANDS == (
        "Halden", "Marlow", "Tessel", "Kestrel", "Aster", "Orrin", "Corda", "Lumi",
        "Varden", "Fennick", "Solvig", "Wrenley", "Wolden", "Kelda",
    )
    assert {row[3] for row in cd.PRODUCTS} == set(cd.BRANDS)


def test_about_110_products_with_10_to_14_per_category():
    assert 100 <= len(cd.PRODUCTS) <= 120
    per_category = Counter(row[4] for row in active_rows())
    assert set(per_category) == {slug for slug, _, _ in cd.CATEGORIES}
    assert all(10 <= n <= 14 for n in per_category.values()), per_category


def test_existing_55_products_are_unchanged():
    assert cd.PRODUCTS[:55] == EXISTING_55


def test_every_brand_sells_at_least_three_products():
    per_brand = Counter(row[3] for row in active_rows())
    assert all(per_brand[brand] >= 3 for brand in cd.BRANDS), per_brand


def prices_by_category() -> dict[str, list[Decimal]]:
    prices = defaultdict(list)
    for sku, _, _, _, category in active_rows():
        prices[category].append(Decimal(CONTENT[sku]["price"]))
    return prices


def test_each_category_spans_a_4x_price_range():
    for category, prices in prices_by_category().items():
        assert max(prices) >= 4 * min(prices), category


def test_prices_run_from_under_10_to_over_2000():
    prices = [p for found in prices_by_category().values() for p in found]
    assert min(prices) < 10
    assert max(prices) > 2000


def test_every_product_has_specs_matching_its_category_labels():
    assert set(CONTENT) == {row[0] for row in cd.PRODUCTS}
    for sku, _, _, _, category in cd.PRODUCTS:
        content = CONTENT[sku]
        allowed = ARM_LABELS if sku in ARM_SKUS else LABELS[category]
        labels = [spec["label"] for spec in content["specs"]]
        assert len(labels) >= 3, sku
        # Each label once, in the category's order.
        assert labels == [label for label in allowed if label in labels], sku
        assert all(spec["value"].strip() for spec in content["specs"]), sku
        assert content["tagline"].strip() and content["description"].strip(), sku
        assert Decimal(content["unit_cost"]) < Decimal(content["price"]), sku


def test_every_sellable_product_has_a_stock_profile():
    scenario = {cd.LIMITED_SKU, cd.SOLD_OUT_SKU, *cd.LOW_STOCK_SKUS}
    sellable = {row[0] for row in active_rows() if row[0] not in scenario}
    assert set(STOCK_PROFILE) == sellable
    assert set(STOCK_PROFILE.values()) == {"deep", "standard", "lean", "slow"}


def test_skus_slugs_and_names_are_unique():
    for index in (0, 1, 2):
        values = [row[index] for row in cd.PRODUCTS]
        assert len(values) == len(set(values)), f"column {index} repeats"


def test_names_never_repeat_the_brand_and_slugs_follow_the_rule():
    for sku, slug, name, brand, _ in cd.PRODUCTS:
        assert brand.lower() not in name.lower(), sku
        assert slug == slugify(f"{brand} {name}"), sku
        assert SLUG_PATTERN.fullmatch(slug), sku


def test_brands_follow_the_allocation_with_at_least_two_per_category():
    brands = defaultdict(set)
    for _, _, _, brand, category in active_rows():
        brands[category].add(brand)
    assert dict(brands) == BRANDS_BY_CATEGORY
    assert all(len(found) >= 2 for found in brands.values())


def test_scenario_products():
    rows = by_sku()
    assert rows[cd.SPOTLIGHT_SKU][2:] == ("Quill Low Profile Wireless Keyboard", "Halden", "keyboards")
    assert rows[cd.SPOTLIGHT_SKU][1] == "halden-quill-low-profile-wireless-keyboard"
    assert rows[cd.LIMITED_SKU][2:] == ("H1 Wireless Headset", "Orrin", "audio")
    assert rows[cd.SOLD_OUT_SKU][2:] == ("Slim 2 Wireless Keyboard", "Marlow", "keyboards")
    assert rows[cd.DISCONTINUED_SKU][2:] == ("Bud 1 Wired Headset", "Marlow", "audio")
    assert cd.LOW_STOCK_SKUS == ("KS-ARC-WHT", "LM-ARC-LAMP")
    assert all(sku in rows for sku in cd.LOW_STOCK_SKUS)
    scenario = [cd.SPOTLIGHT_SKU, cd.LIMITED_SKU, cd.SOLD_OUT_SKU, cd.DISCONTINUED_SKU,
                *cd.LOW_STOCK_SKUS]
    assert len(set(scenario)) == len(scenario)


def test_collections():
    collections = {slug: (title, description, skus) for slug, title, description, skus
                   in cd.COLLECTIONS}
    assert list(collections) == ["spotlight", "featured", "quiet-desk"]
    active = {row[0] for row in active_rows()}
    category = {row[0]: row[4] for row in cd.PRODUCTS}

    assert collections["spotlight"][2] == [cd.SPOTLIGHT_SKU]

    featured = collections["featured"][2]
    assert len(featured) == 8
    assert len({category[sku] for sku in featured}) >= 5
    assert cd.LIMITED_SKU in featured
    assert cd.SOLD_OUT_SKU not in featured

    title, description, quiet = collections["quiet-desk"]
    assert title == "The quiet desk"
    assert description == (
        "Low-profile keyboards, silent mice and warm-light lamps, chosen for long working days."
    )
    assert len(quiet) == 6

    for slug, (title, _, skus) in collections.items():
        assert title, slug
        assert len(skus) == len(set(skus)), slug
        assert set(skus) <= active, f"{slug} has an unknown or inactive sku"


def test_image_count():
    assert cd.IMAGE_COUNT == {"spotlight or featured": 3, "other": 1}
