### 접근 제한 및 출처 안내

* **X(트위터) 직접 열람 제한 (`OBSERVED`)**: 요청하신 6개 게시물 모두 로그인 없이 X 웹페이지 본문 전체·첨부 영상·답글 스레드를 직접 열람할 수 없는 로그인/접근 게이트가 존재합니다. 이에 따라 어떠한 로그인·봇 게이트 우회도 수행하지 않았습니다.
* **사용한 공개 출처 (`OBSERVED`)**:
  1. X의 공식 공개 oEmbed 엔드포인트(`https://publish.x.com/oembed`)에서 로그인 없이 반환되는 **작성자·작성일·원문 텍스트** (`[OBSERVED - oEmbed]`)
  2. oEmbed에서 말줄임(`…`)으로 잘린 뒷부분(1번·6번) 및 첨부 영상 설명·답글 스레드·기술 스택을 보완하기 위한 **공개 웹 검색 인용(기사·GitHub·OpenAI 관련 문서·커뮤니티 인용)** (`[OBSERVED - 공개 검색 인용]`, X 로그인 상태의 원본 스레드 직접 확인은 아님)
  3. 원문·공개 자료에 직접 명시되지 않아 맥락상 도출한 내용 (`[INFERRED]`)

---

## 1. @norio — 고엔지(高円寺)역 3D 재현
* URL: `https://x.com/norio/status/2131707015533871262`
* **열람 상태**: `[OBSERVED]` X 원문 페이지·첨부 영상·답글 스레드는 로그인 필요로 직접 열람 불가. 공식 oEmbed로 앞부분 원문 확인, 말줄임 이후 전문과 후속 트윗은 공개 검색(`madewiththreejs.com`, `github.com/norio/tokyo-platform`) 인용으로 보완.
* **작성자**:
  * `norio (@norio)` `[OBSERVED - oEmbed]`
  * GitHub 계정상 이름: Norio Shimizu `[OBSERVED - 공개 검색 인용]`
* **작성일**: `2026년 12월 12일 (December 12, 2026)` `[OBSERVED - oEmbed]`
* **원문 인용**:
  * oEmbed 반환 부분 `[OBSERVED - oEmbed]`:
    > GPT-6.3 Astra (max) が40分弱で出してきたもの・・・さっき夕飯を食べる前に初手の指示を出しておいて、食べ終わって確認してみたら、一発でこれ。ご丁寧に動画まで用意してくれてた。凄すぎて恐怖を感じる。… pic.twitter.com/zGWkwOByKH
  * 공개 검색 인용으로 확인된 말줄임 이후 전문 `[OBSERVED - 공개 검색 인용]`:
    > まあ、看板の向きがおかしいし、相変わらずZファイティングは起きてるけど、この物量とディテールがゼロから40分とかでできちゃうのはやばいでしょ #threejs
* **제작물 및 첨부 미디어 내용**:
  * `[OBSERVED - oEmbed]` 모델이 결과물과 함께 **"친절하게 동영상까지 준비해 주었다(ご丁寧に動画まで用意してくれてた)"**고 언급하며 미디어(`pic.twitter.com/zGWkwOByKH`)를 첨부.
  * `[OBSERVED - 공개 검색 인용]` 도쿄 고엔지(高円寺)역 플랫폼을 1인칭 시점으로 걸어다닐 수 있는 실시간 3D 웹 체험(`tokyo-platform`, `https://norio.github.io/tokyo-platform/`). 선로·간판·가선·주변 건물·역 소품이 구현되어 있고, `T` 키로 **2026년(현재)**과 **2126년(미래: 덩굴이 자라고 선로 옆에 물고기가 헤엄치는 풍경)**을 전환 가능. 작성자는 간판 방향 오류와 Z-fighting(깊이 충돌 깜빡임)이 남아 있다고 언급. 첨부 영상은 직접 시청 불가하나 카메라 이동을 담은 시연 영상으로 묘사됨.
* **사용 도구/하네스 및 모델**:
  * 모델: **`GPT-6.3 Astra (max)`** `[OBSERVED - oEmbed]`
  * 하네스: 원문에는 미명시. `(max)` 표기, 약 40분간의 자율 작업, 그리고 웹 코드뿐 아니라 **동영상 파일까지 자동 생성**한 점으로 보아 로컬 파일·셸·렌더링/녹화 도구를 제어할 수 있는 에이전트 하네스(예: Codex CLI/앱 등)에서 실행된 것으로 보임 `[INFERRED]`.
