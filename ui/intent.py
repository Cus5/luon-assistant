"""Recognize requests about a command without rewriting its actual arguments."""
import re


_COMMAND = re.compile(
    r"(?:(?:구매|예약|교환|환불)\s*초안|가격\s*기록|상품\s*(?:비교|등록|순위)|쇼핑\s*검색|"
    r"AI\s*협업|근거\s*분석|동향\s*(?:검색|분석)|지식\s*검색|전화\s*준비|통화\s*메모|"
    r"일정\s*등록|예약\s*후보|(?:배송|보증|소모품|구독|공부)\s*관리|초안\s*검토|"
    r"파일\s*(?:백업|복원)|기록\s+(?:개인|세계|역사|기술|인과|전략|예측|자체|성공|실패|공부|프로젝트|오류|해결))"
    r"(?:을|를|이|가|은|는)?\s*(.+)", re.I
)
_EMPTY = re.compile(
    r"(?:좀|한번|하나|나한테|지금|다시|빨리|자세히|새로)*"
    r"(?:(?:어떻게|뭐|무슨|어디서|왜)(?:사용|하는거|하는건|뜻|하는기능)?(?:해|해요|야|예요|나요|하지|되나요|인가요)|"
    r"(?:작성|저장|작성해|만들어|적어|남겨|조회|정리|등록|열어|알려|보여|찾아|설명|써|해|확인|추천)"
    r"(?:해)?(?:봐|줘|줘요|주세요|줄래|줄래요|줄수있어|주실래요|부탁해|부탁해요|줘봐)?|"
    r"(?:사용법|방법|예시|기능|하는법|형식)(?:좀)?(?:(?:알려|보여)줘)?|부탁해|뭐야|뭔데|가능해)"
)


def no_argument(text):
    match = _COMMAND.fullmatch(text)
    if not match:
        return False
    tail = re.sub(r"\s+", "", match[1]).rstrip(".?!~…。？！")
    return not tail or bool(_EMPTY.fullmatch(tail))


def private_prefix(text):
    """Keep incomplete phone numbers, free-form notes and payment details local."""
    return re.match(r"^(?:전화\s*준비|통화\s*메모|(?:구매|예약|환불|교환)\s*초안)", text)
