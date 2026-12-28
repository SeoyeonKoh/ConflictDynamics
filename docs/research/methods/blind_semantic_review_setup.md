# 블라인드 의미 검토 스킬과 실행

## 검토 도구

독립 의미 검토를 위해 Calibre-Labs/reforge-ai-evals의 `eval-rubric`, `eval-llm-judge`, `llm-align`을 사용했다. 세 도구 모두 형식 검증을 통과했다.

`eval-llm-judge`에 [ConflictDynamics 검토 계약](blind_semantic_review_contract.md)을 추가했다. 일반 평가기 작성 작업은 원본 워크플로를 유지한다. 프로젝트 로그를 검토할 때는 직접 읽기 모드, 별도 기준, 정확 인용, 관찰 불가·판정 보류 상태를 적용한다. 원본 SKILL.md·라이선스·출처·변경 공지는 설치 폴더 references에 보존했다.

출처: https://github.com/Calibre-Labs/reforge-ai-evals/tree/ad2640ee2a7ec0b6c3da4285dbbee7850d6735fa/skills/eval-llm-judge . 원본 내용은 CC BY4.0, 코드는 MIT다. 이 연구의 판정 기준을 적용한 수정이며 원저자의 검증·보증을 뜻하지 않는다.

## v16 검토 분리

- 새 에이전트를 **대화 이력 없이** 생성했다. 기존 분석이나 이전 판정·기대 결과는 제공하지 않았다.
- [패킷 준비 도구](../../../scripts/prepare_blind_semantic_review.py)는 원본 corpus와 해당 시각의 checkpoint에서 허용한 필드만 내보낸다.
- 완료된 3회 로그의 공개 생성 발언 142건을 모두 전달했다. case 순서는 무작위로 섞고 실행명·seed·조건·버전은 제거했다. 이름·직책·원문·발언 ID는 근거 확인을 위해 보존한다.
- 기존 판정·CRAFT·관계 점수·사적 회고·프롬프트/모델 정보는 전달하지 않았다. 원본 실행과 case를 연결하는 mapping은 검토 폴더 밖에 둔다.
- 발언 직전/직후의 작업 상태를 별도 파일로 제공한다. 같은 틱의 사후 변경을 발언 당시 이미 알던 사실로 단정하지 않도록 경계를 명시한다.
- 검토자는 전체 공개 대화와 필요한 task 상태만 읽으며, 결과는 별도 폴더에 작성한다. 원본 로그·승인 gate·실행기는 변경하지 않는다. 실험 API를 추가 호출하지 않는다.

## 산출물과 한계

기준별 met/not_met/not_observable/needs_review, 정확한 원문·ID·시각·앞뒤 문맥·관련 task 필드, 최초 공개 부정 귀인 후보와 관찰 한계를 JSON/한국어 Markdown으로 남긴다. 인용/ID와 자료 경계를 별도로 검증한 뒤 결과를 보존한다. 불일치가 생기더라도 기존 결론에 맞추도록 판정을 수정시키지 않는다.

이는 이력을 분리한 **새 모델 에이전트의 검토**다. 독립 인간 평가나 다른 계열 모델 검증은 아니며, 사람 라벨 없이 TPR/TNR·평가자 일치도를 주장하지 않는다. 스킬 설치나 별도 에이전트만으로 판정 정확도가 입증되지는 않는다.