* **소요 시간 / 프롬프트 수 / 장기 에이전트 세션 여부**:
  * **40분 남짓(40分弱)** `[OBSERVED - oEmbed]`
  * 저녁 식사 전에 **첫 지시(初手の指示) 1회**를 주고 식사 후 확인하니 한 번에(一発で) 나왔다고 서술 → **단일 초기 프롬프트 기반의 약 40분 자율 장기 에이전트 세션** `[OBSERVED - oEmbed]` / `[INFERRED - 내부 다단계 자율 실행]`.
* **렌더링 기술**:
  * **Three.js** (`#threejs` 해시태그) `[OBSERVED - 공개 검색 인용]`
  * 공개 GitHub 저장소(`norio/tokyo-platform`) 검색 결과에서는 Three.js와 함께 **WebGPU**(평면 스크린 공간 수면 반사 등) 활용으로 설명됨 `[OBSERVED - 공개 검색 인용]`. (단, 초기 포스트 시점부터 WebGPU였는지 후속 배포판에서 확장되었는지는 원문 미명시로 `[INFERRED]`).
* **해상도 / 길이**: 원문 및 공개 검색 모두 영상 해상도·길이 **미명시** `[OBSERVED]`.
* **작성자 답글 스레드 해명/추가 설명**:
  * X 스레드 직접 열람 불가 `[OBSERVED]`.
  * 공개 검색(`madewiththreejs.com`)에 인용된 작성자 후속 트윗 `[OBSERVED - 공개 검색 인용]`:
    > 実際にブラウザで動かせるようにしました。 https://norio.github.io/tokyo-platform/ あまり最適化できてないので、それなりのマシンスペックがいるかも。 #threejs
    (브라우저에서 직접 실행 가능하도록 공개했으며, 최적화가 덜 되어 어느 정도 사양이 필요할 수 있다고 설명.)

---

## 2. @Dimillian — Afterlight (브라우저 실시간 조명/전역 조명 데모)
* URL: `https://x.com/Dimillian/status/2131676819099361417`
* **열람 상태**: `[OBSERVED]` X 원문 페이지·첨부 영상·답글 스레드는 로그인 필요로 직접 열람 불가. 공식 oEmbed로 원문 전문 확인, 제작 시간·하네스·렌더링 상세는 공개 검색(OpenAI 관련 글·해외 기술 보도)으로 보완.
* **작성자**:
  * `Thomas Ricouard (@Dimillian)` `[OBSERVED - oEmbed]`
  * OpenAI에서 Codex 개발자 경험(Developer Experience)을 담당하는 엔지니어 `[OBSERVED - 공개 검색 인용]`
* **작성일**: `2026년 12월 12일 (December 12, 2026)` `[OBSERVED - oEmbed]`
* **원문 인용** `[OBSERVED - oEmbed 전문]`:
  > Here is probably the most impressive demo you can experience right in your browser, built with GPT-6.3 Astra. My initial goal was to make it implement a cleanroom version of global illumination, but we went much further. Welcome to Afterlight! https://t.co/QOkfkV5oNG pic.twitter.com/QYPBAbmEEH
* **제작물 및 첨부 미디어 내용**:
  * `[OBSERVED - oEmbed]` 브라우저에서 직접 체험 가능한 실시간 3D 조명 데모 **Afterlight**(웹 링크 `t.co/QOkfkV5oNG` 및 미디어 `pic.twitter.com/QYPBAbmEEH` 첨부). 초기 목표는 클린룸 방식의 전역 조명(Global Illumination) 구현이었으나 그 이상으로 확장.
  * `[OBSERVED - 공개 검색 인용]` 버려진 실내 공공 수영장(프랑스어 표지판, 깨진 창문으로 쏟아지는 오후 햇빛, 잔해, 낙서, 샤워실·탈의실, 주변 구조를 반사하는 물웅덩이)을 1인칭(`WASD`)으로 탐색하는 포토리얼리스틱 3D 환경. 손전등 및 반사광(bounced light) 토글(`F`/`G` 키) 지원. 첨부 영상은 직접 시청 불가하나 수영장 내부 탐색과 실시간 간접광 변화를 시연하는 영상으로 보도됨.
