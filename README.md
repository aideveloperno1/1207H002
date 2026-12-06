# 채용 쇼츠

내 경험과 생활 여건에 맞는 채용공고를 한 건씩 읽고, 마음에 드는 공고를 저장해 비교하는 웹 서비스입니다. 사용 예시와 추천 보고서의 구성을 [채용 쇼츠 기획 소개](./채용%20쇼츠%20기획%20소개.md)에서 볼 수 있습니다.

이력서·포트폴리오에서 검색한 경험, 출발지와 전형 일정을 바탕으로 고용24 공채속보 한 건을 추천한다. 공고·교통·식당·숙박·주거를 같은 보고서에서 읽고, 저장함에서는 2~3건을 비교할 수 있다. 추천 기록을 초기화하면 같은 공고를 다시 추천받을 수 있다. 개발 기준과 인수 시나리오는 [구현계획](./구현계획.md)에 있다.

## 로컬 실행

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

- **추천**에는 고용24 공채속보 조회가 승인된 `WORK24_AUTH_KEY`와 구조화된 응답을 지원하는 `GEMINI_API_KEY`, `GEMINI_MODEL`이 필요하다. 모델 파일은 서비스 전용 `.private/e5`에 설치한다. 파일이 없으면 문단 검색은 키워드로 수행하며 최종 선택은 Gemini가 한다.
- **교통 및 주변 정보**에는 카카오 REST·지도 JavaScript 키, TMAP 대중교통 키, 국토부 연립·단독·아파트·오피스텔의 매매·임대차 8개 서비스 승인이 필요하다. 착한가격 식당과 숙박 인허가의 공개 자료는 `data/`에 포함된다. 숙소 예약 링크는 업체 일치가 확인된 곳에만 표시한다.
- **Google** 로그인과 캘린더는 별도로 연결한다. 로컬 콜백 두 개는 `.env.example`과 같은 값으로 등록한다. 캘린더는 기본 캘린더의 바쁜 시간만 조회한다. 서비스 계정과 연결 정보는 독립된 SQLite DB에 저장된다.
- 이미 관리하는 공급자 설정 파일을 재사용할 때는 `SERVICE03_PROVIDER_ENV`에 해당 파일 경로를 지정할 수 있다. 허용 목록의 공급자 키만 메모리에서 읽으며 service03 자체 설정이 우선한다. DB·토큰 저장소·콜백 주소는 공유하지 않는다.
- 첫 버전은 지속 디스크와 단일 서버 프로세스를 사용한다. 쿠키의 HTTPS 설정은 운영 환경에서 `SERVICE03_SECURE_COOKIE=1`로 지정한다. 다른 서버를 동시에 같은 DB로 띄우지 않는다.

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
