"""Seed content for every product: price, cost, tagline, description, specs, stock profile.

Keyed by sku. Product identity (names, brands, slugs) lives in catalogue_data.
Every brand is invented. Each category uses its own spec labels, in this order:

  keyboards  Layout, Connection, Switches, Battery, Weight
  mice       Sensor, Connection, Buttons, Battery, Weight
  monitors   Size, Resolution, Panel, Ports, Stand
  audio      Type, Connection, Battery, Microphone, Weight
  desk       Dimensions, Material, Power, Weight
  cables     Length, Ports, Power delivery, Data rate
  laptops    Screen, Processor, Memory, Storage, Battery, Weight
  printers   Type, Print, Connection, Paper, Speed
  networking Type, Wi-Fi, Ports, Coverage, Speed
  arms       Screen size, VESA, Load per arm, Material, Mount  (the monitor arms, in monitors)

Spec values are invented but plausible, and name no real brand (processors are
described by cores and speed).

Money is a string of pounds and pence, tax-inclusive, as the schema stores it.
Each category has budget, mid and premium tiers: the dearest product is at least
4 times the cheapest, and the shop runs from a £6 cable to a £2,499 laptop.
"""

from decimal import ROUND_HALF_UP, Decimal
from typing import Literal

from scripts.catalogue_data import (
    DISCONTINUED_SKU,
    LIMITED_SKU,
    LOW_STOCK_SKUS,
    PRODUCTS,
    SOLD_OUT_SKU,
)

LABELS: dict[str, tuple[str, ...]] = {
    "keyboards": ("Layout", "Connection", "Switches", "Battery", "Weight"),
    "mice": ("Sensor", "Connection", "Buttons", "Battery", "Weight"),
    "monitors": ("Size", "Resolution", "Panel", "Ports", "Stand"),
    "audio": ("Type", "Connection", "Battery", "Microphone", "Weight"),
    "desk": ("Dimensions", "Material", "Power", "Weight"),
    "cables": ("Length", "Ports", "Power delivery", "Data rate"),
    "laptops": ("Screen", "Processor", "Memory", "Storage", "Battery", "Weight"),
    "printers": ("Type", "Print", "Connection", "Paper", "Speed"),
    "networking": ("Type", "Wi-Fi", "Ports", "Coverage", "Speed"),
}

# Monitor arms are in the monitors category but have their own spec labels.
ARM_SKUS = ("TS-ARM1-BLK", "TS-ARM2-BLK", "TS-ARMHD-BLK")
ARM_LABELS = ("Screen size", "VESA", "Load per arm", "Material", "Mount")

# Share of the price the shop pays for the product, per category.
COST_RATIO = {"keyboards": "0.58", "mice": "0.55", "monitors": "0.72", "audio": "0.57",
              "desk": "0.52", "cables": "0.45", "laptops": "0.80", "printers": "0.70",
              "networking": "0.58"}
# Ink and toner earn more than the printers they go in.
INK_SKUS = ("WD-INK2-BLK", "WD-INK2-CMY", "WD-INK3-CMY", "WD-TNR1-BLK")
INK_COST_RATIO = "0.40"