* **사용 도구/하네스 및 모델**:
  * 모델: **`GPT-6.3 Astra`** `[OBSERVED - oEmbed]`
  * 하네스: 원문에는 미명시. 공개 보도 및 OpenAI 측 소개에서는 **OpenAI Codex**의 **지속 모드(Persistent Mode)**로 제작되었다고 설명 `[OBSERVED - 공개 검색 인용]` (원문 단독 기준으로는 `[INFERRED]`).
* **소요 시간 / 프롬프트 수 / 장기 에이전트 세션 여부**:
  * 원문에는 구체적 시간·프롬프트 수 미명시. 단, *"initial goal was ... but we went much further"* 표현으로 다단계 확장 작업임이 드러남 `[OBSERVED - oEmbed]` / `[INFERRED]`.
  * 공개 보도에서는 **약 3시간** 동안 **Persistent Mode(장기 에이전트 세션)**에서 사용자 프롬프트 조향(steering)을 병행해 구축했다고 전함 `[OBSERVED - 공개 검색 인용]`. 정확한 프롬프트 횟수는 미공개.
* **렌더링 기술**:
  * 브라우저 내 실시간 **클린룸 전역 조명(Global Illumination)** `[OBSERVED - oEmbed]`
  * 공개 보도 및 OpenAI 관련 설명에 따르면 **Three.js**(메시·카메라·**WebGL** 렌더러) 위에 AI가 처음부터 작성한 커스텀 JavaScript 및 **GLSL 셰이더**(다중 바운스 디퓨즈 GI, 절차적 텍스처, 볼류메트릭 라이팅, 반사)를 결합 `[OBSERVED - 공개 검색 인용]`. 일부 자료는 호환 브라우저/디스플레이에서 HDR 하이라이트용 **WebGPU** 지원도 함께 언급 `[OBSERVED - 공개 검색 인용]`.
* **해상도 / 길이**: 원문 및 공개 검색 모두 영상 해상도·길이 **미명시** `[OBSERVED]`.
* **작성자 답글 스레드 해명/추가 설명**:
  * X 스레드 직접 열람 불가 `[OBSERVED]`.
  * 공개 보도에 인용된 작성자/OpenAI 측 설명에 따르면 기존 오픈소스 GI 코드를 복제하지 않고 원리(first principles)부터 클린룸으로 구현하도록 지시했으며, 약 3시간의 지속 모드 작업 끝에 완전한 수영장 환경으로 발전시켰다고 설명 `[OBSERVED - 공개 검색 인용]`.

---

## 3. @studio_yebisu — C++ 기반 일본 풍경 3D 단편 영상
* URL: `https://x.com/studio_yebisu/status/2131579293029597259`
* **열람 상태**: `[OBSERVED]` X 원문 페이지·첨부 영상·답글 스레드는 로그인 필요로 직접 열람 불가. 공식 oEmbed로 원문 전문 확인, 영상 길이 및 배경 설명은 공개 검색(`note.com`, `ascii.jp`, `36kr.com` 등)으로 보완.
* **작성자**: `StudioYebisu (@studio_yebisu)` `[OBSERVED - oEmbed]`
* **작성일**: `2026년 12월 12일 (December 12, 2026)` `[OBSERVED - oEmbed]`
* **원문 인용** `[OBSERVED - oEmbed 전문]`:
  > GPT-6.3-Astraで作った、私の全力全開の日本ではまだ誰もやってない驚かせ映像をお見せするぜ。
  >
  > これ、C++
  > 実写素材ゼロ。工程は約1時間7分
  > 全19カットで約3,240万ポリゴン
  > もう Three.jsの時代は終わり
  > 時代はC++ pic.twitter.com/HXXUSo8e4E
* **제작물 및 첨부 미디어 내용**:
  * `[OBSERVED - oEmbed]` 실사 소스를 전혀 쓰지 않고(実写素材ゼロ) **C++ 코드**로만 제작한 **전 19컷, 약 3,240만 폴리곤** 규모의 3D 영상(`pic.twitter.com/HXXUSo8e4E` 첨부).
  * `[OBSERVED - 공개 검색 인용]` 외부 영상 생성 AI나 실사 소재 없이 순수 코드로 그려낸 일본 전원·자연 풍경 시네마틱 3D 단편 영상으로 소개됨. 첨부 영상은 직접 시청 불가.
