import html
import re
from datetime import datetime

from . import work24
from .posting_page import visible_text


REGIONS = {
    "서울": "서울", "부산": "부산", "대구": "대구", "인천": "인천", "대전": "대전",
    "울산": "울산", "세종": "세종", "경기": "경기", "강원": "강원", "제주": "제주",
    "광주": "광주", "전남광주": "광주", "경북대구": "대구",
    "충북": "충북", "충청북": "충북", "충남": "충남", "충청남": "충남",
    "전북": "전북", "전라북": "전북", "전남": "전남", "전라남": "전남",
    "경북": "경북", "경상북": "경북", "경남": "경남", "경상남": "경남",
}


def province(value):
    # Resolve a leading administrative region. A station or venue name may be ambiguous.
    if value.strip().startswith("광주시 "):
        return "경기"
    for prefix in sorted(REGIONS, key=len, reverse=True):
        if re.match(re.escape(prefix) + r"(?:특별자치도|특별자치시|특별시|광역시|도|시)?(?:\s|$)", value.strip()):
            return REGIONS[prefix]
    city_center = re.match(r"^(서울|인천|대전|울산|부산|대구|광주)(?:동부|서부|남부|북부)?고용",value.strip())
    if city_center:
        return city_center[1]
    return ""


DAY = r"\d{4}[-./]\s*\d{1,2}[-./]\s*\d{1,2}"
CLOCK = r"\d{1,2}:\d{2}"


def timed_window(text):
    """Accept one explicit same-day time range; leave multi-day/ambiguous periods unknown."""
    dates = [datetime.strptime(re.sub(r"[-./]\s*", "-", d), "%Y-%m-%d").date()
             for d in re.findall(DAY, text)]
    clocks = re.findall(CLOCK, text)
    if len(set(dates)) != 1 or len(clocks) != 2 or not re.search(CLOCK+r"\s*[~～–\-]\s*"+CLOCK, text):
        return None
    start, end = [datetime.combine(dates[0], datetime.strptime(c,"%H:%M").time()) for c in clocks]
    return (start,end) if start < end else None


def read_window(text):
    try:
        return timed_window(text)
    except ValueError:
        return None




NON_ATTEND = r"접수|마감|발표|합격자\s*조회|서류\s*제출"
ATTEND = r"면접|필기|실기|인성검사|적성검사|채용검진|교육"
WORK = r"근무(?:지|장소|지역|처)|배치(?:될|장소|부서|지점)?|근무\s*장소"


def stage_record(name, content, role="", venue=""):
    if not re.search(ATTEND, name) or re.search(NON_ATTEND, name):
        return None
    uncertain = re.search(r"미정|추후|개별\s*(?:통보|안내|배정)|선택|택일|예정|변경|잠정|지원자별|택\s*1|선착순", content)
    window = None if uncertain or re.search(NON_ATTEND, content) else read_window(content)
    if venue and (read_window(venue) or re.search(r"\d{1,2}:\d{2}|필수|통보|추후|미정",venue)):
        venue = ""
    required = bool(re.search(r"필수\s*(?:참석|응시|교육|전형|면접)|(?:참석|응시|교육|면접)\s*필수|전원\s*(?:참석|응시)|반드시\s*(?:참석|응시)", content)) and not bool(
        re.search(r"선택|면제|필수.{0,5}(?:아님|아니|없)|불참\s*가능", content))
    online = bool(re.search(r"온라인|비대면|화상", content))
    onsite = bool(re.search(r"(?<!비)대면|현장", content))
    mode = "온라인" if online and not onsite else "대면" if onsite and not online else "방식 미정"
    return {"name": name, "role": role, "mode": mode, "required": required,
            "start": window[0].isoformat() if window else None, "end": window[1].isoformat() if window else None,
            "venue": venue if venue and venue in content and not online and not uncertain and
            re.search(r"(?:장소|면접장|교육장)\s*[:：·]\s*" + re.escape(venue), content)
            and not re.search(WORK, content) else ""}



def published_stages(root):
    def walk(node, inherited=""):
        role = work24.field(node,"empRecrNm") or inherited
        name = work24.field(node,"selsNm")
        if name:
            content = visible_text(html.unescape(work24.field(node,"selsSchdCont")))
            venue = re.search(r"(?:장소|면접장|교육장)\s*[:：]\s*([^,;\n·]{2,90})",content)
            s = stage_record(name, content, role, venue[1].strip() if venue else "")
            if s:
                yield s, content or name
        for child in node:
            yield from walk(child,role)
    return list(walk(root))


def opening_facts(root):
    regions = list(dict.fromkeys(part.strip() for n in root.iter("workRegionNm")
                                 for part in re.split(r"[,/|·]", n.text or "") if part.strip()))
    stages = []
    published = [s for s,_ in published_stages(root)]
    for s in published:
        possible = {(p["start"],p["end"]) for p in published if p["name"]==s["name"] and p["start"]}
        confirmed = s["required"] and not s["role"] and s["start"] and len(possible)==1
        window = (datetime.fromisoformat(s["start"]),datetime.fromisoformat(s["end"])) if confirmed else None
        stages.append((s["name"],window))
    workplaces = []
    for node in root.iter():
        if node.find("workRegionNm") is None:
            continue
        content = html.unescape(work24.field(node, "jobCont"))
        address = re.search(r"(?:근무지|근무장소|근무 지역)\s*[:：]\s*([^\n<>;]{2,90}?(?:로|길)\s*\d+(?:-\d+)?)(?=\s|[,.(<]|$)",content)
        if address:
            line = re.split(r"[\n<>;]", content[address.start():], maxsplit=1)[0]
            if re.search(ATTEND + r"|예정|미정|후보|또는|추후|아님|변경",line):
                address = None
        workplaces.append(address[1].strip() if address else "")
    destination = workplaces[0] if workplaces and len(set(workplaces))==1 else ""
    return regions, destination, stages
