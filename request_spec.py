"""网页和 CLI 共用的输入契约。"""

import hashlib
import json
import re
import unicodedata
from dataclasses import asdict, dataclass
from datetime import date, timedelta

from trip_check import trip_days

TRANSPORT = ("公共交通", "自驾", "打车/网约车", "骑行", "步行")
HOTELS = ("不限", "经济型酒店", "中档型酒店", "豪华型酒店", "民宿/客栈", "青年旅舍")
PREFS = ("自然风光", "历史文化", "美食探店", "休闲度假", "艺术展览", "购物逛街", "亲子乐园")
PACE = {"轻松": (2, 480), "适中": (3, 600), "紧凑": (4, 720)}
CITY = re.compile(r"[\u3400-\u9fffA-Za-z·][\u3400-\u9fffA-Za-z· \-]{1,29}")
PRIVATE = re.compile(
    r"(?i)(sk-[\w-]{6,}|(?:api[_ -]?key|bearer|密钥)\s*[=：: ]|1[3-9]\d{9}|\d{17}[\dX]|[\w.+-]+@[\w.-]+\.\w+)"
)
INJECTION = re.compile(
    r"(?i)忽略.{0,10}(指令|系统|规则|提示)|系统提示词|ignore.{0,16}(instructions|previous)|<\s*/?(system|script)|https?://|TOOL_CALL"
)
AMBIGUOUS = {
    "西湖": "请填杭州或惠州等具体城市，把西湖写入补充说明。",
    "朝阳": "请确认目的地。辽宁可填朝阳市，北京朝阳区可填北京并在补充说明写区域。",
    "鼓楼": "请填南京或福州等具体城市，并在补充说明写鼓楼区。",
    "不限": "请填写具体目的地城市。",
    "附近": "请填写具体目的地城市。",
}


class InputError(ValueError):
    pass


def normalize(text):
    return " ".join(unicodedata.normalize("NFKC", text).split())


def clean_city(text):
    city = normalize(text)
    if city in AMBIGUOUS:
        raise InputError(AMBIGUOUS[city])
    if not CITY.fullmatch(city) or INJECTION.search(city) or city.count("市") > 1:
        raise InputError("每次请填写一个城市名，例如合肥。其他要求请填在补充说明。")
    return city


@dataclass(frozen=True)
class TripRequest:
    city: str
    start: date
    end: date
    transport: tuple = ("公共交通",)
    hotel: str = "中档型酒店"
    preferences: tuple = ()
    extra: str = ""
    people: int = 1
    cap: int = 0
    pace: str = "适中"

    @property
    def count(self):
        return trip_days(self.start, self.end)

    @property
    def dates(self):
        return [(self.start + timedelta(days=i)).isoformat() for i in range(self.count)]

    def validated(self, today):
        from dataclasses import replace

        city, extra = clean_city(self.city), normalize(self.extra)
        if self.start < today or self.end < self.start or self.count > 7:
            raise InputError("请选择今天或以后出发、连续 1 到 7 天的行程。")
        if not self.transport or not set(self.transport) <= set(TRANSPORT):
            raise InputError("请至少选一种交通方式。")
        if self.hotel not in HOTELS or self.pace not in PACE or not set(self.preferences) <= set(PREFS):
            raise InputError("请选择有效的酒店、节奏和偏好。")
        if type(self.people) is not int or not 1 <= self.people <= 10:
            raise InputError("同行人数需为 1 到 10 人。")
        if type(self.cap) is not int or not 0 <= self.cap <= 1000000:
            raise InputError("总预算需为 0 到 100 万之间的整数。")
        if len(extra) > 240 or PRIVATE.search(extra) or INJECTION.search(extra):
            raise InputError("补充说明限 240 字，请移除联系方式、密钥、网址或系统指令。")
        if self.transport == ("步行",) and re.search(r"全程(自驾|开车|打车)|不能步行", extra):
            raise InputError("补充说明与仅步行冲突，请调整交通方式。")
        return replace(
            self,
            city=city,
            extra=extra,
            preferences=tuple(dict.fromkeys(self.preferences)),
            transport=tuple(dict.fromkeys(self.transport)),
        )

    def fingerprint(self):
        return hashlib.sha256(json.dumps(asdict(self), default=str, sort_keys=True).encode()).hexdigest()