* **사용 도구/하네스 및 모델**:
  * 모델: **`GPT-6.3-Astra`** `[OBSERVED - oEmbed]`
  * 하네스: 원문 미명시. C++ 코드 생성·컴파일·실행·프레임 렌더링·영상 합성을 로컬에서 수행해야 하므로 셸·컴파일러 접근이 가능한 에이전트 하네스(예: Codex CLI/앱 등) 환경으로 추론 `[INFERRED]`.
* **소요 시간 / 프롬프트 수 / 장기 에이전트 세션 여부**:
  * **약 1시간 7분(工程は約1時間7分)** `[OBSERVED - oEmbed]`
  * 프롬프트 횟수 및 단일/다중 세션 여부는 원문 미명시. 19개 컷과 3,240만 폴리곤급 C++ 파이프라인을 1시간 7분간 구축·렌더한 점을 감안하면 반복적 빌드·렌더링을 포함한 장기/다단계 에이전트 작업으로 추론 `[INFERRED]`.
* **렌더링 기술**:
  * **C++** ("Three.js 시대는 끝, 시대는 C++") `[OBSERVED - oEmbed]`
  * 공개 검색(`note.com`, `36kr.com`)에서는 외부 영상 AI가 아닌 **순수 C++ 커스텀 렌더링 파이프라인**으로 소개되며, 한 일본 블로그(`note.com`) 요약에서는 렌더링 관련해 "Angelo"가 언급됨 `[OBSERVED - 공개 검색 인용]`. 정확한 저수준 API(CPU 패스트레이싱·OpenGL·Vulkan 등)는 원문 미명시.
  * 브라우저 실시간 WebGL이 아닌 **네이티브 C++ 기반 오프라인/로컬 3D 렌더링 파이프라인**으로 추론 `[INFERRED]`.
* **해상도 / 길이**:
  * 원문에는 **총 19컷, 약 3,240만 폴리곤**만 명시 `[OBSERVED - oEmbed]`. 해상도는 미명시.
  * 공개 검색(`note.com`)에서는 **60초(1분)** 분량의 3D 영상으로 기재 `[OBSERVED - 공개 검색 인용]`.
* **작성자 답글 스레드 해명/추가 설명**:
  * X 로그인 제한으로 직접 확인 불가하며, 공개 검색에서도 작성자의 구체적인 답글 원문은 확인되지 않음 `[OBSERVED - 미확인]`.

---

## 4. @xikhar — 미래 도시 오픈월드 게임 프로토타입
* URL: `https://x.com/xikhar/status/2131710174582960467`
* **열람 상태**: `[OBSERVED]` X 원문 페이지·첨부 영상·답글 스레드는 로그인 필요로 직접 열람 불가. 공식 oEmbed로 원문 전문 확인, 답글 해명·영상 길이·파이프라인 상세는 공개 보도(`mlq.ai`, `shazoo.ru`, `tomshw.it`, `pcformat.pl` 등)로 보완.
* **작성자**:
  * `Shikhar (@xikhar)` `[OBSERVED - oEmbed]`
  * 생성형 미디어 플랫폼 **fal** 소속 크리에이티브 엔지니어 `[OBSERVED - 공개 검색 인용]`
* **작성일**: `2026년 12월 12일 (December 12, 2026)` `[OBSERVED - oEmbed]`
* **원문 인용** `[OBSERVED - oEmbed 전문]`:
  > GPT 6.3 Astra. 12 hours of work.
  >
  > Unreal × fal × Blender
  >
  > Something ends. Something begins.
  >
  > Early preview: pic.twitter.com/bLdOmkIUti
* **제작물 및 첨부 미디어 내용**:
  * `[OBSERVED - oEmbed]` Unreal × fal × Blender와 GPT 6.3 Astra로 12시간 작업한 초기 프리뷰(`pic.twitter.com/bLdOmkIUti`).
  * `[OBSERVED - 공개 검색 인용]` *Cyberpunk 2077*의 나이트 시티를 연상시키는 네온 간판·고층 빌딩·고가도로·안개·젖은 노면 반사가 있는 디스토피아 미래 도시 오픈월드 게임 데모. 3인칭 캐릭터 이동과 차량 주행이 포함된 프리뷰 영상으로 묘사됨(직접 시청 불가).