_RAW: dict[str, tuple[str, str, str, tuple[str | None, ...]]] = {
    # --- keyboards: Layout, Connection, Switches, Battery, Weight ---
    "HD-QUILL-GRY": ("119.00", "Quiet keys. Three devices. One cable.",
        ("A slim wireless keyboard with soft, quiet keys. Pair it with three devices, "
        "switch with one key press, and charge it over USB-C."),
        ("UK ISO, 75%", "Bluetooth 5.2 or USB-C", "Low-profile, silent", "Up to 6 months", "612 g")),
    "HD-K4-GRY": ("79.00", "Full size, low profile.",
        ("A full-size keyboard with a number pad and a flat, even typing feel. "
        "Built for people who type all day."),
        ("UK ISO, full size", "Bluetooth 5.0 or USB receiver", "Low-profile scissor",
         "Up to 4 months", "745 g")),
    "HD-S1-BLK": ("149.00", "Two halves. Less strain.",
        ("A split keyboard with a gentle tent angle and a padded palm rest. "
        "It keeps your wrists straight over a long day."),
        ("UK ISO, split", "USB-C", "Low-profile tactile", None, "980 g")),
    "MR-SLIM2-WHT": ("64.00", "Thin, light and quick to pair.",
        ("A thin wireless keyboard that slips into a bag. Quiet keys, a clean white finish "
        "and a battery that lasts months."),
        ("UK ISO, compact", "Bluetooth 5.0", "Low-profile scissor", "Up to 3 months", "430 g")),
    "MR-QT87-BLK": ("99.00", "Mechanical feel, without the noise.",
        ("A tenkeyless keyboard with dampened switches and foam-lined keys. "
        "It sounds like a whisper and feels like a proper keyboard."),
        ("UK ISO, 87 keys", "USB-C", "Silent linear", None, "820 g")),
    "MR-NP1-WHT": ("29.00", "A number pad for any desk.",
        ("A slim wireless number pad for spreadsheets and tills. "
        "It pairs in seconds and sits neatly beside any keyboard."),
        ("22 keys", "Bluetooth 5.0", "Low-profile scissor", "Up to 6 months", "170 g")),
    "TS-T75-GRY": ("129.00", "Compact, hot-swappable, properly satisfying.",
        ("A 75% mechanical keyboard in a solid aluminium case. Switches can be swapped "
        "without tools, and the gasket mount gives it a soft, rounded sound."),
        ("UK ISO, 75%", "Bluetooth 5.1, USB-C", "Hot-swap tactile", "Up to 2 months",
         "1.1 kg")),
    "TS-T100-BLK": ("139.00", "Every key. A very solid board.",
        ("A full-size mechanical keyboard with a metal plate and a thick, heavy case. "
        "It does not slide about, and it does not rattle."),
        ("UK ISO, full size", "USB-C", "Hot-swap linear", None, "1.4 kg")),
    "TS-FOLD-BLK": ("49.00", "Folds flat. Types like a full one.",
        ("A folding Bluetooth keyboard that fits in a jacket pocket. "
        "Open it up for a compact layout with a number row, made for tablets and phones."),
        ("UK ISO, folding", "Bluetooth 5.0", "Low-profile scissor", "Up to 2 months", "240 g")),

    # --- mice: Sensor, Connection, Buttons, Battery, Weight ---
    "KS-ARC-WHT": ("39.00", "Click without the click.",
        ("A silent wireless mouse for open offices and late evenings. "
        "The buttons are quiet and the scroll wheel is smooth."),
        ("Optical, 1600 DPI", "USB receiver or Bluetooth", "5", "1 AA, up to 18 months",
         "82 g")),
    "KS-V3-GRY": ("69.00", "Handshake grip, relaxed wrist.",
        ("A vertical mouse with a handshake grip. "
        "It holds your forearm in a natural position, so your wrist stays relaxed."),
        ("Optical, 1800 DPI", "USB receiver or Bluetooth", "6", "Rechargeable, up to 3 months",
         "110 g")),
    "KS-P5-BLK": ("89.00", "Precise, quick and quietly clever.",
        ("A wireless mouse with a fast sensor and a scroll wheel that spins free or clicks "
        "from notch to notch. Good for design work and long documents."),
        ("Optical, 4000 DPI", "USB receiver or Bluetooth", "7", "Rechargeable, up to 70 days",
         "99 g")),
    "KS-TB2-GRY": ("79.00", "Move the ball, not your arm.",
        ("A wireless trackball you can use in a small space. "
        "The ball sits under your thumb, and the mouse never has to move."),
        ("Optical, 2000 DPI", "USB receiver or Bluetooth", "5", "Rechargeable, up to 2 months",
         "145 g")),
    "KS-GLIDE-BLU": ("24.00", "Small enough for any bag.",
        ("A compact wireless mouse with a soft-touch finish. "
        "It travels well and works on most surfaces."),
        ("Optical, 1200 DPI", "Bluetooth 5.0", "3", "1 AAA, up to 12 months", "58 g")),
    "MR-M2-WHT": ("29.00", "Quiet click, everyday comfort.",
        "A quiet-click mouse for everyday work. Light in the hand, easy on the ears.",
        ("Optical, 1200 DPI", "USB receiver", "3", "1 AA, up to 15 months", "74 g")),
    "MR-W1-BLK": ("12.00", "Plug in and get on with it.",
        ("A wired office mouse with a 1.5 m cable. No batteries, no pairing, "
        "nothing to go wrong."),
        ("Optical, 1000 DPI", "USB-A cable", "3", None, "86 g")),
    "MR-L1-BLK": ("59.00", "Made for the left hand.",
        ("An ergonomic mouse shaped for left-handed use. "
        "The thumb rest and curved body take the strain off your wrist."),
        ("Optical, 1600 DPI", "USB receiver or Bluetooth", "6", "Rechargeable, up to 2 months",
         "102 g")),
    "MR-PAD1-GRY": ("109.00", "A glass trackpad for the desk.",
        ("A large wireless trackpad with a smooth glass surface and multi-finger gestures. "
        "It brings laptop-style control to your desktop."),
        ("Multi-touch", "Bluetooth 5.0, USB-C", "Press anywhere", "Rechargeable, up to 1 month",
         "230 g")),

    # --- monitors: Size, Resolution, Panel, Ports, Stand ---
    "AS-F24-BLK": ("129.00", "A clean, bright everyday screen.",
        ("A 24-inch Full HD monitor with thin edges and a matt finish. "
        "A dependable second screen or a first one."),
        ("24 inch", "1920 x 1080", "IPS, 75 Hz", "HDMI, DisplayPort", "Tilt")),
    "AS-Q27-BLK": ("229.00", "More room to work.",
        ("A 27-inch QHD monitor with sharp text and accurate colour. "
        "The extra pixels fit two documents side by side."),
        ("27 inch", "2560 x 1440", "IPS, 75 Hz", "HDMI, DisplayPort, USB-A hub",
         "Tilt, height, swivel")),
    "AS-U27-SLV": ("349.00", "4K. One USB-C cable.",
        ("A 27-inch 4K monitor that charges your laptop and shows the picture over one USB-C "
        "cable. It also gives you a USB hub for your keyboard and mouse."),
        ("27 inch", "3840 x 2160", "IPS, 60 Hz", "USB-C 65 W, HDMI, DisplayPort, USB-A hub",
         "Tilt, height, swivel, pivot")),
    "AS-U32-SLV": ("499.00", "A big, calm 4K canvas.",
        ("A 32-inch 4K monitor for spreadsheets, code and photo work. "
        "Wide viewing angles and an even backlight."),
        ("32 inch", "3840 x 2160", "VA, 60 Hz", "HDMI x2, DisplayPort, USB-C 90 W",
         "Tilt, height")),
    "AS-W34-BLK": ("429.00", "Wide enough for a week of tabs.",
        ("A 34-inch curved ultrawide monitor. Two full-size windows fit side by side, "
        "with no bezel down the middle."),
        ("34 inch curved", "3440 x 1440", "VA, 100 Hz", "HDMI x2, DisplayPort, USB-C 65 W",
         "Tilt, height")),
    "AS-P16-GRY": ("199.00", "A second screen that fits in a bag.",
        ("A slim portable monitor with a fold-out cover. One USB-C cable powers it "
        "and carries the picture."),
        ("16 inch", "1920 x 1200", "IPS, 60 Hz", "USB-C x2, mini HDMI", "Folding cover")),
    "TS-ARM1-BLK": ("49.00", "Lift the screen. Free the desk.",
        ("A single monitor arm with a smooth gas spring. Clamps to the desk edge "
        "and holds screens up to 9 kg."),
        ("Up to 32 inch", "75 x 75, 100 x 100", "9 kg", "Steel and aluminium",
         "Desk clamp")),
    "TS-ARM2-BLK": ("89.00", "Two screens, one clamp.",
        ("A dual monitor arm for two screens up to 8 kg each. "
        "Each screen moves on its own, and the cables run through the arm."),
        ("Up to 27 inch each", "75 x 75, 100 x 100", "8 kg", "Steel and aluminium",
         "Desk clamp")),
    "TS-ARMHD-BLK": ("119.00", "For the heaviest screens.",
        ("A heavy-duty monitor arm for large and ultrawide screens up to 15 kg. "
        "It stays where you put it."),
        ("Up to 49 inch", "100 x 100, 200 x 100", "15 kg", "Steel",
         "Desk clamp or grommet")),

    # --- audio: Type, Connection, Battery, Microphone, Weight ---
    "OR-H1-BLK": ("149.00", "Clear calls, all day.",
        ("A wireless headset with a boom microphone that filters out the room. "
        "Light on the head, with a battery that lasts a full working week."),
        ("Over-ear headset", "Bluetooth 5.2, USB dongle", "Up to 40 hours",
         "Boom, noise-cancelling", "260 g")),
    "OR-H3-BLK": ("249.00", "Switch the world off.",
        ("Wireless noise-cancelling headphones with soft ear cushions. "
        "Good for focus, flights and open-plan offices."),
        ("Over-ear headphones", "Bluetooth 5.3, 3.5 mm cable", "Up to 35 hours",
         "Built-in, for calls", "285 g")),
    "OR-E2-WHT": ("89.00", "Small, comfortable, well balanced.",
        ("True wireless earbuds with a pocket-sized case. They fit securely "
        "and sound natural for calls and music."),
        ("In-ear earbuds", "Bluetooth 5.3", "6 hours, 24 with case", "Dual microphone",
         "48 g with case")),
    "OR-S2-GRY": ("59.00", "Full sound for a small desk.",
        ("A pair of compact desktop speakers with a clear, warm sound. "
        "Plug in over USB or 3.5 mm and use the dial on the front."),
        ("2.0 speakers", "USB-C, 3.5 mm", None, None, "1.4 kg")),
    "OR-C1-BLK": ("129.00", "Everyone in the room, heard.",
        ("A USB speakerphone for meeting rooms and small teams. "
        "Four microphones pick up voices from around the table."),
        ("Speakerphone", "USB-C, Bluetooth 5.0", "Up to 12 hours", "4 microphones, 360 degrees",
         "420 g")),
    "MR-H2-BLK": ("49.00", "A good headset without the fuss.",
        ("A stereo USB headset with a flexible microphone and in-line controls. "
        "It works with most laptops and softphones."),
        ("Over-ear headset", "USB-A cable", None, "Boom, noise-reducing", "168 g")),
    "MR-H2M-BLK": ("39.00", "One ear on the call, one on the room.",
        ("A mono USB headset for people who need to hear the office around them. "
        "Comfortable, light and simple."),
        ("On-ear headset", "USB-A cable", None, "Boom, noise-reducing", "92 g")),
    "MR-MIC1-BLK": ("79.00", "Sound like you are in the room.",
        ("A USB condenser microphone with a solid stand and a mute button. "
        "Plug it in and it is ready for calls and recordings."),
        ("Desktop microphone", "USB-C", None, "Cardioid condenser", "540 g")),
    "MR-BAR1-BLK": ("45.00", "A slim bar for under the screen.",
        ("A compact soundbar that sits under your monitor. "
        "Clearer than built-in speakers, and it takes up no desk space."),
        ("Monitor soundbar", "USB-A, 3.5 mm", None, None, "380 g")),
    "MR-BUD1-BLK": ("14.00", "Simple wired calls.",
        ("A wired headset with a clip-on microphone. Discontinued, "
        "replaced by the H2 USB Office Headset."),
        ("In-ear headset", "3.5 mm cable", None, "In-line", "24 g")),

    # --- desk: Dimensions, Material, Power, Weight ---
    "LM-ARC-LAMP": ("45.00", "Warm light, no glare.",
        ("An LED desk lamp with a long arm and three colour temperatures. "
        "The light is soft and even, and it is easy on the eyes."),
        ("Reach 60 cm, base 16 cm", "Aluminium and ABS", "USB-C, 8 W", "780 g")),
    "LM-BEAM-BLK": ("59.00", "Light for the desk, not the screen.",
        ("A light bar that clips on top of your monitor. "
        "It lights the desk without a reflection in the glass."),
        ("45 cm wide", "Aluminium", "USB-A, 5 W", "310 g")),
    "LM-C1-BLK": ("69.00", "Look your best on every call.",
        ("A 1080p webcam with a wide lens, a privacy shutter and a built-in microphone. "
        "It sits on a monitor or a tripod."),
        ("90 x 30 x 30 mm", "ABS and glass", "USB-A cable", "130 g")),
    "HD-FELT-GRY": ("29.00", "Soft under the hands.",
        ("A large felt desk mat. It quietens the keyboard, protects the desk "
        "and gives the mouse a smooth surface."),
        ("90 x 40 cm", "Wool felt, 3 mm", None, "640 g")),
    "HD-LTHR-BRN": ("69.00", "A desk mat that gets better with use.",
        ("A leather desk mat with a stitched edge and a non-slip base. "
        "It wipes clean and ages well."),
        ("80 x 40 cm", "Vegetable-tanned leather", None, "880 g")),
    "HD-REST-GRY": ("19.00", "A soft place for your wrists.",
        ("A memory-foam wrist rest with a washable cover. "
        "It keeps your wrists flat for typing."),
        ("44 x 9 cm", "Memory foam, fabric cover", None, "170 g")),
    "TS-LS1-SLV": ("49.00", "Raise the laptop. Lift your posture.",
        ("A solid aluminium stand that brings your laptop to eye level. "
        "It folds flat for travel."),
        ("26 x 22 cm, 6 heights", "Anodised aluminium", None, "520 g")),
    "TS-VS1-SLV": ("35.00", "Close the lid, free the desk.",
        ("A vertical stand that holds a closed laptop upright. "
        "Handy with an external monitor and keyboard."),
        ("22 x 10 cm", "Anodised aluminium", None, "640 g")),
    "TS-DR1-BLK": ("189.00", "Sit or stand, with one hand.",
        ("A desk converter that lifts your screen and keyboard to standing height. "
        "The gas spring does the work, and it holds up to 15 kg."),
        ("80 x 40 cm, lifts 41 cm", "Steel and laminated board", None, "14.5 kg")),

    # --- cables: Length, Ports, Power delivery, Data rate ---
    "CD-D12-GRY": ("229.00", "One cable. Your whole desk.",
        ("A USB-C docking station with dual display output, Ethernet and a card reader. "
        "Plug in once and everything is connected."),
        ("1.0 m host cable", "2 x HDMI, DisplayPort, 4 x USB-A, 2 x USB-C, Ethernet, SD",
         "Up to 96 W", "10 Gbps")),
    "CD-H7-GRY": ("39.00", "Seven ports, one plug.",
        ("A powered USB hub with seven ports and individual switches. "
        "It is built to keep every drive and dongle running."),
        ("1.0 m host cable", "7 x USB-A", "Up to 7.5 W per port", "5 Gbps")),
    "CD-C2-BLK": ("14.00", "A sturdy USB-C cable.",
        ("A braided USB-C cable that charges laptops and moves files. "
        "Two metres is long enough to reach the wall."),
        ("2 m", "USB-C to USB-C", "Up to 100 W", "480 Mbps")),
    "CD-HD2-BLK": ("19.00", "Sharp picture, high refresh rate.",
        "An HDMI 2.1 cable for 4K at 120 Hz. It is shielded, braided and gold-plated at both ends.",
        ("2 m", "HDMI to HDMI", None, "48 Gbps")),
    "CD-DP2-BLK": ("17.00", "A clean link to your monitor.",
        ("A DisplayPort cable with latching connectors for secure fit. "
        "It runs high refresh rates and high resolutions."),
        ("2 m", "DisplayPort to DisplayPort", None, "32.4 Gbps")),
    "MR-T4-GRY": ("49.00", "A hub that goes where you go.",
        ("A slim USB-C hub with HDMI, two USB-A ports and a card reader. "
        "It passes power through to your laptop."),
        ("15 cm built-in cable", "HDMI, 2 x USB-A, SD, USB-C", "Up to 100 W pass-through",
         "5 Gbps")),
    "MR-P65-WHT": ("45.00", "Laptop power, pocket size.",
        "A 65 W USB-C charger with a foldable plug. It charges a laptop and a phone at once.",
        ("Plug only", "2 x USB-C", "65 W total", None)),
    "MR-E1-GRY": ("24.00", "A wired network, anywhere.",
        ("A USB-C adapter with a Gigabit Ethernet port. "
        "Use it when Wi-Fi is slow or unavailable."),
        ("12 cm built-in cable", "USB-C to RJ45", None, "1 Gbps")),
    "MR-A1-WHT": ("9.00", "Old plugs, new ports.",
        ("A tiny adapter that turns a USB-C port into a USB-A one. "
        "Handy for memory sticks and older gear."),
        ("3 cm", "USB-C to USB-A", None, "5 Gbps")),

    # ======== added with the expansion ========

    # --- keyboards ---
    "FN-K1-BLK": ("19.00", "A keyboard that just works.",
        ("A black full-size wired keyboard with a number pad and quiet, low keys. "
        "Plug it into any USB port and start typing."),
        ("UK ISO, full size", "USB-A cable", "Membrane, quiet", None, "520 g")),
    "FN-KM2-BLK": ("39.00", "A keyboard and mouse in one box.",
        ("A black wireless keyboard and matching mouse that share one small USB receiver. "
        "The keyboard has a number pad and a slim, flat profile."),
        ("UK ISO, full size", "USB receiver", "Membrane, quiet", "Up to 12 months, AA and AAA",
         "640 g with mouse")),
    "VD-KEYS-SLV": ("99.00", "Thin aluminium, soft keys.",
        ("A thin silver aluminium keyboard with white keys and a slight wedge shape. "
        "It charges over USB-C and pairs with up to three devices."),
        ("UK ISO, compact", "Bluetooth 5.3, USB-C", "Low-profile scissor", "Up to 1 month",
         "240 g")),

    # --- mice ---
    "FN-M1-BLK": ("8.00", "A plain mouse at a plain price.",
        ("A black wired mouse with a simple symmetrical shape and a 1.5 m cable. "
        "It suits either hand."),
        ("Optical, 1000 DPI", "USB-A cable", "3", None, "78 g")),
    "FN-M3-GRY": ("15.00", "Wireless, and nothing to set up.",
        ("A grey wireless mouse with a rounded shell and a tiny receiver that stores "
        "inside it. Plug the receiver in and it works."),
        ("Optical, 1200 DPI", "USB receiver", "3", "1 AA, up to 12 months", "70 g")),
    "VD-MOUSE-SLV": ("69.00", "A smooth, low mouse with a touch top.",
        ("A low, silver mouse with a smooth white glass-like top you swipe to scroll. "
        "It charges over USB-C."),
        ("Optical, 1600 DPI", "Bluetooth 5.3", "Touch surface", "Rechargeable, up to 1 month",
         "92 g")),

    # --- monitors ---
    "AS-F22-BLK": ("99.00", "A tidy screen for a small desk.",
        ("A 22-inch Full HD monitor in black with thin edges and a round, low stand. "
        "Easy to set up as a first or second screen."),
        ("22 inch", "1920 x 1080", "IPS, 75 Hz", "HDMI, VGA", "Tilt")),
    "AS-O32-BLK": ("899.00", "Deep blacks, rich colour.",
        ("A 32-inch 4K OLED monitor with a slim black panel on a flat metal stand. "
        "Every pixel lights itself, so dark scenes stay truly dark."),
        ("32 inch", "3840 x 2160", "OLED, 120 Hz", "HDMI x2, DisplayPort, USB-C 90 W",
         "Tilt, height, swivel")),
    "VD-D27-SLV": ("1449.00", "A 5K screen, sharp as print.",
        ("A 27-inch 5K display in a thin silver aluminium frame on a slim angled stand. "
        "One USB-C cable carries the picture and charges your laptop."),
        ("27 inch", "5120 x 2880", "IPS, 60 Hz", "USB-C 96 W, 3 x USB-C hub", "Tilt, height")),

    # --- audio ---
    "SV-NC7-BLK": ("379.00", "Quiet, wherever you are.",
        ("Black over-ear noise-cancelling headphones with a slim steel headband and "
        "soft oval ear cushions. They fold flat into a hard case."),
        ("Over-ear headphones", "Bluetooth 5.3, USB-C", "Up to 30 hours",
         "6 microphones, for calls", "254 g")),
    "SV-ST2-WHT": ("199.00", "Room-filling sound from one speaker.",
        ("A white cylindrical wireless speaker with a fabric cover and a touch panel on top. "
        "It sits on a desk or shelf and fills a room."),
        ("Desktop speaker", "Wi-Fi, Bluetooth 5.2", None, None, "1.9 kg")),
    "SV-EB1-BLK": ("15.00", "Simple earbuds for calls and music.",
        ("Black wired earbuds with a flat, tangle-free cable and an in-line microphone. "
        "Three sizes of ear tip come in the box."),
        ("In-ear earbuds", "3.5 mm cable", None, "In-line", "14 g")),

    # --- desk ---
    "WR-LIFT-WHT": ("549.00", "Sit or stand at the touch of a button.",
        ("An electric standing desk with a white steel frame and a white 140 x 70 cm top. "
        "Two quiet motors raise it, and a keypad remembers four heights."),
        ("140 x 70 cm, 62 to 127 cm high", "Steel frame, laminated board", "Mains, 2 motors",
         "38 kg")),
    "WR-RISE-BLK": ("35.00", "Lift the screen, clear the desk.",
        ("A black steel monitor riser shaped like a low shelf. "
        "It raises your screen 10 cm and leaves room for a keyboard underneath."),
        ("54 x 24 cm, 10 cm high", "Powder-coated steel", None, "2.1 kg")),
    "WR-FOOT-GRY": ("39.00", "A footrest that moves with you.",
        ("A grey footrest with a textured, curved platform that rocks gently. "
        "Three heights suit most chairs."),
        ("45 x 35 cm, 3 heights", "ABS, rubber feet", None, "1.6 kg")),

    # --- cables ---
    "FN-CA1-BLK": ("6.00", "A spare cable for the drawer.",
        ("A black USB-A to USB-C cable, one metre long, for charging phones and "
        "connecting older chargers to newer devices."),
        ("1 m", "USB-A to USB-C", "Up to 15 W", "480 Mbps")),
    "FN-CAT6-BLU": ("9.00", "A steady wired connection.",
        ("A blue Cat 6 Ethernet cable, five metres long, with snagless clips. "
        "Long enough to reach from the router to the desk."),
        ("5 m", "RJ45 to RJ45", None, "1 Gbps")),
    "CD-D16-GRY": ("319.00", "One cable to three screens.",
        ("A grey aluminium USB4 docking station that stands upright beside your laptop. "
        "It drives three displays and charges your laptop through one cable."),
        ("0.8 m host cable",
         "3 x HDMI, DisplayPort, 4 x USB-A, 3 x USB-C, 2.5 Gb Ethernet, SD",
         "Up to 100 W", "40 Gbps")),

    # --- laptops: Screen, Processor, Memory, Storage, Battery, Weight ---
    "FN-L11-BLK": ("229.00", "A small laptop for the basics.",
        ("A compact black 11.6-inch laptop with a matte lid and a full-size keyboard. "
        "Good for email, documents and video calls."),
        ("11.6 inch, 1366 x 768", "4-core, up to 2.8 GHz", "4 GB", "64 GB", "Up to 10 hours",
         "1.2 kg")),
    "FN-L14-GRY": ("379.00", "Everyday work, in a light shell.",
        ("A grey 14-inch laptop with a thin plastic body and a hinge that opens flat. "
        "It handles browsing, office work and streaming."),
        ("14 inch, 1920 x 1080", "4-core, up to 3.6 GHz", "8 GB", "256 GB SSD",
         "Up to 9 hours", "1.4 kg")),
    "FN-L15-SLV": ("449.00", "A bigger screen and a number pad.",
        ("A silver 15.6-inch laptop with a full keyboard and number pad. "
        "The large screen suits spreadsheets and side-by-side windows."),
        ("15.6 inch, 1920 x 1080", "6-core, up to 4.0 GHz", "8 GB", "512 GB SSD",
         "Up to 8 hours", "1.7 kg")),
    "FN-L15P-SLV": ("599.00", "More memory, more room to work.",
        ("A silver 15.6-inch laptop with an aluminium lid, a backlit keyboard "
        "and twice the memory of the L15."),
        ("15.6 inch, 1920 x 1080", "8-core, up to 4.4 GHz", "16 GB", "512 GB SSD",
         "Up to 10 hours", "1.7 kg")),
    "FN-X13-BLK": ("799.00", "A business laptop that travels.",
        ("A black 13.3-inch business laptop with a magnesium case, a fingerprint reader "
        "and a webcam shutter. Small enough for any bag."),
        ("13.3 inch, 1920 x 1200", "8-core, up to 4.6 GHz", "16 GB", "512 GB SSD",
         "Up to 14 hours", "1.15 kg")),
    "FN-X14-BLK": ("949.00", "Built for a full working week.",
        ("A black 14-inch business laptop with a rugged matte finish, a spill-resistant "
        "keyboard and a full set of ports, including HDMI and Ethernet."),
        ("14 inch, 1920 x 1200", "10-core, up to 4.8 GHz", "16 GB", "1 TB SSD",
         "Up to 13 hours", "1.4 kg")),
    "VD-GO12-SLV": ("699.00", "A light laptop for light work.",
        ("A small silver aluminium laptop with a 12-inch screen and rounded edges. "
        "It has no fan, so it is silent."),
        ("12.4 inch, 2160 x 1440", "8-core, up to 3.4 GHz", "8 GB", "256 GB SSD",
         "Up to 14 hours", "0.98 kg")),
    "VD-S13-SLV": ("999.00", "Thin, quiet and all-day.",
        ("A thin, flat silver aluminium 13-inch laptop with a large glass trackpad. "
        "It runs all day on one charge."),
        ("13.6 inch, 2560 x 1664", "8-core, up to 4.4 GHz", "16 GB", "512 GB SSD",
         "Up to 16 hours", "1.24 kg")),
    "VD-F14-GRY": ("1149.00", "A laptop that folds into a tablet.",
        ("A grey aluminium 14-inch convertible laptop with a touch screen on a 360-degree "
        "hinge. Fold it back to use it as a tablet, with the pen in the box."),
        ("14 inch touch, 2880 x 1800", "8-core, up to 4.6 GHz", "16 GB", "512 GB SSD",
         "Up to 13 hours", "1.4 kg")),
    "VD-S15-SLV": ("1299.00", "A big screen in a thin body.",
        ("A thin silver aluminium 15-inch laptop with narrow screen borders "
        "and six speakers either side of the keyboard."),
        ("15.3 inch, 2880 x 1864", "8-core, up to 4.4 GHz", "16 GB", "1 TB SSD",
         "Up to 17 hours", "1.51 kg")),
    "VD-P14-GRY": ("1799.00", "Pro power, carried easily.",
        ("A dark grey aluminium 14-inch laptop with a bright high-refresh screen, "
        "an HDMI port and a card reader. Made for photo, video and code."),
        ("14.2 inch, 3024 x 1964, 120 Hz", "12-core, up to 4.5 GHz", "32 GB", "1 TB SSD",
         "Up to 18 hours", "1.6 kg")),
    "VD-P16-GRY": ("2499.00", "The most laptop we sell.",
        ("A dark grey aluminium 16-inch laptop with a large, bright screen and a full "
        "set of ports. Made for heavy video, 3D and development work."),
        ("16.2 inch, 3456 x 2234, 120 Hz", "16-core, up to 4.5 GHz", "48 GB", "2 TB SSD",
         "Up to 20 hours", "2.1 kg")),

    # --- printers: Type, Print, Connection, Paper, Speed ---
    "WD-P2-WHT": ("79.00", "Print, scan and copy at home.",
        ("A compact white inkjet all-in-one with a flatbed scanner lid on top "
        "and a fold-out paper tray at the back."),
        ("Inkjet all-in-one", "Colour, 4800 x 1200 dpi", "Wi-Fi, USB", "A4, 100-sheet tray",
         "10 pages a minute black, 5 colour")),
    "WD-P3-BLK": ("249.00", "Refill it from a bottle.",
        ("A black ink tank all-in-one with four clear ink tanks on the front, "
        "so you can see how much is left. Refills come in bottles, not cartridges."),
        ("Ink tank all-in-one", "Colour, 5760 x 1440 dpi", "Wi-Fi, USB",
         "A4, 150-sheet tray", "15 pages a minute black, 8 colour")),
    "WD-L1-WHT": ("129.00", "Sharp black pages, fast.",
        ("A compact white mono laser printer with a closed front tray and "
        "a small control panel. Made for letters, forms and invoices."),
        ("Mono laser", "Black, 1200 dpi", "Wi-Fi, USB", "A4, 250-sheet tray",
         "30 pages a minute")),
    "WD-L4-WHT": ("449.00", "Colour laser for a small office.",
        ("A white colour laser all-in-one with a document feeder on top and a "
        "tilting touch screen. It prints on both sides automatically."),
        ("Colour laser all-in-one", "Colour, 600 x 600 dpi", "Wi-Fi, Ethernet, USB",
         "A4, 250-sheet tray, 50-sheet feeder", "27 pages a minute")),
    "WD-L8-GRY": ("899.00", "A printer for the whole office.",
        ("A large grey and white office colour laser printer on a two-drawer base. "
        "It holds 800 sheets and handles a busy team's printing."),
        ("Colour laser", "Colour, 1200 x 1200 dpi", "Ethernet, Wi-Fi, USB",
         "A4 and A5, 800 sheets in 2 drawers", "40 pages a minute")),
    "WD-INK2-BLK": ("16.00", "Black ink for the P2.",
        "A black ink cartridge for the Wolden P2, in a small sealed pack.",
        ("Ink cartridge", "Black, about 400 pages", None, "Fits the P2", None)),
    "WD-INK2-CMY": ("19.00", "Colour ink for the P2.",
        ("A tri-colour ink cartridge for the Wolden P2, with cyan, magenta and yellow "
        "in one cartridge."),
        ("Ink cartridge", "Cyan, magenta and yellow, about 300 pages", None, "Fits the P2",
         None)),
    "WD-INK3-CMY": ("39.00", "Thousands of colour pages.",
        ("Three squeezable ink bottles, cyan, magenta and yellow, that refill the "
        "Wolden P3's tanks without mess."),
        ("Ink bottles, 3 x 70 ml", "Colour, about 6,000 pages", None, "Fits the P3", None)),
    "WD-TNR1-BLK": ("49.00", "Toner for the L1.",
        "A long black toner cartridge for the Wolden L1 mono laser printer.",
        ("Toner cartridge", "Black, about 1,600 pages", None, "Fits the L1", None)),
    "MR-DS1-WHT": ("229.00", "A stack of paper, scanned in one go.",
        ("A white desktop document scanner with a 50-sheet feeder that folds up "
        "on top. It scans both sides of each page at once."),
        ("Document scanner", "Duplex, 600 dpi", "Wi-Fi, USB-C", "A4, 50-sheet feeder",
         "35 pages a minute")),
    "MR-PS1-BLK": ("99.00", "A scanner that fits in a bag.",
        ("A slim black bar-shaped scanner that feeds one sheet at a time. "
        "It runs from a USB cable, with no plug needed."),
        ("Portable scanner", "Single-sided, 600 dpi", "USB-C", "A4, single sheet",
         "8 seconds a page")),
    "MR-LP1-WHT": ("59.00", "Labels for parcels and shelves.",
        ("A small white label printer with a roll of labels inside a clear window. "
        "It prints without ink, using heat."),
        ("Thermal label printer", "Black, 300 dpi", "Bluetooth, USB", "Label rolls up to 62 mm",
         "60 labels a minute")),

    # --- networking: Type, Wi-Fi, Ports, Coverage, Speed ---
    "KD-R5-WHT": ("89.00", "Good Wi-Fi for a small home.",
        ("A white Wi-Fi 6 router with four fold-down antennas and a row of status "
        "lights on the front."),
        ("Router", "Wi-Fi 6, dual band", "4 x Gigabit Ethernet", "Up to 120 square metres",
         "Up to 3 Gbps")),
    "KD-R7-BLK": ("299.00", "Fast Wi-Fi for every room.",
        ("A black Wi-Fi 7 router shaped like a short tower, with the antennas built in. "
        "It has a 10 Gb port for the fastest broadband."),
        ("Router", "Wi-Fi 7, tri band", "10 Gb WAN, 4 x 2.5 Gb Ethernet",
         "Up to 230 square metres", "Up to 19 Gbps")),
    "KD-M6-WHT": ("249.00", "Wi-Fi that reaches the far rooms.",
        ("Three small white mesh units, each a soft-edged cube, that work as one network. "
        "Put one near the router and the others where the signal drops."),
        ("Mesh system, 3 units", "Wi-Fi 6, dual band", "2 x Gigabit Ethernet per unit",
         "Up to 450 square metres", "Up to 3 Gbps")),
    "KD-M6A-WHT": ("99.00", "One more room, covered.",
        "A single white M6 mesh unit, a soft-edged cube that adds to an existing M6 network.",
        ("Mesh unit", "Wi-Fi 6, dual band", "2 x Gigabit Ethernet", "Up to 150 square metres",
         "Up to 3 Gbps")),
    "KD-M7-WHT": ("599.00", "The fastest Wi-Fi, everywhere.",
        ("Three white Wi-Fi 7 mesh units, each a tall rounded column, for large homes "
        "and offices. Each unit has a 2.5 Gb wired port."),
        ("Mesh system, 3 units", "Wi-Fi 7, tri band", "2 x 2.5 Gb Ethernet per unit",
         "Up to 680 square metres", "Up to 11 Gbps")),
    "KD-AP6-WHT": ("149.00", "Office Wi-Fi from the ceiling.",
        ("A flat, round white access point that mounts on a ceiling or wall. "
        "One network cable brings it data and power."),
        ("Access point", "Wi-Fi 6, dual band", "Gigabit Ethernet, PoE powered",
         "Up to 140 square metres", "Up to 3 Gbps")),
    "KD-X1-WHT": ("39.00", "Fill a Wi-Fi gap.",
        ("A small white range extender that plugs straight into a wall socket, "
        "with two short antennas at the top."),
        ("Range extender", "Wi-Fi 5, dual band", "Gigabit Ethernet", "Adds up to 90 square metres",
         "Up to 1.2 Gbps")),
    "KD-PL2-WHT": ("59.00", "Wired internet through the mains.",
        ("Two white plug-in adapters that carry your network over the home's "
        "electrical wiring. Each has an Ethernet port underneath."),
        ("Powerline kit, 2 adapters", None, "Gigabit Ethernet per adapter",
         "Any socket on the same circuit", "Up to 1 Gbps")),
    "CD-S5-GRY": ("19.00", "Five ports from one.",
        ("A small grey metal desktop switch with five Ethernet ports along the front. "
        "Plug it in and it works."),
        ("Unmanaged switch", None, "5 x Gigabit Ethernet", None, "1 Gbps per port")),
    "CD-S8-GRY": ("29.00", "Eight ports for a busy desk.",
        ("A grey metal desktop switch with eight Ethernet ports and wall-mount slots "
        "underneath. No set-up needed."),
        ("Unmanaged switch", None, "8 x Gigabit Ethernet", None, "1 Gbps per port")),
    "CD-S16P-BLK": ("229.00", "Power and data down one cable.",
        ("A black 16-port rack-mount switch that powers cameras, phones and access "
        "points over their network cables. Ears for a 19-inch rack come in the box."),
        ("PoE switch", None, "16 x Gigabit Ethernet PoE+, 2 x SFP", None,
         "1 Gbps per port, 150 W PoE")),
    "CD-S24-BLK": ("349.00", "A managed switch for the office rack.",
        ("A black 24-port managed switch for a 19-inch rack, with VLANs and a web "
        "dashboard for setting up the network."),
        ("Managed switch", None, "24 x Gigabit Ethernet, 4 x 10 Gb SFP+", None,
         "1 Gbps per port, 10 Gbps uplinks")),
}


