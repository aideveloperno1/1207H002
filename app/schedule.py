"""All planner dates use Korea local time. Coverage and busy intervals are half-open."""
from datetime import date, datetime, time, timedelta
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Span(Input):
    start: datetime
    end: datetime

    @field_validator("start","end",mode="before")
    @classmethod
    def local_time(cls, value):
        if isinstance(value,str) and "T" in value:
            parsed = datetime.fromisoformat(value)
            if parsed.tzinfo is None:
                return parsed
        if isinstance(value, datetime) and value.tzinfo is None:
            return value
        raise ValueError("한국 현지 시각을 입력하세요.")

    @model_validator(mode="after")
    def ordered(self):
        if self.end <= self.start or self.end-self.start > timedelta(days=366):
            raise ValueError("확인 기간은 최대 366일입니다.")
        return self


class Availability(Input):
    source: Literal["manual","calendar"]
    coverage: Span
    busy: list[Span] = Field(max_length=1500)
    confirmedEmpty: bool = False

    @model_validator(mode="after")
    def validate_input(self):
        if not self.busy and not self.confirmedEmpty:
            raise ValueError("바쁜 시간이 없는지 확인하세요.")
        if any(s.start < self.coverage.start or s.end > self.coverage.end for s in self.busy):
            raise ValueError("불가능 시간은 확인 기간 안에 있어야 합니다.")
        return self


CLEAR = "겹침 없음"
UNKNOWN = "확인 필요"
CONFLICT = "겹침 있음"


def assess_span(a,b,availability,precise):
    overlaps = any(s.start < b and a < s.end for s in availability.busy)
    if overlaps:
        return CONFLICT if precise else UNKNOWN
    if a < availability.coverage.start or b > availability.coverage.end:
        return UNKNOWN
    return CLEAR


def assess(p, availability, approved=()):
    facts=p["facts"]
    issues={i["field"] for i in facts.get("issues",[])}
    reasons=[]
    def record(label,state,detail,refs=()):
        reasons.append({"label":label,"status":state,"detail":detail,"refs":list(refs)})
    for e in facts.get("events",[]):
        if e["key"] in approved and e.get("exemption")=="기관 확인 시 면제":
            record(e["label"],CLEAR,"기관 승인으로 면제 · 본인 입력",e["evidence"])
            continue
        if e["attendance"]=="이수" and not e["startDate"]:
            continue
        disputed=(e["key"]=="interview" and "면접 기간" in issues or
                  "교육" in e["label"] and "사전직무교육 날짜" in issues)
        if disputed or not e["startDate"]:
            record(e["label"],UNKNOWN,"출처 간 일정 상충" if disputed else "날짜 미정",e["evidence"])
            continue
        start=date.fromisoformat(e["startDate"])
        end=date.fromisoformat(e["endDate"] or e["startDate"])
        precise=bool(e["startTime"] and e["endTime"] and e["attendance"]=="참석")
        states=[]
        for n in range((end-start).days+1):
            d=start+timedelta(days=n)
            a=datetime.combine(d,time.fromisoformat(e["startTime"]) if precise else time.min)
            b=datetime.combine(d,time.fromisoformat(e["endTime"])) if precise else a+timedelta(days=1)
            state=assess_span(a,b,availability,precise)
            if (state==UNKNOWN and not precise and e["attendance"]=="참석"
                    and start==end and any(s.start<=a and s.end>=b for s in availability.busy)):
                state=CONFLICT
            states.append(state)
        state=worst(states)
        detail=f"{start} ~ {end} · {e['timePrecision']}"
        if state==UNKNOWN:
            detail+=" · 배정 시각 또는 조회 범위 확인"
        record(e["label"],state,detail,e["evidence"])
    shifts=p["shifts"]
    period=p["experience"]
    if shifts and period["start"] and period["end"] and "일경험 시작일" not in issues:
        begin=date.fromisoformat(period["start"])
        finish=date.fromisoformat(period["end"])
        states=[]
        first_hit=None
        for n in range((finish-begin).days+1):
            d=begin+timedelta(days=n)
            for days,from_time,to_time in shifts:
                if str(d.weekday()) not in days:
                    continue
                state=assess_span(datetime.combine(d,time.fromisoformat(from_time)),
                                  datetime.combine(d,time.fromisoformat(to_time)),availability,True)
                states.append(state)
                if state==CONFLICT and not first_hit:
                    first_hit=f"{d} {from_time}~{to_time}"
        detail=f"공고상 정규 근무표 · {first_hit or '조회 기간과 대조'} · 휴무일은 기관 확인"
        record("정규 근무",worst(states),detail,[r for h in facts["workHours"] for r in h["evidence"]])
    if not reasons:
        record("필수 일정",UNKNOWN,"대조할 필수 일정이 확인되지 않았습니다.")
    return {"status":worst([r["status"] for r in reasons]),"events":reasons,
            "scope":"공개된 일정과 정규 근무표" if shifts else "공개된 일정 기준 · 정규 근무시간 미확인"}


def worst(states):
    if CONFLICT in states:
        return CONFLICT
    if not states or UNKNOWN in states:
        return UNKNOWN
    return CLEAR
