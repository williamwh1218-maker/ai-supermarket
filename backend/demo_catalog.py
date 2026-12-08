"""Fixed demo catalog for the local supermarket demo.

Customer recommendations, merchant templates, and standard checks live here.
They do not read the merchant product table, review rows, or selection rows.
A scene label is stored as authored copy. Nothing in this module sets
「已检测」 or 「未检测」 from whether a report object is present.
"""

from __future__ import annotations

import copy
import re

MAX_PRODUCTS_PER_RESPONSE = 4

REPORT_LABELS = ("模拟资料", "商家提供 · 平台仅展示")

CHAT_DISCLAIMER = (
    "场景字样来自固定脚本里的 scene_label。"
    "本接口不根据商家有没有提交报告推断检测状态，"
    "也不根据平台核验结果生成检测标记。"
)

_SPACE_RE = re.compile(r"\s+")


def _report(
    report_id: str,
    subject: str,
    number: str,
    excerpt: str,
) -> dict:
    return {
        "id": report_id,
        "simulated_material": True,
        "platform_role": "display_only",
        "labels": list(REPORT_LABELS),
        "title": "演示用报告摘录",
        "demo_subject": subject,
        "rows": [
            {"label": "报告编号", "value": number},
            {"label": "检测机构", "value": "演示机构，非真实送检"},
            {"label": "日期", "value": "2026-01-15（演示日期）"},
        ],
        "excerpt": excerpt,
    }


CLOTH_FIELDS = (
    {"key": "material", "label": "材质", "form": "material"},
    {"key": "dimensions", "label": "尺寸", "form": "size"},
    {"key": "weight", "label": "重量", "form": "weight"},
    {"key": "fabric", "label": "面料", "form": "fabric"},
    {"key": "wet_thickness", "label": "湿水后厚度", "form": "thickness"},
)

BAG_FIELDS = (
    {"key": "film_material", "label": "薄膜材质", "form": "film_material"},
    {"key": "film_thickness", "label": "薄膜厚度", "form": "film_thickness"},
    {"key": "bag_size", "label": "袋子尺寸", "form": "bag_size"},
    {"key": "load_capacity", "label": "标称承重", "form": "load_capacity"},
    {"key": "closure", "label": "封口方式", "form": "closure"},
)