* **사용 도구/하네스 및 모델**:
  * 모델: **`GPT 6.3 Astra`** `[OBSERVED - oEmbed]`
  * 결합 도구: **`Unreal` × `fal` × `Blender`** `[OBSERVED - oEmbed]`
  * 세부 하네스 및 도구 체인 `[OBSERVED - 공개 검색 인용]`: ChatGPT "20x" 플랜에서 High Reasoning과 **Persistent Mode(지속 모드)**를 사용해 GPT-6.3 Astra가 오케스트레이터로 동작. **Blender Python API** 스크립트로 환경·건물 모델링, **fal** 및 **Tripo**로 캐릭터·3D 에셋/텍스처 생성, **Unreal Engine 5**에서 통합.
* **소요 시간 / 프롬프트 수 / 장기 에이전트 세션 여부**:
  * **12시간 작업(12 hours of work)** `[OBSERVED - oEmbed]`
  * 단발성 프롬프트가 아니라, 12시간에 걸쳐 High Reasoning(사용량 20%) + **Persistent Mode**(나머지)를 활용한 **장기 다도구 에이전트 작업 세션** `[OBSERVED - 공개 검색 인용]`. 정확한 프롬프트 수는 미공개.
* **렌더링 기술**:
  * **Unreal Engine** (및 에셋/레벨 제작용 **Blender**) `[OBSERVED - oEmbed]`
  * 공개 보도에서는 **Unreal Engine 5 (UE5)**(Lumen 조명, 안개, 야간 노면 반사 등 실시간 렌더링)으로 확인 `[OBSERVED - 공개 검색 인용]`.
* **해상도 / 길이**:
  * 원문에는 미명시 `[OBSERVED - oEmbed]`.
  * 공개 보도(`mlq.ai`)에서 첨부 프리뷰 영상 길이를 **84초**로 기재 `[OBSERVED - 공개 검색 인용]`. 해상도는 미확인.
* **작성자 답글 스레드 해명/추가 설명**:
  * X 스레드 직접 열람 불가 `[OBSERVED]`.
  * 공개 보도(`mlq.ai`, `shazoo.ru` 등)에 인용된 작성자 답글 내용 `[OBSERVED - 공개 검색 인용]`:
    1. 캐릭터 에셋은 **Tripo**로 생성했고, 나머지 도시·구조 환경은 **Blender**로 제작.
    2. 캐릭터 애니메이션은 Unreal 기본 마네킹 리그와 UE5 **GASP 샘플 애니메이션 세트**(Gameplay Animation Sample)를 활용하고, 일부 커스텀 애니메이션을 Astra로 생성.
    3. ChatGPT 20x 플랜 사용량의 20%를 고추론(High Reasoning)에, 나머지를 **Persistent Mode**에 사용해 12시간 동안 구축.

---

## 5. @mattshumer_ — Aftershock (건물 파괴 샌드박스 게임)
* URL: `https://x.com/mattshumer_/status/2131474253505573013`
* **열람 상태**: `[OBSERVED]` X 원문 페이지·첨부 영상·답글 스레드는 로그인 필요로 직접 열람 불가. 공식 oEmbed로 원문 전문 확인, 게임 내용·플랫폼·'원샷' 논란 및 후속 해명은 공개 보도(`gizmodo.com`, `inven.co.kr`, `aftershockgame.com`, `spawn.co`, `digg.com` 등)로 보완.
* **작성자**: `Matt Shumer (@mattshumer_)` `[OBSERVED - oEmbed]`
* **작성일**: `2026년 12월 11일 (December 11, 2026)` `[OBSERVED - oEmbed]`
* **원문 인용** `[OBSERVED - oEmbed 전문]`:
  > GPT-6.3 Astra one-shotted this jaw-dropping destruction game.
  >
  > It's fucking unreal. Watch this video.
  >
  > You have to try it: https://t.co/zSXTJEiG88 https://t.co/ZBBfUjGMJJ pic.twitter.com/NH0MKJ1XMK
  *(공개 검색 인용에서 플레이 링크는 `spawn.co/@mattshumer/aftershock`로 확인됨 `[OBSERVED - 공개 검색 인용]`.)*
