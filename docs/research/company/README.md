# 회사 모형

가상 회사 **Hanbit Digital Systems(HDS)** 의 조직, 인물, 업무, 권한, 공간을 정의한 설계와 근거다. 회사와 인물은 모두 합성 자료이며, 공개된 기업 자료는 직무 구성의 타당성을 확인하는 데만 사용했다. 특정 기업의 조직을 재현하지 않는다.

## 구성

기준 모형은 20명이며, 두 실험에는 여기서 10명을 선택한 구성을 사용했다.

| 부서 | 20명 모형 | 10명 모형 |
|---|---|---|
| 제품 전략 | HDS-001~004 | 001(팀장), 002(기획 리드), 003 |
| 소프트웨어 | HDS-005~010 | 005(개발 리드), 006, 008 |
| 제품 경험 | HDS-011~013 | 011(리드), 013 |
| 품질 | HDS-014~016 | 014(리드), 015 |
| 시장 출시 | HDS-017~018 | 없음 |
| 사업 운영 | HDS-019~020 | 없음 |

HDS-001만 최상위 관리자이며 리드는 HDS-001에게, 실무자는 소속 리드에게 보고한다. 부서 간 협업은 별도의 보고선 대신 업무 의존성, 검토, RACI로 표현한다.

## 설계 원칙

- 갈등의 계기는 업무 의존성, 시간, 자원, 역할, 업무량, 평가, 정보, 피드백 조건에서 발생한다. 페르소나에 갈등 성향을 고정하지 않는다.
- DISC는 의사소통 방식만 나타낸다. 20명 모형에서는 네 유형을 5명씩 배치했다. 공격성, 능력, 합리성, 직무 적합성과 연결하지 않는다.
- 직급과 결재 권한을 분리한다. 권한은 `assign`, `approve`, `reject`, `evaluate`와 업무 범위로 지정한다.
- 공개 자료로 확인되지 않은 항목은 합성 가정으로 표시한다.

개인적 개입 실험의 시나리오는 이 기준 모형 위에 두 리드를 포함한 5명의 방어적 해석 성향을 추가로 설정했다. 모든 조건에 동일하게 적용한 실험 설정이다.

## 문서

| 구분 | 문서 |
|---|---|
| 근거 | [설계 결정](design_decisions.md), [근거 대응표](evidence_ledger.md), [출처](sources.md) |
| 조직과 인물 | [조직도](org_chart.md), [페르소나](personas.md), [직무와 권한](job_authority.md), [초기 관계](initial_relations.md) |
| 업무와 공간 | [업무 흐름](workflow.md), [사무 공간](office_reference.md), [주간 운영](weekly_operations.md), [호칭과 용어](workplace_glossary.md) |
| 갈등과 시나리오 | [갈등 사건 목록](conflict_events.md), [시나리오 설계](scenario_design.md), [실행 절차](scenario_protocol.md), [설계 검토](design_review.md) |

설계 문서의 `D01`~`D15`는 설계 결정, `S01`~`S32`는 출처의 번호다.

## 설정 파일과 검증

| 모형 | 회사 | 인물 | 업무·권한 |
|---|---|---|---|
| 20명 | `conf/company/large_korean_enterprise_20.yaml` | `conf/personas/large_korean_enterprise_20.yaml` | `conf/environment/org/large_korean_enterprise.yaml` |
| 10명(한국어) | `conf/company/korean_enterprise_10_ko.yaml` | `conf/personas/korean_enterprise_10_ko.yaml` | `conf/environment/org/korean_enterprise_10_ko.yaml` |

```bash
uv run conflict-company-validate large_korean_enterprise_20
```

검증기는 식별자의 중복, 보고선과 업무 의존성의 순환, 존재하지 않는 참조, 업무에 참여하지 않는 인물, DISC 배분, 장소의 수용 인원을 검사한다. 요약 표와 YAML의 내용이 다르면 YAML을 기준으로 한다.