def _build() -> dict[str, dict]:
    category = {sku: cat for sku, _slug, _name, _brand, cat in PRODUCTS}
    content: dict[str, dict] = {}
    for sku, (price, tagline, description, values) in _RAW.items():
        cat = category[sku]
        price_d = Decimal(price)
        ratio = INK_COST_RATIO if sku in INK_SKUS else COST_RATIO[cat]
        cost = (price_d * Decimal(ratio)).quantize(Decimal("0.01"), ROUND_HALF_UP)
        content[sku] = {
            "price": price,
            "unit_cost": str(cost),
            "tagline": tagline,
            "description": description,
            "specs": [{"label": label, "value": value}
                      for label, value in zip(ARM_LABELS if sku in ARM_SKUS else LABELS[cat], values, strict=True)
                      if value is not None],
        }
    return content


CONTENT: dict[str, dict] = _build()


# --- stock profiles ---------------------------------------------------------------
# How the shop stocks each sellable product (every active one except the scenario
# products, whose stock is fixed). scripts/seed.py's STOCK_PROFILES turns each
# profile into an opening stock, a restock batch and a restock trigger:
#   deep      cheap best sellers, kept in big numbers
#   standard  most of the range
#   lean      products held in small numbers, restocked a few at a time
#   slow      dear products that sell a few at a time
StockProfile = Literal["deep", "standard", "lean", "slow"]