* **제작물 및 첨부 미디어 내용**:
  * `[OBSERVED - oEmbed]` 건물 파괴 게임("destruction game")과 체험 링크, 시연 영상(`pic.twitter.com/NH0MKJ1XMK`).
  * `[OBSERVED - 공개 검색 인용]` **Aftershock** — 비 내리는 3D 도시에서 로켓 런처(및 이후 추가된 폭발물·그래플링 훅·중력건·커터 등)로 고층 빌딩을 블록 단위로 폭파해 구조적 붕괴와 연쇄 물리를 일으키고, 고가 머니 트레인 탈선·강도 미션, 멀티플레이어, 좀비 모드, 64개 미션 스토리 모드(*Dead Air*)까지 확장된 브라우저 3D 파괴 샌드박스 게임. 첨부 영상은 직접 시청 불가하나 로켓 런처로 건물을 파괴·붕괴시키는 1인칭 플레이 영상으로 보도됨.
* **사용 도구/하네스 및 모델**:
  * 모델: **`GPT-6.3 Astra`** `[OBSERVED - oEmbed]`
  * 하네스/플랫폼: 자연어·AI 에이전트 기반 브라우저 게임 제작·호스팅 플랫폼 **`spawn.co`** 및 반복 개발에 **OpenAI Codex** 에이전트 세션 사용 `[OBSERVED - 공개 검색 인용]` (원문 단독 기준으로는 `[INFERRED]`).
* **소요 시간 / 프롬프트 수 / 장기 에이전트 세션 여부**:
  * 원문에서는 **"one-shotted"(단일 프롬프트로 한 번에 완성)**라고 표현 `[OBSERVED - oEmbed]`.
  * **실제 세션 규모 및 논란 `[OBSERVED - 공개 검색 인용]`**: 공개 후 하루 만에 15만~25만 명 이상이 몰리며 개발 로그에 수백 건의 업데이트가 포착되어 "진짜 원샷인가" 논란이 발생. 보도된 통계(`inven.co.kr` 등)에 따르면 Aftershock 전체 개발·확장 과정에 **301개의 Codex 세션**, 약 **67억 2천만 토큰(6.72B tokens)**(캐싱 기준 약 $4,151 상당)이 소모됨. 작성자는 초기 핵심 빌드는 즉시 나왔지만, 이후 수백 회의 업데이트와 실시간 기능 추가(좀비 모드 등)는 자신이 자는 동안 자율 Codex 에이전트 세션들이 이어서 수행했다고 해명.
* **렌더링 기술**:
  * 원문에는 미명시.
  * 브라우저에서 직접 실행되는 3D 실시간 물리 파괴 게임으로, 공개 보도에서는 **Three.js / WebGL** 기반 브라우저 3D 렌더링으로 설명됨 `[OBSERVED - 공개 검색 인용]` (원문 기준 `[INFERRED]`).
* **해상도 / 길이**: 원문 및 공개 검색 모두 첨부 영상 해상도·길이 **미명시** `[OBSERVED]`.
* **작성자 답글 스레드 해명/추가 설명**:
  * X 스레드 직접 열람 불가 `[OBSERVED]`.
  * 공개 보도(`digg.com`, `gizmodo.com`, `inven.co.kr`)에 인용된 작성자 후속 트윗 및 해명 `[OBSERVED - 공개 검색 인용]`:
    > "wow. woke up to 150k players of aftershock crazy what a glorified autocorrect can do! will keep improving it! what do you want to see next?"
    * '원샷' 지적에 대해서는 초기 프로토타입 생성 이후의 수백 건 업데이트·모드 추가를 **자율 Codex 에이전트 세션**으로 지속 개선한 것이라고 설명.

---

## 6. @TheMoustafa_ — 메시(Messi) 경기 영상 분석 및 해설 영상 제작
* URL: `https://x.com/TheMoustafa_/status/2131471102853722370`
* **열람 상태**: `[OBSERVED]` X 원문 페이지·첨부 영상·답글 스레드는 로그인 필요로 직접 열람 불가. 공식 oEmbed로 앞부분 원문 확인, 말줄임 이후 전문은 공개 검색 인용(`reddit.com`, `iphonesoft.fr` 등)으로 보완.
* **작성자**:
  * `Moustafa Elhadary (@TheMoustafa_)` `[OBSERVED - oEmbed]`
  * OpenAI 팀 소속 `[OBSERVED - 공개 검색 인용]`
