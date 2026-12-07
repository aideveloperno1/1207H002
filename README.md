# 채용 쇼츠

내 경험과 생활 여건에 맞는 채용공고를 한 건씩 읽고, 마음에 드는 공고를 저장해 비교하는 웹 서비스입니다. 사용 예시와 추천 보고서의 구성을 [채용 쇼츠 기획 소개](./채용%20쇼츠%20기획%20소개.md)에서 볼 수 있습니다.

이력서·포트폴리오에서 검색한 경험, 출발지와 전형 일정을 바탕으로 Neon에 적재한 전국 17개 시도의 일반 채용공고 한 건을 추천한다. 공고·교통·식당·숙박·주거를 같은 보고서에서 읽고, 저장함에서는 2~3건을 비교할 수 있다. 추천 기록을 초기화하면 같은 공고를 다시 추천받을 수 있다. 개발 기준과 인수 시나리오는 [구현계획](./구현계획.md)에 있다.

## 로컬 실행

로그인 후 **내 정보 → 직접 작성**에서 이력서를 편집한다. 미리보기의 표시 옵션은 인쇄와 편집 가능한 Word 파일에 함께 적용된다. 추천에 사용하려면 저장한 작성본에서 **이 이력서를 추천에 사용**을 선택한다. 기존 이력서·포트폴리오 PDF도 내 정보에서 관리한다.

Python 3.12, uv, Node.js 및 npm이 필요하다. service03 루트에서 실행한다.

~~~powershell
uv sync
npm ci
npm run build
if (!(Test-Path .env.local)) { Copy-Item .env.example .env.local }
uv run python scripts/install_experience_model.py
uv run uvicorn app.main:app --host 127.0.0.1 --port 8003
~~~

