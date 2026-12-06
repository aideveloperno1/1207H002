"""Local-only document embeddings and role-scoped evidence retrieval."""

import re
import threading
from functools import lru_cache

from scripts.install_experience_model import DIRECTORY, REVISION

MODEL = "e5-q8-" + REVISION
_lock = threading.Lock()
FAMILIES = {
    "백엔드": ("백엔드", "서버 개발", "서버개발", "backend", "back-end"),
    "데이터 분석": ("데이터 분석", "데이터분석", "데이터 애널리스트", "data analyst"),
    "마케팅": ("마케팅", "마케터", "marketing"),
    "프론트엔드": ("프론트엔드", "프런트엔드", "frontend", "front-end"),
}
CONTACT = re.compile(
    r"[\w.+-]+@[\w.-]+\.[a-zA-Z]{2,}|(?<!\d)(?:\+82[- .]?)?0?\d{1,3}[- .]?\d{3,4}[- .]?\d{4}(?!\d)|\b\d{6}[- ]?[1-8]\d{6}\b"
)
IDENTITY = re.compile(
    r"(?im)^\s*(?:성명|이름|주소|거주지|연락처|이메일|생년월일|전화번호|name|address|e-?mail)\s*[:：].*$"
)
UNSUPPORTED = re.compile(
    r"경험\s*없|할\s*예정|예정입니다|계획입니다|배우고\s*싶|한\s*적\s*없|하지\s*(?:않|못)|팀원[이가]|동료[가]|동료는"
)
GENERIC = {
    "업무",
    "관련",
    "수행",
    "관리",
    "경험",
    "지원",
    "프로젝트",
    "담당",
    "직무",
    "채용",
    "기타",
    "등",
    "및",
    "대한",
    "인턴",
    "신입",
}


def clean(text):
    return CONTACT.sub("[삭제]", IDENTITY.sub("", text)).strip()


@lru_cache(maxsize=1)
def encoder():
    if not (DIRECTORY / "model_qint8_avx512_vnni.onnx").is_file():
        return None
    try:
        import onnxruntime as ort
        from tokenizers import Tokenizer

        tok = Tokenizer.from_file(str(DIRECTORY / "tokenizer.json"))
        tok.enable_truncation(max_length=512)
        tok.enable_padding(pad_id=1, pad_token="<pad>")
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = 2
        session = ort.InferenceSession(
            str(DIRECTORY / "model_qint8_avx512_vnni.onnx"),
            opts,
            providers=["CPUExecutionProvider"],
        )
        return tok, session
    except Exception:
        # Optional local model files and native runtime may be absent on a deployment.
        return None


def encode(texts, prefix):
    if not texts:
        return []
    with _lock:
        model = encoder()
        if not model:
            return [None] * len(texts)
        import numpy as np

        tok, session = model
        result = []
        for offset in range(0, len(texts), 8):
            batch = tok.encode_batch(
                [prefix + ": " + t for t in texts[offset : offset + 8]]
            )
            mask = np.asarray([x.attention_mask for x in batch], dtype=np.int64)
            inputs = {
                "input_ids": np.asarray([x.ids for x in batch], dtype=np.int64),
                "attention_mask": mask,
                "token_type_ids": np.zeros_like(mask),
            }
            hidden = session.run(
                None, {k.name: inputs[k.name] for k in session.get_inputs()}
            )[0]
            pooled = (hidden * mask[:, :, None]).sum(axis=1) / mask.sum(axis=1)[:, None]
            for arr in pooled:
                result.append(
                    (arr / max(np.linalg.norm(arr), 1e-8)).astype("<f4").tobytes()
                )
        return result


def words(text):
    text = (
        text.casefold()
        .replace("파이썬", "python")
        .replace("쿼리", "sql")
        .replace("restful", "rest")
    )
    return {
        w
        for w in re.findall(r"[가-힣]{2,}|[a-z][a-z0-9+#.]*", text)
        if w not in GENERIC
    }


def family(text):
    text = text.casefold()
    return {
        key for key, names in FAMILIES.items() if any(name in text for name in names)
    }


def role_fit(target, role):
    label = role["label"].casefold()
    if target.casefold() in label or family(target) & family(label):
        return 2
    known = family(target)
    if not known and words(target) & words(label):
        return 1
    duties = " ".join(role["duties"]).casefold()
    if (
        "백엔드" in known
        and "반도체" in duties
        and not re.search(r"서버|소프트웨어|api", duties)
    ):
        return 0
    return int(target.casefold() in duties or bool(known & family(duties)))


def evidence(duties, rows, vectors):
    matches = []
    for duty in dict.fromkeys(duties):
        q = vectors.get(duty)
        choices = []
        for row in rows:
            text = row["text"]
            if (
                row["kind"] == "team"
                or UNSUPPORTED.search(text)
                or len(words(text)) < 2
            ):
                continue
            common = len(words(duty) & words(text))
            v = row.get("vector")
            sim = 0
            if q and v:
                import numpy as np

                sim = float(np.dot(np.frombuffer(q, "<f4"), np.frombuffer(v, "<f4")))
            if not (common >= 2 or (sim >= 0.86 and common >= 1) or sim >= 0.91):
                continue
            choices.append(
                (
                    row["kind"] == "personal",
                    sim + min(common, 5) * 0.035,
                    row["id"],
                    row,
                )
            )
        if choices:
            best = sorted(choices, key=lambda c: c[:3], reverse=True)[:3]
            matches.append((duty, [c[3] for c in best], best[0][1]))
    return matches
