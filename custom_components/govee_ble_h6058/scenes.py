"""Scenes of the Govee app: name, code and animation data.

From Govee's public scene library (light-effect-libraries?sku=H6058, 2026-12-31).
"""

from __future__ import annotations

from base64 import b64decode
from dataclasses import dataclass


@dataclass(frozen=True)
class Scene:
    """One scene: the code that selects it and the animation uploaded before."""

    code: int
    params: bytes


# ruff: noqa: E501
_H6058: dict[str, tuple[int, str]] = {
    "Hills": (1098, "gwL/6P8KAP/pMgoABAD/UAD/ADL/AHj/AA=="),
    "Cornfield": (1099, "gwL/6P8UAP/oZBQAA///AP+yAP//AA=="),
    "Canyon": (1100, "lQT/6OYFAP8eAAAA/+j/BQD8AAYAAP/o5gUAtAAAAAD/6P8FALQHAAAA"),
    "Deep sea": (1101, "kwL/6f8UAACU///oZAIAAFb/"),
    "Flower Field": (1102, "gwL/6WQeAP/p/x4AB/8AAP9/AP//AAD/AAAA/wD//4sA/w=="),
    "Firefly": (1103, "gwL/6/8UAP/pCgoAAv//AP//AA=="),
    "Karst Cave": (
        1104,
        "lQj/6R4UAAAA/wAA/+j/FAAA//8AAP///xQAAAD/AAD//x4KAAAA/wAA////FACLAP8AAP///xQA/38AAAD///8UAAD/AAAA////FAD//wAAAA==",
    ),
    "Morning": (1105, "kwT/yAwFAP+MAv/SZAEA/9kA/+GHBQD/8zL/75YEAP///w=="),
    "Night": (1106, "gwL/5qAKAP/m/woAAx4A/wAA/wAy/w=="),
    "Lightning": (
        1107,
        "kwj///8EAP//////AAQA////////BAD//////wAEAP///////wQA//////8ABAD/////6/8FAP//////ACgA////",
    ),
    "Universe": (1108, "kwT/4SgBAAAA///c/zIASwD//+EoAQAAAP//3P8BAP///w=="),
    "Bonfire": (1109, "kwX/8/8BAP8UAP/z/wEA/xQA//P/AQD/FAD/+h4FAP8yAP/6UAUA/zIA"),
    "Moonlight": (1110, "kwP/vmkCAP////+5aQoA/+Gq/75kAgD/4a8="),
    "Night Light": (1111, "gwH/ACgAAAH/jBQ="),
    "Afternoon": (1112, "gwL/1ygUAP/I/ygAAf+WMg=="),
    "Rainbow": (1131, "gwH/6/8PAAf/AAD/fwD//wAA/wAAAP8A//+LAP8="),
    "Meteor": (1132, "kwT/60YCAACY///+8AIAAAD///j/AgD/5nH/+gABAP/mcQ=="),
    "Aurora": (1133, "gwH/7P8oAAQy/zIA//8AZP+Wlv8="),
    "Sunset Glow": (1134, "gwX/4zIFAP/ruggA/+spBgD/6+cKAP/z/wUAA/9/AP9iAP9ZAA=="),
    "Forest": (1135, "gwb/4zIFAP/kuggA/9UpBgD/5+cKAP/z/wUA/+3/CAADAP8Arv8A//8A"),
    "Candlelight": (1113, "gwL/6P8AAP/sMgAAAv8WANwAAA=="),
    "Siren": (1114, "gwf/9wAAAP/3/wAA//cAAAD/9/8AAP/3AAAA//f/AAD/9wAAAAP/AAAAAP////8="),
    "Dance Party": (1115, "gwL/7v8UAP/rHhQAB4sA//8AAAD//wAA/wD/AP9/AP//AA=="),
    "Party": (1116, "gwH/+voDAAXwAB4A/wAAAP/s//+EAP8="),
    "Fireworks": (
        1117,
        "lRL/8ABkAP///wAA//+WAgD///8AAP/3/wEA////AAD//x4CAP///wAA//f/AgD/AAAAAP//HgIA/wAAAAD/9/8CAP9/AAAA//8eAgD/fwAAAP/3/wIA//8AAAD//x0CAP//AAAA//f/AgAA/wAAAP//HwIAAP8AAAD/9/8CAAAA/wAA//8eAgAAAP8AAP/3/wIAAP//AAD//x4CAAD//wAA//f/AgCLAP8AAP//HgIAiwD/AAA=",
    ),
    "Reading": (1118, "gwH/AP8AAAH/lmQ="),
    "Disco": (1119, "gwL/9v8CAP/2AAIABYsA//8AAAD//wAA/wD/AA=="),
    "Work": (1120, "gwH/AP8AAAH///8="),
    "Sports": (1136, "gwID9QAKAAf1/woABAD/////AJn/AID//w=="),
    "Game": (1137, "gwL/9SgKAP/1/xQAAzIy//8AAJYA/w=="),
    "Valentine's Day": (1121, "gwL/6WQKAP/n/ygAAf8yMg=="),
    "Christmas": (
        1122,
        "kwr//v8yAP8AAP/+/zIAAP8A//7/MgD/AAD//v8yAAD/AP/+/zIA//8A//7/GQD/AAD//v8ZAAD/AP/+/xkA/wAA//7/GQAA/wD//v8ZAP//AA==",
    ),
    "Mother's Day": (1123, "gwL/1ygKAP/I/xQAAf8yyA=="),
    "Halloween": (1124, "gwf/6wAUAP/z/1AA//MACgD/9f8yAP/1AAoA//X/CgD/9QAKAAL/HgD/WgA="),
    "Ghost": (
        1138,
        "kw3/8OUeADwA////5R4AAAD///7/BAD/AAD//iUUAP8AAP/6/wQA/wAA//4oFAD/AAD//v8oAAAA///+AAQA//////7/BAD/AAD//gACAP/////+/wQA/wAA//8AAQD///////8KAP8AAA==",
    ),
    "Warm": (1125, "gwL/5v8FAP/mUAAAA/9/AP9aAP90AA=="),
    "Romantic": (1126, "kwP/6P8AAIsA///oyAAAsQD//+j/AAD6AP8="),
    "Tension": (
        1127,
        "kwf///8GAP8AAP//AAYA/wAA////BgD/AAD//wAGAP8AAP///wYA/wAA//8ABgD/AAD///8yAP8AAA==",
    ),
    "Gradient": (1128, "gwH/6P9LAAf/AAD/fwD//wAA/wAAAP8A//+LAP8="),
    "Energetic": (1129, "kwX///8FAMD/AP//1wIA//cy//SABQD/8wD/+FACAAD3////UAUA/8gA"),
    "Sweet": (1139, "kwP/6ygFAP+wAP/rnwUA/38A/+v/CgD/AAA="),
    "Profound": (1140, "gwL/yCgoAP/I/ygAAQAA/w=="),
    "Rush": (1141, "AwMB/igEAP///wQA//8vBQAH/wAA/38A//8AAP8AALb/AP//vAD/"),
    "Quiet": (1142, "gwL/yCgoAP/I/ygAAQCT/w=="),
    "Breathe": (1143, "gwL/6/AFAP/rPAUAAgCp/wD//w=="),
    "Heartbeat": (
        1144,
        "kwf/60kCAP+3///1/wIA/2f///UAAgD/AAD/9f8CAP8AAP/1AAIA/wAA//BCAgAH////6e8FAAD//w==",
    ),
}

SCENES: dict[str, dict[str, Scene]] = {
    "H6058": {name: Scene(code, b64decode(params)) for name, (code, params) in _H6058.items()},
}