환경 파일은 최초 한 번 만들고 실제 키를 입력한다. 이미 만든 파일은 유지한다. 로컬 주소는 [일자리 리포트](http://127.0.0.1:8003)다. 개발 중 Vite 서버를 사용할 때는 별도 터미널에서 `npm run dev`를 실행한다.

- **추천**에는 Neon 공고 뷰 `job_catalog.recommendable_jobs_v1`의 조회 권한과 AI 제공자의 API 키가 필요하다. 운영에서는 `SERVICE03_POSTGRES_URL`, 로컬에서는 `JOB_CATALOG_READ_URL` 또는 `.private/job-catalog/team-reader.env`를 사용한다. service03의 `.env.local` 또는 Vercel Production 환경변수에 `OPENAI_API_KEY` 또는 `ANTHROPIC_API_KEY`를 설정한다. 한 키만 있으면 해당 제공자를 사용하고, 두 키가 있으면 OpenAI를 사용한다. `LLM_PROVIDER=openai` 또는 `LLM_PROVIDER=anthropic`으로 고정할 수 있다.
- 기본 모델은 GPT `gpt-6-luna`, Claude `claude-sonnet-5-5`다. 발급받은 키에 지정된 모델이 있으면 `OPENAI_MODEL` 또는 `ANTHROPIC_MODEL`에 입력한다. 공식 OpenAI Responses API와 Anthropic Messages API용 키를 지원한다. 추천·문서 분류는 구조화 출력을, 숙소 유형 출처 조회는 웹 검색 도구를 사용한다. 환경변수를 바꾼 뒤 로컬 서버를 재시작하거나 Vercel에서 재배포한다.
- **교통 및 주변 정보**에는 카카오 REST·지도 JavaScript 키, TMAP 대중교통 키, 국토부 연립·단독·아파트·오피스텔의 매매·임대차 8개 서비스 승인이 필요하다. 착한가격 식당과 숙박 인허가의 공개 자료는 `data/`에 포함된다. 숙소 예약 링크는 업체 일치가 확인된 곳에만 표시한다.
- **Google** 로그인과 캘린더는 별도로 연결한다. 로컬 콜백 두 개는 `.env.example`과 같은 값으로 등록한다. 캘린더는 기본 캘린더의 바쁜 시간만 조회한다.
- 이미 관리하는 공급자 설정 파일을 재사용할 때는 `SERVICE03_PROVIDER_ENV`에 해당 파일 경로를 지정할 수 있다. 허용 목록의 공급자 키만 메모리에서 읽으며 service03 자체 설정이 우선한다. DB·토큰 저장소·콜백 주소는 공유하지 않는다.
- 로컬 기본 저장소는 SQLite 파일이다. `SERVICE03_POSTGRES_URL`을 설정하면 PostgreSQL의 `service03` 스키마를 사용한다. 운영은 이 변수를 요구한다.

## Vercel 배포

[채용 쇼츠 운영 사이트](https://1207h002.vercel.app)에는 이 저장소의 `main` 브랜치가 배포된다. Vite가 첫 화면을 빌드하고, 같은 도메인의 `/api/` 요청은 FastAPI가 처리한다.

- PostgreSQL 관리 연결에서 `python -m scripts.migrate_accounts schema`로 스키마와 pgvector를 설치한다. 명령은 `SERVICE03_MIGRATION_URL` 또는 Neon의 직접 연결 환경변수를 읽는다. 운영 앱의 `SERVICE03_POSTGRES_URL`에는 `service03` 스키마의 테이블 읽기·쓰기와 시퀀스 사용 권한을 가진 전용 역할의 TLS 풀링 연결을 등록한다.
- 기존 Turso 이전에는 같은 명령의 `freeze`, `copy`, `verify`를 순서대로 사용한다. 원본 쓰기를 막은 동안 빈 PostgreSQL 대상에 15개 테이블을 한 트랜잭션으로 복사하고 모든 행을 대조한다. 운영 도메인을 새 배포로 전환한 뒤 로그인과 저장함을 확인한다. 전환을 중단하고 **PostgreSQL에서 운영 쓰기를 받기 전**에 원본을 다시 열 때만 `thaw`를 사용한다.
- 외부 API 키는 Vercel의 Production 환경변수에 등록하고 `SERVICE03_SECURE_COOKIE=1`을 설정한다. 카카오 지도 JavaScript 키에는 운영 도메인의 Web 플랫폼 등록이 필요하다.
- Google 로그인을 사용하려면 운영 OAuth 클라이언트를 설정하고 `https://1207h002.vercel.app/api/account/google/callback`을 승인된 리디렉션 URI 및 `GOOGLE_LOGIN_REDIRECT_URI`로 등록한다. 캘린더 연결 주소는 `https://1207h002.vercel.app/api/calendar/callback`이며 환경변수는 `GOOGLE_CALENDAR_REDIRECT_URI`다.
- 작성 이력서 기능 배포 전 Neon 관리 연결에서 `python -m scripts.setup_written_resumes`를 실행한다. 기존 로그인 및 저장함 테이블과 독립적으로 새 테이블과 앱 권한을 추가한다.
- GPT·Claude 연동 배포 전에 Neon 관리 연결에서 `python -m scripts.setup_model_consent`를 실행한다. 기존 회원은 ‘내 정보’에서 화면에 표시된 제공자에게 경험 발췌문을 보내는 데 동의한 뒤 추천을 이용한다.
- Vercel에서는 문서의 관련 경험을 키워드로 추리고 선택된 모델이 추천 공고를 고른다. 로컬에서는 선택적으로 E5 임베딩도 사용할 수 있다.

현재 워크스페이스에서 기존 공급자 설정을 쓰는 재시작 명령은 다음과 같다.

~~~powershell
$env:SERVICE03_PROVIDER_ENV = (Resolve-Path '../service02/.env.local').Path
uv run uvicorn app.main:app --host 127.0.0.1 --port 8003
~~~

## 검증

~~~powershell
uv run pytest -q
npm test
npm run build
npx playwright test
~~~

브라우저 테스트는 로컬 Chrome과 18033번 포트를 쓰며 테스트 전용 DB·공고를 사용한다. 라이브 점검은 로컬 8003번 서비스가 실행 중일 때 `uv run python scripts/check_live.py`로 수행한다. 임시 계정에 합성 PDF 두 개와 서울시청 출발지를 등록해 실제 공급자를 조회한 뒤 계정을 삭제한다. 실제 서비스 사용량이 발생한다. Google 계정 권한 승인은 별도 사용자 검증 항목이다.