TEMPLATES = (
    {
        "id": "cleaning_cloth",
        "label": "抹布",
        "demo_tag": "演示",
        "fields": CLOTH_FIELDS,
        "prefill": {
            "name": "演示·超细纤维抹布",
            "brand": "演示品牌甲",
            "qty": "5片/袋",
            "spec": "30 × 30 cm",
            "price": "12.00",
            "features": "演示用产品特点：可擦拭台面。不是检测结果。",
            "source": "演示商家所述，未经平台核验",
            "material": "超细纤维（演示）",
            "size": "30 × 30 cm",
            "weight": "约 40 g/片（演示）",
            "fabric": "超细纤维织物（演示）",
            "thickness": "约 0.2 cm（演示）",
            "standard": "FZ/T 64043-2014",
            "claims": "商家声明：供厨房台面反复擦拭。此为申报声明，不是检测结论。",
        },
        "standards": (
            {
                "number": "FZ/T 64043-2014",
                "name": "擦拭用高吸水纤维织物",
                "source_url": "https://std.samr.gov.cn/hb/search/stdHBDetailed?id=8B1827F1C8AFBB19E05397BE0A0AB44A",
                "check": "已核对",
                "applicable": True,
                "note": "全国标准信息公共服务平台收录的纺织行业标准，名称与擦拭清洁织物相符，可作为抹布演示模板的执行标准。",
            },
            {
                "number": "GB/T 22864-2020",
                "name": "毛巾",
                "source_url": "https://openstd.samr.gov.cn/bzgk/std/newGbInfo?hcno=909319312713D90EE3692AF2886AD818",
                "check": "待确认",
                "applicable": False,
                "note": "国家标准全文公开系统中的名称是毛巾。不能据此确认它就是抹布的执行标准。",
            },
            {
                "number": "GB/T 38417-2019",
                "name": "纺织机械与附件 电子经停装置用停经杆",
                "source_url": "https://openstd.samr.gov.cn/bzgk/std/newGbInfo?hcno=DF119D0E309803C1F0C36E9087E22DFD",
                "check": "待确认",
                "applicable": False,
                "note": "公开系统中的名称是纺织机械零件。市面有人把这个编号写成超细纤维清洁布，本目录不能核实，标为待确认。",
            },
        ),
        "report_demo": _report(
            "cleaning-cloth-report",
            "抹布演示",
            "DEMO-CLOTH-001",
            "演示摘录：只复述申报里的材质栏。这段文字是模拟资料，平台不据此作出检测结论。",
        ),
    },
    {
        "id": "garbage_bag",
        "label": "垃圾袋",
        "demo_tag": "演示",
        "fields": BAG_FIELDS,
        "prefill": {
            "name": "演示·平口塑料垃圾袋",
            "brand": "演示品牌乙",
            "qty": "20只/卷",
            "spec": "45 × 50 cm",
            "price": "9.90",
            "features": "演示用产品特点：家用平口袋。不是检测结果。",
            "source": "演示商家所述，未经平台核验",
            "material": "聚乙烯（演示）",
            "size": "45 × 50 cm",
            "weight": "演示占位，不作为垃圾袋核验项",
            "fabric": "演示占位，不作为垃圾袋核验项",
            "thickness": "演示占位，不作为垃圾袋核验项",
            "film_material": "聚乙烯（演示）",
            "film_thickness": "约 0.02 mm（演示）",
            "bag_size": "45 × 50 cm（演示）",
            "load_capacity": "标称 5 kg（演示）",
            "closure": "平口（演示）",
            "standard": "GB/T 24454-2009",
            "claims": "商家声明：家用平口垃圾袋。此为申报声明，不是检测结论。",
        },
        "standards": (
            {
                "number": "GB/T 24454-2009",
                "name": "塑料垃圾袋",
                "source_url": "https://openstd.samr.gov.cn/bzgk/std/newGbInfo?hcno=A04C8F83D0D6F6473B9A096DF16D8E15",
                "check": "已核对",
                "applicable": True,
                "note": "国家标准全文公开系统收录，中文名称是塑料垃圾袋，标准状态显示为现行。",
            },
            {
                "number": "GB/T 38082-2019",
                "name": "生物降解塑料购物袋",
                "source_url": "https://openstd.samr.gov.cn/bzgk/std/newGbInfo?hcno=A7873D2AE022DE73193AD1A1A1DFCA28",
                "check": "待确认",
                "applicable": False,
                "note": "官方公开名称是生物降解塑料购物袋，不是垃圾袋。本目录不能把它核成垃圾袋执行标准，标为待确认。",
            },
        ),
        "report_demo": _report(
            "garbage-bag-report",
            "垃圾袋演示",
            "DEMO-BAG-001",
            "演示摘录：只复述申报里的尺寸栏。这段文字是模拟资料，平台不据此作出检测结论。",
        ),
    },
)

FIXED_TURNS = (
    {
        "role": "user",
        "text": "帮我看厨房抹布和家用垃圾袋，给我能比较的几件就行。",
    },
    {
        "role": "assistant",
        "text": (
            "这是固定的演示回复，不读取商家刚提交或正在审核的商品。"
            "下面最多四件，都是演示资料。"
            "带「已检测（模拟）」或「未检测（模拟）」的字样只属于这段演示脚本，不是真实检测状态。"
        ),
        "products": (
            {
                "id": "demo-cloth-script-mark",
                "name": "演示·超细纤维抹布",
                "brand": "演示品牌甲",
                "price": "12.00",
                "specification": "30 × 30 cm",
                "scene_label": "已检测（模拟）",
                "report": _report(
                    "cleaning-cloth-report",
                    "抹布演示",
                    "DEMO-CLOTH-001",
                    "演示摘录：脚本里这件带了模拟报告。报告存在本身不是检测结论。",
                ),
            },
            {
                "id": "demo-bag-script-mark",
                "name": "演示·平口塑料垃圾袋",
                "brand": "演示品牌乙",
                "price": "9.90",
                "specification": "45 × 50 cm",
                "scene_label": "未检测（模拟）",
                "report": None,
            },
            {
                "id": "demo-cloth-report-without-mark",
                "name": "演示·木浆棉抹布",
                "brand": "演示品牌丙",
                "price": "15.00",
                "specification": "20 × 20 cm",
                "scene_label": None,
                "report": _report(
                    "cleaning-cloth-report",
                    "抹布演示",
                    "DEMO-CLOTH-002",
                    "演示摘录：这件有模拟报告，但脚本没有写检测标记。",
                ),
            },
            {
                "id": "demo-bag-without-report-or-mark",
                "name": "演示·抽绳垃圾袋",
                "brand": "演示品牌丁",
                "price": "11.50",
                "specification": "45 × 50 cm",
                "scene_label": None,
                "report": None,
            },
            {
                "id": "demo-dropped-fifth",
                "name": "第五件演示商品不展示",
                "brand": "演示品牌戊",
                "price": "1.00",
                "specification": "不展示",
                "scene_label": None,
                "report": None,
            },
        ),
    },
)