_PROFILE_SKUS: dict[str, tuple[str, ...]] = {
    "deep": (
        "HD-QUILL-GRY", "HD-REST-GRY", "HD-FELT-GRY", "MR-W1-BLK", "MR-M2-WHT",
        "KS-GLIDE-BLU", "CD-C2-BLK", "CD-HD2-BLK", "CD-DP2-BLK", "MR-A1-WHT", "MR-P65-WHT",
        "FN-CA1-BLK", "FN-CAT6-BLU", "FN-M1-BLK", "FN-M3-GRY", "FN-K1-BLK",
        "WD-INK2-BLK", "CD-S5-GRY", "SV-EB1-BLK",
    ),
    "lean": (
        "VD-S13-SLV", "VD-GO12-SLV", "FN-X13-BLK", "FN-L15P-SLV", "AS-W34-BLK",
        "TS-DR1-BLK", "CD-D16-GRY", "KD-R7-BLK", "KD-AP6-WHT", "CD-S16P-BLK", "WD-L4-WHT",
        "WD-P3-BLK", "MR-DS1-WHT", "SV-NC7-BLK", "SV-ST2-WHT", "OR-C1-BLK", "MR-PAD1-GRY",
        "HD-LTHR-BRN",
        # the seed's run-out products: popular, but held lean
        "WD-INK2-CMY", "LM-C1-BLK", "MR-H2-BLK", "CD-H7-GRY",
    ),
    "slow": (
        "VD-P16-GRY", "VD-P14-GRY", "VD-S15-SLV", "VD-F14-GRY", "VD-D27-SLV", "AS-O32-BLK",
        "AS-U32-SLV", "WD-L8-GRY", "KD-M7-WHT", "CD-S24-BLK", "WR-LIFT-WHT", "FN-X14-BLK",
    ),
}
# The scenario products' stock is set by the seed itself, so they have no profile.
_FIXED_STOCK = {LIMITED_SKU, SOLD_OUT_SKU, *LOW_STOCK_SKUS}


def _profiles() -> dict[str, StockProfile]:
    named = {sku: profile for profile, skus in _PROFILE_SKUS.items() for sku in skus}
    profiles = {sku: named.get(sku, "standard") for sku, *_ in PRODUCTS
                if sku != DISCONTINUED_SKU and sku not in _FIXED_STOCK}
    if unknown := set(named) - set(profiles):
        raise ValueError(f"stock profiles name unknown or unsellable skus: {sorted(unknown)}")
    return profiles


STOCK_PROFILE: dict[str, StockProfile] = _profiles()
