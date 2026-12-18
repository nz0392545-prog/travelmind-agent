"""Resolve a destination cover from bundled art or Wikimedia Commons."""

import base64
import json
import re
import unicodedata
from dataclasses import dataclass
from functools import lru_cache
from html import unescape
from pathlib import Path
from urllib.parse import quote, urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

ASSETS = Path(__file__).with_name("assets")
TIMEOUT = 2.5
MAX_IMAGE_BYTES = 1_600_000
LOCAL_COVERS = {
    "合肥": ("hefei.svg", "合肥天鹅湖", 50),
    "杭州": ("west-lake.webp", "杭州西湖", 55),
    "北京": ("beijing.webp", "北京故宫", 32),
    "上海": ("shanghai.webp", "上海黄浦江", 14),
    "成都": ("chengdu.webp", "成都安顺廊桥", 49),
    "三亚": ("sanya.webp", "三亚亚龙湾", 62),
}
ALIASES = {
    **{f"{city}市": city for city in LOCAL_COVERS},
    "hangzhou": "杭州",
    "west lake": "杭州",
    "西湖": "杭州",
    "hefei": "合肥",
    "beijing": "北京",
    "shanghai": "上海",
    "chengdu": "成都",
    "sanya": "三亚",
}
IMAGE_TYPES = {"image/jpeg", "image/png", "image/webp"}
NAME_PATTERN = re.compile(r"[\w .·・'’()-]{1,50}", flags=re.UNICODE)


@dataclass(frozen=True)
class Cover:
    data_uri: str
    credit: str
    source_url: str = ""
    license: str = ""
    license_url: str = ""
    position_y: int = 55


def normalized_destination(destination):
    return " ".join(unicodedata.normalize("NFKC", destination).split())


def data_uri(body, content_type):
    return f"data:{content_type};base64,{base64.b64encode(body).decode('ascii')}"


@lru_cache(maxsize=8)
def local_cover(city):
    filename, location, position_y = LOCAL_COVERS[city]
    image = ASSETS / filename
    if image.is_file():
        return Cover(
            data_uri(image.read_bytes(), "image/svg+xml" if image.suffix == ".svg" else "image/webp"),
            f"{location} · 插画" if image.suffix == ".svg" else f"{location} · AI 插图",
            position_y=position_y,
        )
    return None


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def fetch(url, limit):
    request = Request(url, headers={"User-Agent": "TravelMind/1.0 (educational itinerary planner)"})
    with build_opener(NoRedirect).open(request, timeout=TIMEOUT) as response:
        content = response.read(limit + 1)
        if len(content) > limit:
            raise ValueError("Media response exceeds the size limit")
        return content, response.headers.get_content_type()


def query(domain, **params):
    url = f"https://{domain}/w/api.php?" + urlencode(
        {"action": "query", "format": "json", "formatversion": 2, **params}
    )
    content, _ = fetch(url, 350_000)
    pages = json.loads(content).get("query", {}).get("pages", [])
    return pages[0] if pages else {}


def commons_cover(destination):
    # Use the named place's article and require geographic coordinates.
    language = "zh" if re.search(r"[\u3400-\u9fff]", destination) else "en"
    page = query(
        f"{language}.wikipedia.org",
        titles=destination,
        redirects=1,
        prop="pageimages|coordinates|pageprops",
        ppprop="disambiguation",
        piprop="name|thumbnail",
        pithumbsize=960,
    )
    if not page.get("coordinates") or "disambiguation" in page.get("pageprops", {}):
        return None
    filename = page.get("pageimage", "")
    stem, extension = filename.lower().rsplit(".", 1) if "." in filename else ("", "")
    if extension not in {"jpg", "jpeg", "png", "webp"}:
        return None
    if re.search(r"(^|[ _-])(flag|map|seal|logo|emblem|locator|coa)([ _-]|$)", stem):
        return None

    image = page.get("thumbnail", {})
    thumbnail = urlsplit(image.get("source", ""))
    if (
        thumbnail.scheme != "https"
        or thumbnail.netloc not in {"upload.wikimedia.org", "thumb.wikimedia.org"}
        or not thumbnail.path.startswith(("/wikipedia/commons/", "/commons/"))
    ):
        return None
    if image.get("width", 0) < 450 or image.get("height", 0) < 210:
        return None

    file_page = query(
        "commons.wikimedia.org",
        titles=f"File:{filename}",
        prop="imageinfo",
        iiprop="extmetadata",
        iiextmetadatafilter="Artist|LicenseShortName|LicenseUrl",
    )
    info = file_page.get("imageinfo", [])
    metadata = info[0].get("extmetadata", {}) if info else {}
    license_name = metadata.get("LicenseShortName", {}).get("value", "")
    license_url = metadata.get("LicenseUrl", {}).get("value", "")
    license_parts = urlsplit(license_url)
    if (
        license_parts.scheme != "https"
        or license_parts.netloc != "creativecommons.org"
        or not re.match(r"^/(licenses/(by|by-sa)/[0-9]|publicdomain/(zero|mark)/)", license_parts.path)
    ):
        return None
    artist_html = metadata.get("Artist", {}).get("value", "")
    artist = " ".join(unescape(re.sub(r"<[^>]*>", "", artist_html)).split())
    if not artist or len(artist) > 150:
        return None

    # Drop optional tracking query parameters and store only validated raster images.
    body, content_type = fetch(thumbnail._replace(query="", fragment="").geturl(), MAX_IMAGE_BYTES)
    if content_type not in IMAGE_TYPES:
        return None
    source = "https://commons.wikimedia.org/wiki/File:" + quote(filename.replace(" ", "_"))
    return Cover(data_uri(body, content_type), artist, source, license_name, license_url)


def destination_cover(destination, lookup):
    name = normalized_destination(destination)
    local_name = ALIASES.get(name.casefold(), name)
    if local_name in LOCAL_COVERS:
        return local_cover(local_name)
    if not NAME_PATTERN.fullmatch(name) or not any(character.isalpha() for character in name):
        return None
    return lookup(name)