def _normalize(value: str) -> str:
    text = value.strip().upper()
    text = text.replace("－", "-").replace("—", "-").replace("–", "-").replace("／", "/")
    return _SPACE_RE.sub("", text)


def _standard_public(standard: dict) -> dict:
    return {
        "number": standard["number"],
        "name": standard["name"],
        "source_url": standard["source_url"],
        "check": standard["check"],
        "applicable": standard["applicable"],
        "note": standard["note"],
    }


def _template_public(template: dict) -> dict:
    return {
        "id": template["id"],
        "label": template["label"],
        "demo_tag": template["demo_tag"],
        "fields": [dict(field) for field in template["fields"]],
        "prefill": dict(template["prefill"]),
        "standards": [_standard_public(item) for item in template["standards"]],
        "report_demo": copy.deepcopy(template["report_demo"]),
    }


def template_by_id(category_id: str) -> dict | None:
    for template in TEMPLATES:
        if template["id"] == category_id:
            return template
    return None


def public_templates() -> dict:
    return {
        "demo": True,
        "templates": [_template_public(template) for template in TEMPLATES],
    }


def match_execution_standard(raw: str) -> dict:
    """Match an execution standard to a demo category.

    Only a catalog row that is both 已核对 and applicable selects a category.
    待确认 rows keep their official name and URL but do not open category fields.
    """

    if not isinstance(raw, str):
        raw = ""
    text = raw.strip()
    normalized = _normalize(text) if text else ""
    if normalized:
        for template in TEMPLATES:
            for standard in template["standards"]:
                if _normalize(standard["number"]) != normalized:
                    continue
                applicable = bool(standard["applicable"] and standard["check"] == "已核对")
                return {
                    "input": text,
                    "normalized": normalized,
                    "category_id": template["id"] if applicable else None,
                    "category_label": template["label"] if applicable else None,
                    "standard": _standard_public(standard),
                    "fields": [dict(field) for field in template["fields"]] if applicable else [],
                }
    return {
        "input": text,
        "normalized": normalized,
        "category_id": None,
        "category_label": None,
        "standard": {
            "number": text,
            "name": "",
            "source_url": "",
            "check": "待确认",
            "applicable": False,
            "note": "本地目录没有核对到这个标准号，不能确认名称和官方出处。",
        },
        "fields": [],
    }


def report_by_id(report_id: str) -> dict | None:
    for template in TEMPLATES:
        report = template["report_demo"]
        if report["id"] == report_id:
            stored = copy.deepcopy(report)
            stored["labels"] = list(REPORT_LABELS)
            stored["simulated_material"] = True
            stored["platform_role"] = "display_only"
            return stored
    return None


def customer_chat() -> dict:
    turns = []
    for turn in FIXED_TURNS:
        item = {"role": turn["role"], "text": turn["text"]}
        if "products" in turn:
            item["products"] = copy.deepcopy(turn["products"][:MAX_PRODUCTS_PER_RESPONSE])
        turns.append(item)
    return {
        "demo": True,
        "source": "fixed-demo-script",
        "independent_of_merchant_submissions": True,
        "max_products_per_response": MAX_PRODUCTS_PER_RESPONSE,
        "disclaimer": CHAT_DISCLAIMER,
        "turns": turns,
    }