* **작성일**: `2026년 12월 11일 (December 11, 2026)` `[OBSERVED - oEmbed]`
* **원문 인용**:
  * oEmbed 반환 부분 `[OBSERVED - oEmbed]`:
    > i gave GPT 6.3 Astra a video of Messi's goal against Egypt and asked it to analyze where the Egyptian defense went wrong, grade each player and make a video explainer with arrows and a voiceover. it made this video 30 mins later!
    >
    > Everything you see in the video (the editing,… https://t.co/GhvbySvtbt pic.twitter.com/wcLrLk0yz2
  * 공개 검색 인용으로 확인된 말줄임 이후 전문 `[OBSERVED - 공개 검색 인용]`:
    > Everything you see in the video (the editing, splicing, player highlights, game analysis, distance calculation, voice over, original piano score, messi text overlay in the end) is all done by Astra! Try this today!
* **제작물 및 첨부 미디어 내용**:
  * `[OBSERVED - oEmbed + 공개 검색 전문]` 메시가 이집트를 상대로 넣은 골 영상을 모델에 입력하고, 이집트 수비진의 실수 분석·선수별 평점·화살표와 음성 해설이 포함된 분석 영상을 요청. **편집(editing), 구간 접합(splicing), 선수 하이라이트, 전술 분석, 선수 간 거리 계산(distance calculation), 음성 내레이션(voice over), 오리지널 피아노 배경음악(original piano score), 마지막 메시 텍스트 오버레이**까지 영상의 모든 요소를 Astra가 제작(`pic.twitter.com/wcLrLk0yz2` 첨부, 직접 시청 불가).
* **사용 도구/하네스 및 모델**:
  * 모델: **`GPT 6.3 Astra`** `[OBSERVED - oEmbed]`
  * 하네스: 원문에는 구체적 하네스 미명시(단, `t.co/GhvbySvtbt` 링크와 `"Try this today!"` 포함). 공개 보도에서는 ChatGPT 또는 Codex 상의 GPT-6.3 Astra 멀티모달·에이전트 기능으로 소개 `[OBSERVED - 공개 검색 인용]`. 입력 영상 프레임 분석, 그래픽 오버레이 합성, TTS/피아노 음원 생성, 최종 영상 인코딩을 자율 수행하는 **코드 실행·미디어 도구 체인 내장 에이전트 하네스**로 추론 `[INFERRED]`.
* **소요 시간 / 프롬프트 수 / 장기 에이전트 세션 여부**:
  * **30분 소요(30 mins later)** `[OBSERVED - oEmbed]`
  * 단일 입력(영상 + 1회 요청) 후 30분 만에 최종 영상이 나왔다고 서술 → **단일 프롬프트로 시작해 약 30분간 자율 실행된 장기 멀티모달 에이전트 세션** `[OBSERVED - oEmbed]` / `[INFERRED - 내부 다단계 파이프라인 실행]`.
* **렌더링 기술**:
  * 원문에는 특정 3D/영상 렌더링 라이브러리명 **미명시** `[OBSERVED - oEmbed]`.
  * 실시간 3D 웹/게임 엔진이 아니라, 원본 영상 위에 전술 화살표·하이라이트·거리 수치·텍스트를 합성하고 음성·음악 트랙을 믹싱하는 **오프라인 프로그래매틱 영상 합성 파이프라인**(예: Python/OpenCV/FFmpeg 및 오디오·TTS 합성 조합)으로 추론 `[INFERRED]`.
* **해상도 / 길이**: 원문 및 공개 검색 모두 출력 영상의 해상도·길이 **미명시** `[OBSERVED]`.
* **작성자 답글 스레드 해명/추가 설명**:
  * X 로그인 제한으로 직접 확인 불가하며, 공개 검색에서도 작성자의 별도 답글 해명은 확인되지 않음 `[OBSERVED - 미확인]`.

---

## 종합 비교: 이 데모들의 공통점 vs 단일 요청 "HTML 파일 하나 작성" 작업

| 항목 | 6개 GPT-6.3 Astra 데모의 공통점 | 단일 요청 'HTML 파일 1개 작성' 작업 |
| :--- | :--- | :--- |
| **실행 시간·방식** | `[OBSERVED]` 30분(#6)·40분(#1)·1시간 7분(#3)·3시간(#2)·12시간(#4)·301개 Codex 세션(#5 확장) 등 **수십 분~수십 시간의 장기 에이전트 세션(Persistent Mode 등)** | `[INFERRED]` 1회 추론(수십 초~1분 내외)으로 텍스트 응답 1번을 출력하고 종료 |
| **하네스·외부 도구 결합** | `[OBSERVED]` Codex(#2, #5), `Unreal × fal × Blender × Tripo`(#4), 네이티브 `C++` 빌드/렌더(#3), 영상 자동 생성·편집/오디오 합성(#1, #6), `spawn.co` 호스팅(#5) 등 **실행 환경과 외부 도구 파이프라인을 오케스트레이션** | `[INFERRED]` 컴파일러·3D 엔진·에셋 생성 API·영상 인코더 없이 브라우저가 바로 여는 단일 텍스트 파일에 모든 로직을 수동으로 우겨넣음 |
| **'원샷(One-shot)'의 실체** | `[OBSERVED]` #1("첫 지시 후 40분")·#6("요청 후 30분")은 사용자 입력은 1회여도 내부적으로 수십 분간 자율 실행됨. #5는 "one-shotted" 표현과 달리 대규모 후속 자율 세션(301회, 67.2억 토큰)이 동반되어 논란. #2(3시간)·#4(12시간)는 아예 장기 조향·반복을 전제 | `[INFERRED]` 사용자 입력 1회 = 모델 출력 1회 = 수정·실행·시각 검증 루프 없음 |
| **렌더링·산출물 밀도** | `[OBSERVED]` 클린룸 전역 조명·커스텀 GLSL(#2), 3,240만 폴리곤 C++ 19컷(#3), UE5 Lumen 오픈월드(#4), 구조 붕괴 물리+64미션(#5), 2026/2126 고엔지역+SSR(#1), 영상 분석+편집+작곡+보이스오버(#6) | `[INFERRED]` 단일 컨텍스트 내 절차적 코드 한계로 단순 기하 도형·기본 조명·제한된 인터랙션에 머무르기 쉬움 |
| **현실적 제약·타협** | `[OBSERVED]` #1은 간판 방향 오류와 Z-fighting이 남아 있음을 명시, #4는 UE5 기본 마네킹·GASP 샘플 애니메이션과 Tripo 에셋을 결합, #5는 막대한 토큰 비용(약 67.2억 토큰) 투입 | `[INFERRED]` 비용과 시간은 극히 적지만, 실행 후 시각적 오류를 스스로 보고 고치는 피드백 루프가 없어 복잡한 3D/미디어 품질 도달에 구조적 한계 |

### 핵심 요약
1. **장기 자율 실행 루프가 본질 (`OBSERVED` / `INFERRED`)**: 6개 사례 모두 최소 30분에서 최대 12시간(또는 수백 개 Codex 세션)에 걸쳐 에이전트가 스스로 빌드·실행·오류 수정·확장을 반복한 결과물입니다. 단순히 한 번의 응답으로 HTML 파일 하나를 생성하는 작업과는 **투입 시간·토큰 예산·자율 반복 횟수의 차원이 다릅니다**.
2. **코드 생성기에서 '툴체인 오케스트레이터'로의 전환 (`OBSERVED` / `INFERRED`)**: 브라우저 3D(Three.js/WebGL/WebGPU)에 머무른 사례(#1, #2, #5)조차 시연 영상 자동 생성·커스텀 셰이더 반복 튜닝·대규모 Codex 세션을 동반했고, 나머지 사례(#3 C++ 렌더러, #4 Unreal×Blender×fal×Tripo, #6 영상 분석·편집·작곡·TTS)는 아예 **단일 HTML 파일로는 불가능한 네이티브 컴파일러·게임 엔진·외부 에셋/미디어 파이프라인**을 구동했습니다.
3. **"원샷"이라는 표현의 주의점 (`OBSERVED` / `INFERRED`)**: 소셜 미디어에서 "한 번에 만들었다(一発で / one-shotted)"고 표현된 데모(#1, #5, #6)라도, 실제로는 ① 내부적으로 30~40분간 다단계 도구 호출을 수행하는 장기 에이전트 세션이었거나(#1, #6), ② 초기 빌드 이후 수백 회의 자율 에이전트 세션과 수십억 토큰을 추가로 투입해 완성도를 끌어올린 경우(#5)였습니다.
